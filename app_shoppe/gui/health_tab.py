"""Màn hình Sức khỏe shop: mỗi shop một dòng, đánh giá Tốt / Cần xem / Có vấn đề kèm lý do.

Dữ liệu sẵn có (không mở trình duyệt): proxy, IP trùng, lượt đăng 24 giờ qua, lỗi đăng nhập khi đăng.
Bấm "Kiểm tra trên Shopee": app mở trình duyệt từng shop (tối đa 2 shop cùng lúc), đọc trang Sản phẩm của tôi
và Sức khỏe tài khoản, rồi đóng trình duyệt nếu chính app mở nó để kiểm tra.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future
from datetime import datetime, timedelta

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import health, paths
from ..db import find_duplicate_proxies, duplicate_ip_ids
from ..shopee_poster import load_config
from . import theme
from .widgets import ActionBar, EmptyState, StatsBar

log = logging.getLogger(__name__)

COLUMNS = ["Shop", "Nhóm", "Tình trạng", "Proxy", "Đăng nhập", "Đang bán", "Vi phạm", "Chờ duyệt",
           "Sao Quả Tạ", "Đăng 24 giờ (lưu / lỗi)", "Chờ đến giờ", "Kiểm tra Shopee lúc", "Vấn đề"]
(H_SHOP, H_GROUP, H_LEVEL, H_PROXY, H_LOGIN, H_LIVE, H_VIOL, H_REVIEW, H_PENALTY, H_24H, H_SCHED, H_AT,
 H_REASONS) = range(len(COLUMNS))
LEVEL_PILL = {health.LEVEL_OK: "success", health.LEVEL_WARN: "warning", health.LEVEL_BAD: "danger"}
LEVEL_ORDER = {health.LEVEL_BAD: 0, health.LEVEL_WARN: 1, health.LEVEL_OK: 2}


class HealthChecker(QObject):
    """Kiểm tra trên Shopee cho nhiều shop: hàng đợi, tối đa ``parallel`` shop cùng lúc."""

    changed = Signal(int)          # id profile vừa kiểm tra xong / đổi trạng thái
    finished = Signal()
    _done = Signal(int, object)    # từ luồng Playwright về luồng giao diện

    def __init__(self, main, parallel: int = 2):
        super().__init__(main)
        self.main = main
        self.db = main.db
        self.parallel = parallel
        self.queue: list[int] = []
        self.run_ids: list[int] = []      # các shop của đợt kiểm tra đang chạy
        self.last_run: list[int] = []     # các shop của đợt kiểm tra vừa xong (để báo Telegram)
        self.running: set[int] = set()
        self.waiting_open: set[int] = set()
        self.opened_by_us: set[int] = set()
        self.close_after = True
        self.allow_no_proxy = False
        self._done.connect(self._on_done)
        main.signals.opened.connect(self._on_opened)
        main.signals.open_aborted.connect(self._on_aborted)

    def busy(self, pid: int) -> bool:
        return pid in self.running or pid in self.waiting_open or pid in self.queue

    def start(self, ids: list[int]) -> int:
        new = [i for i in ids if i in self.main.profiles and not self.busy(i)]
        self.queue.extend(new)
        self.run_ids.extend(new)
        for pid in new:
            self.changed.emit(pid)
        self._pump()
        return len(new)

    def stop(self) -> None:
        dropped = self.queue[:]
        self.queue.clear()
        for pid in dropped:
            self.changed.emit(pid)
        if not self.running and not self.waiting_open:
            self._finish()

    def _finish(self) -> None:
        self.last_run, self.run_ids = self.run_ids, []
        self.finished.emit()

    def _pump(self) -> None:
        while self.queue and len(self.running) + len(self.waiting_open) < self.parallel:
            pid = self.queue.pop(0)
            if self.main.browser.is_open(pid):
                self._scan(pid)
                continue
            already_opening = self.main.is_opening(pid)
            accepted = self.main.open_ids([pid], interactive=False, allow_no_proxy=self.allow_no_proxy)
            if pid in accepted:
                if self.main.browser.is_open(pid):
                    self._scan(pid)
                    continue
                self.waiting_open.add(pid)
                if not already_opening:
                    self.opened_by_us.add(pid)
            else:
                why = ("Shop chưa có proxy (chưa cho phép mở bằng IP thật)" if self.main.profiles[pid].proxy is None
                       else "Không mở được trình duyệt (proxy lỗi?)")
                self._save_fail(pid, why)
        if not self.queue and not self.running and not self.waiting_open:
            self._finish()

    def _on_opened(self, pid: int, _channel: str) -> None:
        if pid in self.waiting_open:
            self.waiting_open.discard(pid)
            self._scan(pid)

    def _on_aborted(self, pid: int, message: str) -> None:
        if pid in self.waiting_open:
            self.waiting_open.discard(pid)
            self.opened_by_us.discard(pid)
            self._save_fail(pid, f"Không mở được trình duyệt: {message}")
            self._pump()

    def _scan(self, pid: int) -> None:
        self.running.add(pid)
        self.changed.emit(pid)
        cfg = load_config()
        debug_dir = paths.data_dir() / "diagnostics"
        fut: Future = self.main.browser.run_with_context(
            pid, lambda ctx: health.scan_shop(ctx, cfg, debug_dir, tag=f"shop{pid}"))

        def done(f: Future) -> None:
            if f.cancelled():
                res = health.HealthScan(detail="Đã hủy")
            elif f.exception() is not None:
                res = health.HealthScan(detail=f"Lỗi khi kiểm tra: {str(f.exception())[:200]}")
            else:
                res = f.result()
            self._done.emit(pid, res)

        fut.add_done_callback(done)

    def _save_fail(self, pid: int, detail: str) -> None:
        self.db.save_health(pid, health.HealthScan(detail=detail,
                                                   at=datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        self.changed.emit(pid)

    def _on_done(self, pid: int, res) -> None:
        self.running.discard(pid)
        if not res.at:
            res.at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.db.save_health(pid, res)
        if pid in self.opened_by_us:
            self.opened_by_us.discard(pid)
            if self.close_after and not self._posting_uses(pid):
                self.main.browser.close_profile(pid)
        self.changed.emit(pid)
        self._pump()

    def _posting_uses(self, pid: int) -> bool:
        """Có lượt đăng đang chạy / đang chờ trên shop này thì không đóng trình duyệt."""
        posting = getattr(self.main, "posting", None)
        if posting is None:
            return False
        if pid in posting.waiting:
            return True
        for job_id in posting.active:
            row = self.db.get_job(job_id)
            if row is not None and row["profile_id"] == pid:
                return True
        return False


class HealthTab(QWidget):
    TAB_TITLE = "Sức khỏe shop"

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.db = main.db
        self.checker = HealthChecker(main)
        self.checker.changed.connect(lambda _: self._refresh_timer.start())
        self.checker.finished.connect(self._on_finished)
        self.verdicts: dict[int, health.Verdict] = {}

        tb = ActionBar(self)
        tb.add("Kiểm tra trên Shopee", self.check_shopee, "shield",
               "Mở trình duyệt từng shop đang chọn (không chọn = tất cả), đọc đăng nhập, số sản phẩm vi phạm, "
               "Điểm Sao Quả Tạ", primary=True)
        tb.add("Dừng", self.stop, "stop", "Bỏ các shop chưa tới lượt kiểm tra")
        tb.add("Kiểm tra proxy", self.check_proxy, "plug", "Kiểm tra proxy các shop đang chọn (không chọn = tất cả)")
        tb.addSeparator()
        tb.add("Mở trang Vi phạm", self.open_violations, "alert",
               "Mở trang sản phẩm vi phạm trong trình duyệt của shop đang chọn")
        tb.add("Xem ảnh chụp", self.open_shot, "camera", "Ảnh chụp lúc kiểm tra không đọc được (nếu có)")
        tb.add("Làm mới", self.refresh, "refresh")
        self.close_after = QCheckBox("Đóng trình duyệt sau khi kiểm tra")
        self.close_after.setChecked(True)
        self.close_after.setToolTip("Chỉ đóng trình duyệt do app tự mở để kiểm tra; shop bạn đang mở thì giữ nguyên.")
        self.only_problems = QCheckBox("Chỉ hiện shop cần xem")
        self.only_problems.toggled.connect(self.refresh)
        top = QHBoxLayout()
        top.addWidget(tb)
        top.addStretch(1)
        top.addWidget(self.close_after)
        top.addWidget(self.only_problems)

        self.summary = StatsBar()
        self.progress = QLabel()
        self.progress.setStyleSheet(f"color: {theme.MUTED}")

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setItemDelegate(theme.PillDelegate(self.table))
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setStretchLastSection(True)
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col, w in ((H_SHOP, 160), (H_GROUP, 84), (H_LEVEL, 100), (H_PROXY, 110), (H_LOGIN, 120), (H_LIVE, 82),
                       (H_VIOL, 82), (H_REVIEW, 88), (H_PENALTY, 98), (H_24H, 165), (H_SCHED, 90), (H_AT, 140)):
            self.table.setColumnWidth(col, w)
        self.table.itemSelectionChanged.connect(self._show_detail)
        self.empty = EmptyState(self.table, "store", "Chưa có shop nào", "Thêm profile ở trang Profile / Shop.")

        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.detail.setObjectName("FieldHint")
        self.detail.setMinimumHeight(48)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        bar = QHBoxLayout()
        bar.addWidget(self.summary)
        bar.addStretch(1)
        bar.addWidget(self.progress)
        lay.addLayout(bar)
        lay.addWidget(self.table, 1)
        lay.addWidget(self.detail)

        self._refresh_timer = QTimer(self, singleShot=True, interval=300)
        self._refresh_timer.timeout.connect(self.refresh)
        main.posting.job_changed.connect(lambda _: self._refresh_timer.start())
        main.signals.check_done.connect(lambda *_: self._refresh_timer.start())
        self.refresh()

    def showEvent(self, event) -> None:  # noqa: N802
        """Mở trang là tính lại: danh sách shop có thể vừa thêm, xóa ở trang Profile."""
        super().showEvent(event)
        self.refresh()

    # ------------------------------------------------------------------ dữ liệu
    def compute(self) -> list[tuple]:
        """[(profile, verdict, scan row, activity)] cho mọi shop."""
        profiles = list(self.main.profiles.values())
        scans = self.db.health_rows()
        acts = self.db.shop_activity((datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"))
        dup_ip = {pid for ids in duplicate_ip_ids(profiles).values() for pid in ids}
        dup_proxy = {pid for ids in find_duplicate_proxies(profiles).values() for pid in ids}
        out = []
        for p in profiles:
            act = health.Activity(**acts.get(p.id, {}))
            scan = scans.get(p.id)
            v = health.evaluate(p, scan, act, p.id in dup_ip, p.id in dup_proxy)
            out.append((p, v, scan, act))
        return out

    def refresh(self) -> None:
        rows = self.compute()
        self.verdicts = {p.id: v for p, v, _, _ in rows}
        selected = set(self.selected_ids())
        counts = {health.LEVEL_OK: 0, health.LEVEL_WARN: 0, health.LEVEL_BAD: 0}
        for _, v, _, _ in rows:
            counts[v.level] += 1
        unscanned = sum(1 for _, _, s, _ in rows if not s)
        self.summary.set_stats([
            ("có vấn đề", counts[health.LEVEL_BAD], "danger" if counts[health.LEVEL_BAD] else None),
            ("cần xem", counts[health.LEVEL_WARN], "warning" if counts[health.LEVEL_WARN] else None),
            ("tốt", counts[health.LEVEL_OK], "success"),
        ] + ([("chưa kiểm tra trên Shopee", unscanned, None)] if unscanned else []))
        bad = counts[health.LEVEL_BAD]
        idx = self.main.tabs.indexOf(self) if hasattr(self.main, "tabs") else -1
        if idx >= 0:
            self.main.tabs.setTabBadge(idx, bad)

        if self.only_problems.isChecked():
            rows = [r for r in rows if r[1].level != health.LEVEL_OK]
        rows.sort(key=lambda r: (LEVEL_ORDER[r[1].level], r[0].name.lower()))   # shop có vấn đề lên đầu
        self.table.setRowCount(len(rows))
        for r, (p, v, scan, act) in enumerate(rows):
            self._fill(r, p, v, scan, act)
        self.empty.set_shown(not rows, *(("Không có shop nào cần xem", "Mọi shop đều tốt.")
                                          if self.only_problems.isChecked() and self.main.profiles else (None, None)))
        if selected:
            for r in range(self.table.rowCount()):
                if self.table.item(r, H_SHOP).data(Qt.ItemDataRole.UserRole) in selected:
                    self.table.selectRow(r)
        self._update_progress()
        self._show_detail()

    def _fill(self, r: int, p, v: health.Verdict, scan: dict | None, act: health.Activity) -> None:
        def item(text="", sort=None, tip="") -> QTableWidgetItem:
            it = QTableWidgetItem(str(text))
            if sort is not None:
                it.setData(Qt.ItemDataRole.DisplayRole, sort)
                if text != "":
                    it.setText(str(text))
            if tip:
                it.setToolTip(tip)
            return it

        def num(value) -> QTableWidgetItem:
            if value is None:
                return item("" if not scan else "?", tip="Chưa đọc được" if scan else "")
            return item(sort=int(value))

        name = item(p.name, tip=p.note)
        name.setData(Qt.ItemDataRole.UserRole, p.id)
        checking = self.checker.busy(p.id)
        if checking:
            level = item("Đang kiểm tra..." if p.id in self.checker.running or p.id in self.checker.waiting_open
                         else "Chờ kiểm tra")
            theme.set_pill(level, "info")
        else:
            level = item(v.text, tip="\n".join(v.reasons + v.notes))
            theme.set_pill(level, LEVEL_PILL[v.level])
        if p.proxy_error:
            proxy = item("Lỗi mật khẩu")
            theme.set_pill(proxy, "danger")
        elif p.proxy is None:
            proxy = item("Không proxy")
            theme.set_pill(proxy, "neutral")
        elif p.check_ok is None:
            proxy = item("Chưa kiểm tra")
            theme.set_pill(proxy, "neutral")
        elif p.check_ok:
            proxy = item("✔ Sống", tip=f"IP {p.check_ip} · kiểm tra lúc {p.check_at}")
            theme.set_pill(proxy, "success")
        else:
            proxy = item("✖ Lỗi", tip=f"{p.check_error}\nKiểm tra lúc {p.check_at}")
            theme.set_pill(proxy, "danger")
        if v.logged_in is False:
            login = item("✖ Đã văng")
            theme.set_pill(login, "danger")
        elif v.logged_in:
            login = item("✔ Đã đăng nhập")
            theme.set_pill(login, "success")
        else:
            login = item("Chưa rõ")
            theme.set_pill(login, "neutral")
        viol = num(scan.get("violation") if scan else None)
        if scan and scan.get("violation"):
            theme.set_pill(viol, "danger")
        pen = num(scan.get("penalty") if scan else None)
        if scan and scan.get("penalty"):
            theme.set_pill(pen, "danger" if scan["penalty"] >= health.PENALTY_BAD else "warning")
        a24 = item(f"{act.saved_24h} / {act.errors_24h}")
        if act.errors_24h:
            a24.setForeground(QBrush(QColor("#c62828")))
        cells = {
            H_SHOP: name, H_GROUP: item(p.group_name), H_LEVEL: level, H_PROXY: proxy, H_LOGIN: login,
            H_LIVE: num(scan.get("live") if scan else None), H_VIOL: viol,
            H_REVIEW: num(scan.get("reviewing") if scan else None), H_PENALTY: pen, H_24H: a24,
            H_SCHED: item(sort=act.scheduled) if act.scheduled else item(""),
            H_AT: item(scan["at"][:16] if scan else "", tip=scan.get("detail", "") if scan else ""),
            H_REASONS: item(" · ".join(v.reasons) or ("; ".join(v.notes) if v.notes else ""),
                            tip="\n".join(v.reasons + v.notes)),
        }
        for col, it in cells.items():
            self.table.setItem(r, col, it)

    def _update_progress(self) -> None:
        c = self.checker
        n = len(c.queue) + len(c.running) + len(c.waiting_open)
        self.progress.setText(f"Đang kiểm tra trên Shopee: còn {n} shop" if n else "")

    def _show_detail(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            self.detail.setText("Chọn một shop để xem chi tiết. Bấm \"Kiểm tra trên Shopee\" để đọc tình trạng mới "
                                "nhất (không chọn shop nào = kiểm tra tất cả).")
            return
        pid = ids[0]
        p = self.main.profiles.get(pid)
        v = self.verdicts.get(pid)
        if p is None or v is None:
            return
        scan = self.db.health_rows().get(pid)
        lines = [f"<b>{p.name}</b>: {v.text}"]
        lines += [f"• {x}" for x in v.reasons]
        lines += [f"<span style='color:{theme.MUTED}'>• {x}</span>" for x in v.notes]
        if scan:
            lines.append(f"<span style='color:{theme.MUTED}'>Kiểm tra trên Shopee lúc {scan['at']}: "
                         f"{scan['detail'] or ''}</span>")
        self.detail.setText("<br>".join(lines))

    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectedItems()})
        out = []
        for r in rows:
            it = self.table.item(r, H_SHOP)
            if it is not None:
                out.append(int(it.data(Qt.ItemDataRole.UserRole)))
        return out

    # ------------------------------------------------------------------ thao tác
    def check_shopee(self) -> None:
        ids = self.selected_ids() or [p.id for p in self.main.profiles.values()]
        if not ids:
            return
        closed_no_proxy = [self.main.profiles[i].name for i in ids
                           if self.main.profiles[i].proxy is None and not self.main.browser.is_open(i)]
        self.checker.allow_no_proxy = False
        if closed_no_proxy:
            ans = QMessageBox.question(
                self, "Shop chưa có proxy",
                f"{len(closed_no_proxy)} shop chưa có proxy ({', '.join(closed_no_proxy[:5])}).\n\n"
                "Có mở các shop này bằng IP thật của máy để kiểm tra không?\nChọn No: bỏ qua các shop này.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No)
            if ans == QMessageBox.StandardButton.Cancel:
                return
            self.checker.allow_no_proxy = ans == QMessageBox.StandardButton.Yes
        self.checker.close_after = self.close_after.isChecked()
        n = self.checker.start(ids)
        self.main.status(f"Đang kiểm tra {n} shop trên Shopee (tối đa {self.checker.parallel} shop cùng lúc)...",
                         8000)
        self.refresh()

    def stop(self) -> None:
        self.checker.stop()
        self.refresh()

    def _on_finished(self) -> None:
        self.main.status("Đã kiểm tra xong sức khỏe shop.", 8000)
        self.refresh()

    def check_proxy(self) -> None:
        ids = self.selected_ids() or [p.id for p in self.main.profiles.values()]
        self.main.check_ids(ids)
        QTimer.singleShot(1500, self.refresh)

    def open_violations(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            QMessageBox.information(self, "Mở trang Vi phạm", "Hãy chọn một shop.")
            return
        pid = ids[0]
        url = health.health_config(load_config()).get("violation_url")
        if not self.main.browser.is_open(pid):
            accepted = self.main.open_ids([pid])
            if pid not in accepted:
                return

            def later(opened_pid: int, _channel: str) -> None:
                if opened_pid == pid:
                    self.main.signals.opened.disconnect(later)
                    self._goto(pid, url)

            self.main.signals.opened.connect(later)
            return
        self._goto(pid, url)

    def _goto(self, pid: int, url: str) -> None:
        async def go(ctx):
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            await page.bring_to_front()

        self.main.browser.run_with_context(pid, go)

    def open_shot(self) -> None:
        ids = self.selected_ids()
        scan = self.db.health_rows().get(ids[0]) if len(ids) == 1 else None
        shot = scan.get("screenshot") if scan else ""
        if not shot:
            QMessageBox.information(self, "Ảnh chụp", "Shop này không có ảnh chụp (lần kiểm tra đọc được bình thường).")
            return
        from pathlib import Path

        from .history_tab import _open_path
        _open_path(Path(shot))
