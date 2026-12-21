"""Điều phối các lượt đăng sản phẩm: mở profile khi cần, giao việc cho ShopeePoster.

Đăng theo nhịp: lượt được tạo ở trạng thái "Chờ đến giờ" với giờ dự kiến; mỗi 30 giây app xem lượt nào
tới giờ, kiểm tra lại khung giờ / hạn mức / thời gian nghỉ của shop rồi mới chạy (hoặc dời giờ).
"""

from __future__ import annotations

import json
import logging
import random
import uuid
from concurrent.futures import Future
from dataclasses import asdict, dataclass, fields, replace
from datetime import date, datetime, timedelta

from PySide6.QtCore import QObject, QTimer, Signal

from .. import pacing, remote_config, variants
from ..account import UNLIMITED
from ..db import (
    JOB_ACTIVE,
    REPORT_STATUS,
    JOB_CANCELLED,
    JOB_ERROR,
    JOB_OPENING,
    JOB_SCHEDULED,
    JOB_WAITING,
    STEP_ERROR,
    STEP_OK,
    STEP_RUNNING,
    STEP_SKIP,
    STEP_WARN,
)
from ..images import ImageError, frame_file, pick_images
from ..products import Product, category_matches, pick_video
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
    pace: pacing.PaceConfig | None = None   # có: xếp lịch đăng theo nhịp; None: chạy ngay tất cả
    allow_no_proxy: bool = False            # lượt theo lịch được tự mở profile chưa có proxy (IP thật)
    shuffle: bool = True                    # đăng theo nhịp: mỗi shop một thứ tự sản phẩm ngẫu nhiên
    variation: variants.Variation | None = None   # nội dung khác nhau giữa các shop (None = mặc định)


def variation_from_settings(db) -> variants.Variation:
    try:
        pct = float((db.get_setting("post_var_price_pct") or "0").replace(",", "."))
    except ValueError:
        pct = 0.0
    return variants.Variation(spin=db.get_setting("post_var_spin") != "0",
                              shuffle_bullets=db.get_setting("post_var_shuffle") != "0",
                              price_pct=pct, price_round=db.get_int_setting("post_var_price_round", 1))


def encode_options(req: PostRequest) -> str:
    """Tùy chọn của lượt theo lịch (lưu vào database để chạy sau, kể cả khi đã tắt / mở lại app)."""
    return json.dumps({
        "opts": asdict(req.options), "price": req.default_price, "stock": req.default_stock,
        "skip_saved": req.skip_already_saved, "allow_no_proxy": req.allow_no_proxy,
        "pace": req.pace.to_dict() if req.pace else None,
        "variation": (req.variation or variants.Variation()).to_dict(),
    }, ensure_ascii=False)


def decode_options(text: str) -> dict:
    try:
        info = json.loads(text or "{}")
    except ValueError:
        info = {}
    names = {f.name for f in fields(PostOptions)}
    info["opts"] = PostOptions(**{k: v for k, v in (info.get("opts") or {}).items() if k in names})
    info["variation"] = variants.Variation.from_dict(info.get("variation"))
    return info


def _counts_and_last(times: list[datetime]) -> tuple[dict[date, int], datetime | None]:
    counts: dict[date, int] = {}
    for t in times:
        counts[t.date()] = counts.get(t.date(), 0) + 1
    return counts, (max(times) if times else None)


def build_payload(job_id: int, product: Product, default_price: int | None,
                  default_stock: int | None, frame: str = "", profile_id: int = 0,
                  variation: variants.Variation | None = None, media_loader=None) -> PostPayload:
    """Mỗi lượt (mỗi shop) chọn ngẫu nhiên ảnh riêng: 1 ảnh đại diện + 8 ảnh khác, gắn khung của shop.

    Tên / mô tả / giá theo cách viết của shop đó (mẫu {a|b}, đảo dòng gạch đầu dòng, giá chênh).
    media_loader: sản phẩm từ Kho, ảnh và video chỉ tải khi lượt chạy tới bước chuẩn bị ảnh.
    """
    plan = None
    if media_loader is None:
        plan = pick_images(product.cover_folder, product.image_folder, frame=frame_file(frame))
    name, description = variants.product_content(product, profile_id, variation)
    price = product.price if product.price else default_price
    return PostPayload(
        job_id=job_id,
        name=name,
        description=description,
        images=[],
        image_plan=plan,
        price=variants.price_for(price, product.id, profile_id, variation),
        stock=product.stock if product.stock is not None else default_stock,
        weight_g=product.weight_grams,
        dims=product.dimensions_cm,
        sku=product.sku.strip(),
        attributes=product.shopee_attributes(),
        cert_number=product.cert_number.strip(),
        cert_files=[str(f) for f in product.certificate_files()],
        video="" if media_loader else str(pick_video(product.video_folder) or ""),
        video_folder="" if media_loader else product.video_folder.strip(),
        category=product.category.strip(),
        media_loader=media_loader,
    )


class PostingController(QObject):
    job_changed = Signal(int)          # id lượt đăng có thay đổi
    step_changed = Signal(int, str, str)  # id lượt, bước, trạng thái bước
    _report = Signal(int, str, str)    # từ luồng Playwright về luồng giao diện
    _step = Signal(int, str, str, str, str, str)
    _learn = Signal(int, str, str)     # id lượt, loại ("category"), giá trị
    product_learned = Signal(int)      # id sản phẩm vừa được app ghi nhớ thêm (vd ngành hàng)

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.browser = main.browser
        self.db.interrupt_active_jobs()
        self._report.connect(self._on_report)
        self._step.connect(self._on_step)
        self._learn.connect(self._on_learn)
        self.poster = ShopeePoster(
            report=lambda job, status, msg: self._report.emit(job, status, msg),
            step_report=lambda job, key, status, detail, hint, shot: self._step.emit(job, key, status, detail, hint, shot),
            learn=lambda job, key, value: self._learn.emit(job, key, value),
        )
        # profile_id -> [(job_id, payload, cfg, options)] đang chờ profile mở xong
        self.waiting: dict[int, list[tuple[int, PostPayload, dict, PostOptions]]] = {}
        self.active: dict[int, str] = {}  # job_id -> trạng thái hiện tại (chỉ lượt chưa xong)
        main.signals.opened.connect(self._on_profile_opened)
        main.signals.open_aborted.connect(self._on_profile_aborted)
        self.rng = random.Random()
        self.last_plan: list[datetime] = []   # giờ dự kiến của các lượt vừa xếp lịch (để báo cho người dùng)
        self.last_batch = ""                  # mã đợt đăng gần nhất
        # Đăng theo nhịp: mỗi 30 giây xem lượt "Chờ đến giờ" nào tới giờ chạy
        self.timer = QTimer(self)
        self.timer.setInterval(30_000)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        QTimer.singleShot(3000, self.tick)

    # ------------------------------------------------------------------ giới hạn theo gói
    def _plan_variation(self, var: variants.Variation | None) -> variants.Variation:
        """Gói không có "nhiều tên, mô tả": mọi shop dùng bộ nội dung / cách viết đầu tiên."""
        var = remote_config.force_variation(self.db, var or variants.Variation())
        if getattr(self.main, "limits", UNLIMITED).multi_content:
            return var
        return replace(var, spin=False)

    def _blocked(self, pid: int) -> str:
        """Lý do shop không được đăng theo tài khoản hiện tại, '' = được."""
        check = getattr(self.main, "shop_block_reason", None)
        return check(pid) if check else ""

    # ------------------------------------------------------------------ bắt đầu
    def start(self, req: PostRequest, batch: str = "") -> tuple[int, int]:
        """Tạo các lượt đăng. Trả về (số lượt tạo, số lượt bỏ qua vì đã đăng / đã có trong lịch chờ)."""
        self.last_batch = batch or uuid.uuid4().hex[:12]
        req = replace(req, profile_ids=[i for i in req.profile_ids if not self._blocked(i)],
                      variation=self._plan_variation(req.variation),
                      options=remote_config.force_options(self.db, req.options),
                      pace=req.pace and remote_config.force_pace(self.db, req.pace),
                      default_price=remote_config.force_default(self.db, "post_default_price", req.default_price),
                      default_stock=remote_config.force_default(self.db, "post_default_stock", req.default_stock))
        if req.pace is not None:
            return self._schedule(req)
        cfg = load_config()
        saved = self.db.saved_pairs() if req.skip_already_saved else set()
        pending = self.db.scheduled_pairs() if req.skip_already_saved else set()
        created = skipped = 0
        need_open: list[int] = []
        for pid in req.profile_ids:
            profile = self.main.profiles.get(pid)
            if profile is None:
                continue
            for product in req.products:
                if (product.id, pid) in saved or (product.id, pid) in pending:
                    skipped += 1
                    continue
                job_id = self.db.create_job(product.id, pid,
                                            variants.product_content(product, pid, req.variation)[0],
                                            profile.name, batch=self.last_batch)
                self.db.init_steps(job_id)
                created += 1
                if self._launch(job_id, product, pid, req.default_price, req.default_stock, req.options, cfg,
                                req.variation) and pid not in need_open:
                    need_open.append(pid)
                self.job_changed.emit(job_id)
        if need_open:
            accepted = set(self.main.open_ids(need_open))
            for pid in need_open:
                if pid not in accepted:
                    self._abort_waiting(pid, "Không mở profile (đã hủy)")
        return created, skipped

    def _launch(self, job_id: int, product: Product, pid: int, price: int | None, stock: int | None,
                opts: PostOptions, cfg: dict, variation: variants.Variation | None = None) -> bool:
        """Chuẩn bị và giao lượt cho trình duyệt. Trả về True nếu cần mở profile trước."""
        profile = self.main.profiles[pid]
        try:
            loader = self._media_loader(product, profile.frame_path) if product.remote_id else None
            payload = build_payload(job_id, product, price, stock, profile.frame_path, profile_id=pid,
                                    variation=variation, media_loader=loader)
            make_gate = getattr(self.main, "shop_gate", None)
            payload.shop_gate = make_gate(pid) if make_gate else None
        except ImageError as exc:
            self.job_changed.emit(job_id)
            self._set_step(job_id, "prepare", STEP_ERROR, str(exc),
                           "Sửa thư mục ảnh của sản phẩm ở tab Sản phẩm rồi bấm \"Đăng lại\".")
            self._set(job_id, JOB_ERROR, str(exc))
            return False
        self.active[job_id] = JOB_WAITING
        if self.browser.is_open(pid):
            self._dispatch(pid, job_id, payload, cfg, opts)
            return False
        self.waiting.setdefault(pid, []).append((job_id, payload, cfg, opts))
        self._set(job_id, JOB_OPENING, "Đang mở profile")
        self._set_step(job_id, "open", STEP_RUNNING, "Đang mở trình duyệt của shop")
        return True

    def _media_loader(self, product: Product, frame: str):
        make = getattr(self.main, "media_loader", None)
        loader = make(product, frame_file(frame)) if make else None
        if loader is None:
            raise ImageError("Sản phẩm từ Kho chỉ đăng được khi đã đăng nhập tài khoản")
        return loader

    # ------------------------------------------------------------------ đăng theo nhịp
    def _history(self, pid: int, now: datetime) -> list[datetime]:
        """Giờ các lượt đã chạy (7 ngày gần đây) và đã xếp lịch của shop."""
        since = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        times = [pacing.parse_time(t) for t in self.db.started_times(pid, since)]
        times += [pacing.parse_time(r["scheduled_at"]) for r in self.db.scheduled_jobs(pid)]
        return [t for t in times if t is not None]

    def preview(self, product_ids: list[int], profile_ids: list[int], pace: pacing.PaceConfig,
                skip_saved: bool = True) -> list[datetime]:
        """Giờ dự kiến nếu xếp lịch (để cửa sổ Đăng báo trước: hôm nay bao nhiêu lượt, xong ngày nào)."""
        now = datetime.now()
        saved = self.db.saved_pairs() if skip_saved else set()
        pending = self.db.scheduled_pairs() if skip_saved else set()
        out: list[datetime] = []
        rng = random.Random(0)
        for pid in profile_ids:
            n = sum(1 for i in product_ids if (i, pid) not in saved and (i, pid) not in pending)
            counts, last = _counts_and_last(self._history(pid, now))
            out += pacing.plan(pace, now, n, counts, last, rng)
        return out

    def _schedule(self, req: PostRequest) -> tuple[int, int]:
        now = datetime.now()
        saved = self.db.saved_pairs() if req.skip_already_saved else set()
        pending = self.db.scheduled_pairs() if req.skip_already_saved else set()
        info = encode_options(req)
        created = skipped = 0
        self.last_plan = []
        for pid in req.profile_ids:
            profile = self.main.profiles.get(pid)
            if profile is None:
                continue
            items = [p for p in req.products if (p.id, pid) not in saved and (p.id, pid) not in pending]
            skipped += len(req.products) - len(items)
            if req.shuffle:
                self.rng.shuffle(items)   # mỗi shop một thứ tự khác nhau
            counts, last = _counts_and_last(self._history(pid, now))
            slots = pacing.plan(req.pace, now, len(items), counts, last, self.rng)
            for product, at in zip(items, slots):
                job_id = self.db.create_job(product.id, pid,
                                            variants.product_content(product, pid, req.variation)[0],
                                            profile.name, scheduled_at=pacing.fmt_time(at), options=info,
                                            batch=self.last_batch,
                                            message=f"Dự kiến chạy lúc {pacing.when_text(at, now)}")
                self.db.init_steps(job_id)
                created += 1
                self.last_plan.append(at)
                self.job_changed.emit(job_id)
        QTimer.singleShot(200, self.tick)
        return created, skipped

    def tick(self) -> None:
        """Chạy các lượt "Chờ đến giờ" đã tới giờ (mỗi shop tối đa 1 lượt mỗi lần, có kiểm tra lại nhịp)."""
        if getattr(self.main, "account_locked", False):
            return      # chờ đăng nhập lại; các lượt vẫn giữ trong lịch
        now = datetime.now()
        due = self.db.due_scheduled_jobs(pacing.fmt_time(now))
        if not due:
            return
        by_profile: dict[int, list] = {}
        for row in due:
            by_profile.setdefault(row["profile_id"], []).append(row)
        for pid, rows in by_profile.items():
            row = rows[0]
            info = decode_options(row["options"])
            pace = remote_config.force_pace(self.db, pacing.PaceConfig.from_dict(info.get("pace")))
            if not info.get("force"):
                started = [t for t in (pacing.parse_time(x) for x in self.db.started_times(
                    pid, (now - timedelta(days=2)).strftime("%Y-%m-%d"))) if t is not None]
                when, why = pacing.decide(pace, now, started, self.rng)
                if when is not None:
                    # Dời các lượt tới hạn của shop này, giữ khoảng nghỉ giữa chúng
                    counts, _ = _counts_and_last(started)
                    for r, at in zip(rows, pacing.plan(pace, when, len(rows), counts, None, self.rng)):
                        self.db.reschedule_job(r["id"], pacing.fmt_time(at),
                                               f"Dời tới {pacing.when_text(at, now)} ({why})")
                        self.job_changed.emit(r["id"])
                    continue
            self._run_scheduled(row, info)

    def _run_scheduled(self, row, info: dict) -> None:
        job_id, pid = row["id"], row["profile_id"]
        product = self.db.get_product(row["product_id"])
        problem = ""
        if product is None:
            problem = "Sản phẩm đã bị xóa"
        elif pid not in self.main.profiles:
            problem = "Shop đã bị xóa"
        else:
            problem = self._blocked(pid)
        if problem:
            self._set(job_id, JOB_ERROR, problem)
            return
        if info.get("skip_saved", True) and (product.id, pid) in self.db.saved_pairs():
            self.db.update_job(job_id, JOB_CANCELLED, "Bỏ qua: sản phẩm đã ghi nhận có trên shop")
            self._skip_steps(job_id, "Không chạy: sản phẩm đã có trên shop")
            self.job_changed.emit(job_id)
            return
        variation = self._plan_variation(info["variation"])
        name = variants.product_content(product, pid, variation)[0]
        if name != row["product_name"]:     # sản phẩm đã đổi tên (hoặc kho sang đợt mới) sau khi xếp lịch
            self.db.set_job_product_name(job_id, name)
        self.db.mark_started(job_id, "Đến giờ chạy")
        need_open = self._launch(job_id, product, pid,
                                 remote_config.force_default(self.db, "post_default_price", info.get("price")),
                                 remote_config.force_default(self.db, "post_default_stock", info.get("stock")),
                                 remote_config.force_options(self.db, info["opts"]), load_config(), variation)
        self.job_changed.emit(job_id)
        if need_open:
            accepted = self.main.open_ids([pid], interactive=False, allow_no_proxy=bool(info.get("allow_no_proxy")))
            if pid not in accepted:
                self._abort_waiting(pid, "Không tự mở được profile (chưa có proxy hoặc proxy lỗi)")

    def run_now(self, job_ids: list[int]) -> int:
        """Lượt "Chờ đến giờ" đã chọn: chạy ngay, bỏ qua nhịp (khung giờ, hạn mức, thời gian nghỉ)."""
        n = 0
        for job_id in job_ids:
            row = self.db.get_job(job_id)
            if row is None or row["status"] != JOB_SCHEDULED:
                continue
            info = json.loads(row["options"] or "{}")
            info["force"] = True
            self.db.set_job_schedule(job_id, pacing.fmt_time(datetime.now()), json.dumps(info, ensure_ascii=False),
                                     "Chạy ngay (bỏ qua nhịp)")
            n += 1
        if n:
            QTimer.singleShot(0, self.tick)
        return n

    def scheduled_count(self) -> int:
        return len(self.db.scheduled_jobs())

    def can_cancel(self, job_id: int) -> bool:
        if job_id in self.active:
            return True
        row = self.db.get_job(job_id)
        return row is not None and row["status"] == JOB_SCHEDULED

    def _skip_steps(self, job_id: int, detail: str) -> None:
        for row in self.db.list_steps(job_id):
            if row["status"] in ("Chưa làm", "Đang làm", "Chờ bạn"):
                self.db.set_step(job_id, row["key"], STEP_SKIP, detail)
        self.step_changed.emit(job_id, "", STEP_SKIP)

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
        if status in REPORT_STATUS:
            account = getattr(self.main, "account", None)
            if account is not None:
                account.sync_posts_soon()      # báo kết quả lượt cho máy chủ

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

    def _on_learn(self, job_id: int, key: str, value: str) -> None:
        """Shopee đã nhận sản phẩm: nhớ ngành hàng lúc lưu cho sản phẩm (nếu sản phẩm chưa có)."""
        if key != "category" or not value:
            return
        row = self.db.get_job(job_id)
        product = self.db.get_product(row["product_id"]) if row else None
        if product is None:
            return
        if not product.category:
            product.category = value
            self.db.update_product(product)
            self._set_step(job_id, "category", STEP_OK,
                           f"Đã lưu với ngành hàng: {value}. App đã nhớ ngành hàng này cho sản phẩm, "
                           "các lần đăng sau app tự chọn.")
            self.product_learned.emit(product.id)
        elif not category_matches(value, product.category):
            self._set_step(job_id, "category", STEP_WARN,
                           f"Đã lưu với ngành hàng: {value}, khác ngành hàng trong sản phẩm ({product.category})",
                           "Ngành hàng nào đúng thì sửa lại cho khớp: trên Shopee (sửa sản phẩm vừa đăng) hoặc "
                           "trong cửa sổ Sửa sản phẩm, mục Thông tin chi tiết.")

    def active_count(self) -> int:
        return len(self.active)

    # ------------------------------------------------------------------ thao tác
    def cancel(self, job_ids: list[int]) -> None:
        for job_id in job_ids:
            row = self.db.get_job(job_id)
            if row is not None and row["status"] == JOB_SCHEDULED:
                self.db.update_job(job_id, JOB_CANCELLED, "Đã hủy (chưa chạy)")
                self._skip_steps(job_id, "Đã hủy lượt đăng")
                self.job_changed.emit(job_id)
                continue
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
        batch = uuid.uuid4().hex[:12]   # các lượt đăng lại chung một đợt
        for job_id in job_ids:
            row = self.db.get_job(job_id)
            if row is None:
                continue
            if job_id in self.active:
                skipped.append(f"#{job_id}: đang chạy")
                continue
            if row["status"] == JOB_SCHEDULED:
                skipped.append(f"#{job_id}: đang chờ đến giờ (bấm \"Chạy ngay\" nếu muốn chạy luôn)")
                continue
            product = self.db.get_product(row["product_id"])
            if product is None:
                skipped.append(f"#{job_id}: sản phẩm đã bị xóa")
                continue
            if row["profile_id"] not in self.main.profiles:
                skipped.append(f"#{job_id}: shop đã bị xóa")
                continue
            if self._blocked(row["profile_id"]):
                skipped.append(f"#{job_id}: {self._blocked(row['profile_id'])}")
                continue
            n, _ = self.start(PostRequest([product], [row["profile_id"]], price, stock, opts,
                                          skip_already_saved=False, variation=variation_from_settings(self.db)),
                              batch=batch)
            created += n
        return created, skipped

    def show_tab(self, job_id: int) -> Future:
        return self.browser.submit(self.poster.bring_to_front(job_id))

    def diagnose(self, pid: int) -> Future:
        out = paths.data_dir() / "diagnostics"
        return self.browser.run_with_context(pid, lambda ctx: capture_diagnostics(ctx, out))

    def shutdown(self) -> None:
        self.timer.stop()
        for job_id in list(self.active):
            self.db.update_job(job_id, JOB_CANCELLED, "App đã tắt khi đang đăng")
        self.active.clear()
        self.waiting.clear()


async def _call(fn, *args):
    fn(*args)
