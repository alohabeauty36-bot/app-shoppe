"""Điều phối các lượt đăng sản phẩm: mở profile khi cần, giao việc cho ShopeePoster."""

from __future__ import annotations

import logging
from concurrent.futures import Future
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from ..db import (
    JOB_ACTIVE,
    JOB_CANCELLED,
    JOB_ERROR,
    JOB_OPENING,
    JOB_WAITING,
    STEP_ERROR,
    STEP_RUNNING,
    STEP_SKIP,
)
from ..images import ImageError, frame_file, pick_images
from ..products import Product, pick_video
from ..shopee_poster import PostOptions, PostPayload, ShopeePoster, capture_diagnostics, load_config
from .. import paths

log = logging.getLogger(__name__)


@dataclass
class PostRequest:
    products: list[Product]
    profile_ids: list[int]
    default_price: int | None
    default_stock: int | None
    options: PostOptions
    skip_already_saved: bool = True


def build_payload(job_id: int, product: Product, default_price: int | None,
                  default_stock: int | None, frame: str = "") -> PostPayload:
    """Mỗi lượt (mỗi shop) chọn ngẫu nhiên ảnh riêng: 1 ảnh đại diện + 8 ảnh khác, gắn khung của shop."""
    plan = pick_images(product.cover_folder, product.image_folder, frame=frame_file(frame))
    return PostPayload(
        job_id=job_id,
        name=product.name.strip(),
        description=product.full_description(),
        images=[],
        image_plan=plan,
        price=product.price if product.price else default_price,
        stock=product.stock if product.stock is not None else default_stock,
        weight_g=product.weight_grams,
        dims=product.dimensions_cm,
        sku=product.sku.strip(),
        attributes=product.shopee_attributes(),
        cert_number=product.cert_number.strip(),
        cert_files=[str(f) for f in product.certificate_files()],
        video=str(pick_video(product.video_folder) or ""),
        video_folder=product.video_folder.strip(),
    )


class PostingController(QObject):
    job_changed = Signal(int)          # id lượt đăng có thay đổi
    step_changed = Signal(int, str, str)  # id lượt, bước, trạng thái bước
    _report = Signal(int, str, str)    # từ luồng Playwright về luồng giao diện
    _step = Signal(int, str, str, str, str, str)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.browser = main.browser
        self.db.interrupt_active_jobs()
        self._report.connect(self._on_report)
        self._step.connect(self._on_step)
        self.poster = ShopeePoster(
            report=lambda job, status, msg: self._report.emit(job, status, msg),
            step_report=lambda job, key, status, detail, hint, shot: self._step.emit(job, key, status, detail, hint, shot),
        )
        # profile_id -> [(job_id, payload, cfg, options)] đang chờ profile mở xong
        self.waiting: dict[int, list[tuple[int, PostPayload, dict, PostOptions]]] = {}
        self.active: dict[int, str] = {}  # job_id -> trạng thái hiện tại (chỉ lượt chưa xong)
        main.signals.opened.connect(self._on_profile_opened)
        main.signals.open_aborted.connect(self._on_profile_aborted)

    # ------------------------------------------------------------------ bắt đầu
    def start(self, req: PostRequest) -> tuple[int, int]:
        """Tạo các lượt đăng. Trả về (số lượt tạo, số lượt bỏ qua vì đã đăng)."""
        cfg = load_config()
        saved = self.db.saved_pairs() if req.skip_already_saved else set()
        created = skipped = 0
        need_open: list[int] = []
        for pid in req.profile_ids:
            profile = self.main.profiles.get(pid)
            if profile is None:
                continue
            for product in req.products:
                if (product.id, pid) in saved:
                    skipped += 1
                    continue
                job_id = self.db.create_job(product.id, pid, product.name, profile.name)
                self.db.init_steps(job_id)
                created += 1
                try:
                    payload = build_payload(job_id, product, req.default_price, req.default_stock,
                                            profile.frame_path)
                except ImageError as exc:
                    self.job_changed.emit(job_id)
                    self._set_step(job_id, "prepare", STEP_ERROR, str(exc),
                                   "Sửa thư mục ảnh của sản phẩm ở tab Sản phẩm rồi bấm \"Đăng lại\".")
                    self._set(job_id, JOB_ERROR, str(exc))
                    continue
                self.active[job_id] = JOB_WAITING
                if self.browser.is_open(pid):
                    self._dispatch(pid, job_id, payload, cfg, req.options)
                else:
                    self.waiting.setdefault(pid, []).append((job_id, payload, cfg, req.options))
                    self._set(job_id, JOB_OPENING, "Đang mở profile")
                    self._set_step(job_id, "open", STEP_RUNNING, "Đang mở trình duyệt của shop")
                    if pid not in need_open:
                        need_open.append(pid)
                self.job_changed.emit(job_id)
        if need_open:
            accepted = set(self.main.open_ids(need_open))
            for pid in need_open:
                if pid not in accepted:
                    self._abort_waiting(pid, "Không mở profile (đã hủy)")
        return created, skipped

    def _dispatch(self, pid: int, job_id: int, payload: PostPayload, cfg: dict, opts: PostOptions) -> None:
        def run(ctx):
            return self.poster.run_job(ctx, pid, payload, cfg, opts)

        try:
            fut = self.browser.run_with_context(pid, run)
        except Exception as exc:  # noqa: BLE001
            self._set(job_id, JOB_ERROR, str(exc))
            self._set_step(job_id, "open", STEP_ERROR, str(exc), "Mở lại profile rồi bấm \"Đăng lại\".")
            return

        def done(f: Future) -> None:
            exc = f.exception()
            if exc is not None:
                self._report.emit(job_id, JOB_ERROR, str(exc))
                self._step.emit(job_id, "open", STEP_ERROR, str(exc),
                                "Mở lại profile rồi bấm \"Đăng lại\".", "")

        fut.add_done_callback(done)

    def _on_profile_opened(self, pid: int, _channel: str) -> None:
        self.poster_forget(pid)
        for job_id, payload, cfg, opts in self.waiting.pop(pid, []):
            if self.active.get(job_id) in (JOB_OPENING, JOB_WAITING):
                self._set(job_id, JOB_WAITING, "Profile đã mở, đang chờ đến lượt")
                self._dispatch(pid, job_id, payload, cfg, opts)

    def poster_forget(self, pid: int) -> None:
        """Profile mở lại: bỏ hàng đợi cũ của profile (thuộc trình duyệt cũ)."""
        self.browser.submit(_call(self.poster.forget_profile, pid))

    def _on_profile_aborted(self, pid: int, message: str) -> None:
        self._abort_waiting(pid, f"Không mở được profile: {message}")

    def _abort_waiting(self, pid: int, message: str) -> None:
        for job_id, *_ in self.waiting.pop(pid, []):
            self._set(job_id, JOB_ERROR, message)
            self._set_step(job_id, "open", STEP_ERROR, message,
                           "Kiểm tra proxy/trình duyệt ở tab Profile, mở được profile rồi bấm \"Đăng lại\".")

    # ------------------------------------------------------------------ trạng thái
    def _set(self, job_id: int, status: str, message: str = "") -> None:
        self.db.update_job(job_id, status, message)
        if status in JOB_ACTIVE:
            self.active[job_id] = status
        else:
            self.active.pop(job_id, None)
        self.job_changed.emit(job_id)

    def _on_report(self, job_id: int, status: str, message: str) -> None:
        if job_id not in self.active and status in JOB_ACTIVE:
            return  # lượt đã bị hủy/kết thúc, bỏ qua báo cáo muộn
        self._set(job_id, status, message)

    def _set_step(self, job_id: int, key: str, status: str, detail: str = "", hint: str = "",
                  shot: str = "") -> None:
        self.db.set_step(job_id, key, status, detail, hint, shot)
        self.step_changed.emit(job_id, key, status)

    def _on_step(self, job_id: int, key: str, status: str, detail: str, hint: str, shot: str) -> None:
        self._set_step(job_id, key, status, detail, hint, shot)

    def active_count(self) -> int:
        return len(self.active)

    # ------------------------------------------------------------------ thao tác
    def cancel(self, job_ids: list[int]) -> None:
        for job_id in job_ids:
            if job_id not in self.active:
                continue
            for pid, items in list(self.waiting.items()):
                self.waiting[pid] = [it for it in items if it[0] != job_id]
            self.browser.submit(self.poster.cancel(job_id))
            self._set(job_id, JOB_CANCELLED, "Đã hủy (tab nếu có vẫn để mở)")
            for row in self.db.list_steps(job_id):
                if row["status"] in ("Chưa làm", "Đang làm", "Chờ bạn"):
                    self.db.set_step(job_id, row["key"], STEP_SKIP, "Đã hủy lượt đăng")
            self.step_changed.emit(job_id, "", STEP_SKIP)

    def retry(self, job_ids: list[int]) -> tuple[int, list[str]]:
        """Đăng lại các lượt đã chọn (tạo lượt mới). Trả về (số lượt tạo, lý do bỏ qua)."""
        from ..products import parse_int

        skipped: list[str] = []
        created = 0
        opts = PostOptions(
            auto_save=self.db.get_setting("post_auto_save") == "1",
            save_mode=self.db.get_setting("post_save_mode") or "show",
            tabs_per_profile=self.db.get_int_setting("post_tabs_per_profile", 1),
            brand=self.db.get_setting("post_brand").strip(),
            check_existing=self.db.get_setting("post_check_existing") == "1",
        )
        price = parse_int(self.db.get_setting("post_default_price"))
        stock = parse_int(self.db.get_setting("post_default_stock"))
        for job_id in job_ids:
            row = self.db.get_job(job_id)
            if row is None:
                continue
            if job_id in self.active:
                skipped.append(f"#{job_id}: đang chạy")
                continue
            product = self.db.get_product(row["product_id"])
            if product is None:
                skipped.append(f"#{job_id}: sản phẩm đã bị xóa")
                continue
            if row["profile_id"] not in self.main.profiles:
                skipped.append(f"#{job_id}: shop đã bị xóa")
                continue
            n, _ = self.start(PostRequest([product], [row["profile_id"]], price, stock, opts,
                                          skip_already_saved=False))
            created += n
        return created, skipped

    def show_tab(self, job_id: int) -> Future:
        return self.browser.submit(self.poster.bring_to_front(job_id))

    def diagnose(self, pid: int) -> Future:
        out = paths.data_dir() / "diagnostics"
        return self.browser.run_with_context(pid, lambda ctx: capture_diagnostics(ctx, out))

    def shutdown(self) -> None:
        for job_id in list(self.active):
            self.db.update_job(job_id, JOB_CANCELLED, "App đã tắt khi đang đăng")
        self.active.clear()
        self.waiting.clear()


async def _call(fn, *args):
    fn(*args)
