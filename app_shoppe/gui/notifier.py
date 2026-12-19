"""Gửi thông báo Telegram theo sự kiện trong app (chạy nền, không làm đứng giao diện).

- Đợt đăng xong: mọi lượt của một lần bấm "Bắt đầu đăng" (kể cả đăng theo nhịp nhiều ngày) đã xong.
- Lượt lỗi / cần bạn xử lý: gộp lại, mỗi phút gửi tối đa 1 tin.
- Kiểm tra sức khỏe shop xong mà có shop có vấn đề / cần xem.
- Tóm tắt mỗi ngày (tùy chọn) vào giờ đã đặt.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime

from PySide6.QtCore import QObject, QTimer, Signal

from .. import health, notify
from ..db import (
    JOB_CANCELLED,
    JOB_CLOSED,
    JOB_ERROR,
    JOB_FILLED,
    JOB_NEED_CATEGORY,
    JOB_UNFINISHED,
    STEP_PROBLEMS,
)

log = logging.getLogger(__name__)

FLUSH_MS = 60_000


class Notifier(QObject):
    _sent = Signal(bool, str)

    def __init__(self, main, api_base: str | None = None):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.api_base = api_base
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.buffer: list[tuple[str, str, str, str]] = []
        self.seen: set[tuple[int, str]] = set()
        self.done_batches: set[str] = set()
        self._last_error = ""
        self._sent.connect(self._on_sent)
        self.flush_timer = QTimer(self, singleShot=True, interval=FLUSH_MS)
        self.flush_timer.timeout.connect(self.flush)
        self.daily_timer = QTimer(self, interval=30_000)
        self.daily_timer.timeout.connect(self.check_daily)
        self.daily_timer.start()
        main.posting.job_changed.connect(self.on_job)

    def settings(self) -> notify.TelegramSettings:
        return notify.TelegramSettings.load(self.db)

    # ------------------------------------------------------------------ sự kiện lượt đăng
    def on_job(self, job_id: int) -> None:
        st = self.settings()
        if not st.ready:
            return
        row = self.db.get_job(job_id)
        if row is None:
            return
        status = row["status"]
        if st.on_problem and self._is_problem(job_id, status) and (job_id, status) not in self.seen:
            self.seen.add((job_id, status))
            self.buffer.append((status, row["profile_name"], row["product_name"], row["message"] or ""))
            if not self.flush_timer.isActive():
                self.flush_timer.start()
        batch = row["batch"] if "batch" in row.keys() else ""
        if st.on_batch and batch and status not in JOB_UNFINISHED and batch not in self.done_batches:
            jobs = self.db.batch_jobs(batch)
            if jobs and all(j["status"] not in JOB_UNFINISHED for j in jobs):
                self.done_batches.add(batch)
                counts: dict[str, int] = {}
                problems = []
                for j in jobs:
                    counts[j["status"]] = counts.get(j["status"], 0) + 1
                    if j["status"] in (JOB_ERROR, JOB_CLOSED):
                        problems.append((j["status"], j["profile_name"], j["product_name"], j["message"] or ""))
                if len(jobs) == counts.get(JOB_CANCELLED, 0):
                    return   # cả đợt bị hủy: không báo
                self.send(notify.batch_message(counts, problems, len(jobs)))

    def _is_problem(self, job_id: int, status: str) -> bool:
        if status in (JOB_ERROR, JOB_NEED_CATEGORY):
            return True
        if status == JOB_FILLED:   # điền xong nhưng có bước cần kiểm tra (không tự bấm Lưu)
            return any(r["status"] in STEP_PROBLEMS for r in self.db.list_steps(job_id))
        return False

    def flush(self) -> None:
        items, self.buffer = self.buffer, []
        if items and self.settings().ready:
            self.send(notify.problem_message(items))

    # ------------------------------------------------------------------ sức khỏe shop
    def on_health(self, checked_ids: list[int]) -> None:
        st = self.settings()
        if not st.ready or not st.on_health or not checked_ids:
            return
        tab = getattr(self.main, "health_tab", None)
        if tab is None:
            return
        wanted = set(checked_ids)
        bad, warn = [], []
        for p, v, _, _ in tab.compute():
            if p.id not in wanted:
                continue
            if v.level == health.LEVEL_BAD:
                bad.append((p.name, v.reasons))
            elif v.level == health.LEVEL_WARN:
                warn.append((p.name, v.reasons))
        if bad or warn:
            self.send(notify.health_message(len(wanted), bad, warn))

    # ------------------------------------------------------------------ tóm tắt ngày
    def check_daily(self, now: datetime | None = None) -> bool:
        st = self.settings()
        if not st.ready or not st.daily:
            return False
        now = now or datetime.now()
        today = now.strftime("%Y-%m-%d")
        if self.db.get_setting("tg_daily_last") == today or now.strftime("%H:%M") < st.daily_time:
            return False
        self.db.set_setting("tg_daily_last", today)
        counts = self.db.day_counts(today)
        per_shop = [(p.name, *counts.get(p.id, (0, 0))) for p in self.main.profiles.values()]
        tab = getattr(self.main, "health_tab", None)
        bad = [p.name for p, v, _, _ in tab.compute() if v.level == health.LEVEL_BAD] if tab else []
        scheduled = self.main.posting.scheduled_count()
        self.send(notify.daily_message(now.strftime("%d/%m/%Y"), per_shop, scheduled, bad))
        return True

    # ------------------------------------------------------------------ gửi
    def send(self, text: str) -> Future:
        st = self.settings()

        def job() -> None:
            notify.send(st, text, api_base=self.api_base)

        fut = self.executor.submit(job)

        def done(f: Future) -> None:
            exc = f.exception()
            self._sent.emit(exc is None, str(exc) if exc else "")

        fut.add_done_callback(done)
        return fut

    def _on_sent(self, ok: bool, error: str) -> None:
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if ok:
            self.db.set_setting("tg_last_ok", now)
            self._last_error = ""
            return
        log.warning("Gửi Telegram lỗi: %s", error)
        self.db.set_setting("tg_last_error", f"{now}: {error}")
        if error != self._last_error and hasattr(self.main, "status"):
            self.main.status(f"Không gửi được tin Telegram: {error}", 15000)
        self._last_error = error

    def shutdown(self) -> None:
        self.flush_timer.stop()
        self.daily_timer.stop()
        self.executor.shutdown(wait=False)
