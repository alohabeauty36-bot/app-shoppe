"""Cửa sổ chính: bảng danh sách profile và các thao tác."""

from __future__ import annotations

import logging
import os
import shutil
import sys
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QItemSelectionModel, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QFont, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__, csv_io, paths
from ..backup import backup
from ..browser import CHANNEL_LABELS, BrowserError, BrowserManager
from ..db import Database, Profile, duplicate_ip_ids, find_duplicate_proxies
from ..proxy import ProxyCheckResult, check_proxy
from .dialogs import ProfileDialog, SettingsDialog, ask_yes_no

log = logging.getLogger(__name__)

COLUMNS = ["ID", "Tên shop", "Nhóm", "Nhân viên", "Proxy", "Kiểm tra", "IP", "Quốc gia",
           "Độ trễ", "Trình duyệt", "Mở lần cuối", "Ghi chú"]
(C_ID, C_NAME, C_GROUP, C_STAFF, C_PROXY, C_CHECK, C_IP, C_COUNTRY,
 C_LATENCY, C_BROWSER, C_LAST, C_NOTE) = range(len(COLUMNS))

ALL = "__all__"
GREEN = QColor("#2e7d32")
RED = QColor("#c62828")
ORANGE_BG = QColor("#ffe0b2")
OPEN_BG = QColor("#e8f5e9")


class _Signals(QObject):
    check_done = Signal(int, object, bool)  # profile_id, ProxyCheckResult, mở sau khi kiểm tra
    opened = Signal(int, str)
    closed = Signal(int)
    open_failed = Signal(int, str)
    open_aborted = Signal(int, str)  # không mở được (proxy lỗi, lỗi trình duyệt, bị hủy khỏi hàng chờ)


class MainWindow(QMainWindow):
    def __init__(self, db: Database):
        super().__init__()
        self.db = db
        self.signals = _Signals()
        self.signals.check_done.connect(self._on_check_done)
        self.signals.opened.connect(self._on_opened)
        self.signals.closed.connect(self._on_closed)
        self.signals.open_failed.connect(self._on_open_failed)

        self.browser = BrowserManager(
            on_opened=lambda pid, ch: self.signals.opened.emit(pid, ch),
            on_closed=lambda pid: self.signals.closed.emit(pid),
        )
        self.executor = ThreadPoolExecutor(max_workers=db.get_int_setting("check_workers", 1))
        self.profiles: dict[int, Profile] = {}
        self._dups: set[int] = set()
        self.checking: set[int] = set()
        self.preparing: set[int] = set()  # đang kiểm tra proxy trước khi mở / đang khởi động
        self.open_queue: list[int] = []
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.timeout.connect(self._process_open_queue)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(150)
        self.refresh_timer.timeout.connect(self.refresh_table)

        self.setWindowTitle(f"{APP_NAME} {__version__} - Quản lý profile Shopee")
        self.resize(1280, 720)
        self._build_ui()
        self.reload()

    # ================================================================== UI
    def _build_ui(self) -> None:
        tb = QToolBar("Thao tác")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        def act(text, slot, shortcut=None, tip=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            if tip:
                a.setToolTip(tip)
            return a

        self.act_add = act("➕ Thêm", self.add_profile, "Ctrl+N")
        self.act_edit = act("✏️ Sửa", self.edit_profile, "F2")
        self.act_delete = act("🗑 Xóa", self.delete_profiles, "Delete")
        self.act_open = act("▶ Mở", self.open_selected, "Ctrl+O", "Mở trình duyệt cho các profile đang chọn")
        self.act_close = act("■ Đóng", self.close_selected, None, "Đóng trình duyệt của các profile đang chọn")
        self.act_close_all = act("Đóng tất cả", self.close_all)
        self.act_check = act("🔍 Kiểm tra proxy", self.check_selected, "F5",
                             "Kiểm tra proxy của các dòng đang chọn (không chọn = tất cả)")
        self.act_import = act("Nhập CSV", self.import_csv)
        self.act_export = act("Xuất CSV", self.export_csv)
        self.act_template = act("File CSV mẫu", self.save_template)
        self.act_backup = act("Sao lưu", self.backup_profiles)
        self.act_folder = act("📁 Thư mục", self.open_folder, None, "Mở thư mục dữ liệu của profile")
        self.act_settings = act("⚙ Cài đặt", self.open_settings)

        for a in (self.act_add, self.act_edit, self.act_delete):
            tb.addAction(a)
        tb.addSeparator()
        for a in (self.act_open, self.act_close, self.act_close_all):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.act_check)
        tb.addSeparator()
        for a in (self.act_import, self.act_export, self.act_template, self.act_backup, self.act_folder):
            tb.addAction(a)
        tb.addSeparator()
        tb.addAction(self.act_settings)

        # ----- bộ lọc
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Tìm theo tên shop, nhóm, nhân viên, proxy, IP, ghi chú...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(self.apply_filter)
        self.group_filter = QComboBox()
        self.staff_filter = QComboBox()
        self.status_filter = QComboBox()
        for label, key in (("Mọi trạng thái", ALL), ("Đang mở", "open"), ("Proxy sống", "ok"),
                           ("Proxy lỗi", "fail"), ("Chưa kiểm tra", "unchecked"),
                           ("Trùng proxy/IP", "dup"), ("Chưa có proxy", "noproxy")):
            self.status_filter.addItem(label, key)
        for combo in (self.group_filter, self.staff_filter, self.status_filter):
            combo.currentIndexChanged.connect(self.apply_filter)
            combo.setMinimumWidth(140)

        filters = QHBoxLayout()
        filters.addWidget(self.search_edit, 1)
        filters.addWidget(QLabel("Nhóm:"))
        filters.addWidget(self.group_filter)
        filters.addWidget(QLabel("Nhân viên:"))
        filters.addWidget(self.staff_filter)
        filters.addWidget(self.status_filter)

        # ----- bảng
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setSortIndicator(C_ID, Qt.SortOrder.AscendingOrder)
        for col, width in ((C_ID, 50), (C_NAME, 200), (C_GROUP, 110), (C_STAFF, 100), (C_PROXY, 190),
                           (C_CHECK, 130), (C_IP, 120), (C_COUNTRY, 70), (C_LATENCY, 70),
                           (C_BROWSER, 110), (C_LAST, 140)):
            self.table.setColumnWidth(col, width)
        self.table.doubleClicked.connect(lambda _: self.open_selected())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.itemSelectionChanged.connect(self._update_actions)

        profile_page = QWidget()
        layout = QVBoxLayout(profile_page)
        layout.addWidget(tb)
        layout.addLayout(filters)
        layout.addWidget(self.table)

        from .history_tab import HistoryTab
        from .posting import PostingController
        from .products_tab import ProductsTab

        self.posting = PostingController(self)
        self.products_tab = ProductsTab(self)
        self.history_tab = HistoryTab(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(profile_page, "Profile / Shop")
        self.tabs.addTab(self.products_tab, "Sản phẩm")
        self.tabs.addTab(self.history_tab, HistoryTab.TAB_TITLE)
        self.setCentralWidget(self.tabs)

        self.summary_label = QLabel()
        self.statusBar().addPermanentWidget(self.summary_label)

    def _context_menu(self, pos) -> None:
        menu = QMenu(self)
        for a in (self.act_open, self.act_close, None, self.act_check, None,
                  self.act_edit, self.act_delete, None, self.act_folder):
            if a is None:
                menu.addSeparator()
            else:
                menu.addAction(a)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ================================================================== dữ liệu
    def reload(self) -> None:
        self.profiles = {p.id: p for p in self.db.list_profiles()}
        self._reload_filter_options()
        self.refresh_table()

    def _reload_filter_options(self) -> None:
        for combo, values, all_label in (
            (self.group_filter, self.db.groups(), "Tất cả"),
            (self.staff_filter, self.db.staff_names(), "Tất cả"),
        ):
            current = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(all_label, ALL)
            for v in values:
                combo.addItem(v, v)
            idx = combo.findData(current)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

    def schedule_refresh(self) -> None:
        self.refresh_timer.start()

    def selected_ids(self) -> list[int]:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        ids = []
        for r in rows:
            item = self.table.item(r, C_ID)
            if item is not None and not self.table.isRowHidden(r):
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        return ids

    def refresh_table(self) -> None:
        selected = set(self.selected_ids())
        profiles = list(self.profiles.values())
        dup_proxy = {pid for ids in find_duplicate_proxies(profiles).values() for pid in ids}
        dup_ip = {pid for ids in duplicate_ip_ids(profiles).values() for pid in ids}
        self._dups = dup_proxy | dup_ip

        sort_col = self.table.horizontalHeader().sortIndicatorSection()
        sort_order = self.table.horizontalHeader().sortIndicatorOrder()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(profiles))
        for row, p in enumerate(profiles):
            self._fill_row(row, p, p.id in dup_proxy, p.id in dup_ip)
        self.table.setSortingEnabled(True)
        if 0 <= sort_col < len(COLUMNS):
            self.table.sortItems(sort_col, sort_order)

        self.table.clearSelection()
        sel_model = self.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            if pid in selected:
                sel_model.select(self.table.model().index(r, 0), flags)
        self.apply_filter()
        self._update_summary()
        self._update_actions()

    def _fill_row(self, row: int, p: Profile, dup_proxy: bool, dup_ip: bool) -> None:
        def item(text="", sort_value=None) -> QTableWidgetItem:
            it = QTableWidgetItem(str(text))
            if sort_value is not None:
                it.setData(Qt.ItemDataRole.DisplayRole, sort_value)
            return it

        id_item = item(sort_value=p.id)
        id_item.setData(Qt.ItemDataRole.UserRole, p.id)
        cells = {
            C_ID: id_item,
            C_NAME: item(p.name),
            C_GROUP: item(p.group_name),
            C_STAFF: item(p.staff),
            C_PROXY: item(p.proxy.display() if p.proxy else "(không có)"),
            C_IP: item(p.check_ip),
            C_COUNTRY: item(p.check_country),
            C_LATENCY: item(f"{p.check_latency} ms" if p.check_ok else ""),
            C_LAST: item(p.last_opened_at),
            C_NOTE: item(p.note.replace("\n", " ")),
        }

        # Cột kiểm tra proxy
        if p.id in self.checking:
            check = item("Đang kiểm tra...")
        elif p.proxy_error:
            check = item("Lỗi mật khẩu")
            check.setForeground(QBrush(RED))
            check.setToolTip(p.proxy_error)
        elif p.proxy is None:
            check = item("")
        elif p.check_ok is None:
            check = item("Chưa kiểm tra")
        elif p.check_ok:
            check = item("✔ Sống")
            check.setForeground(QBrush(GREEN))
            check.setToolTip(f"Kiểm tra lúc {p.check_at}")
        else:
            check = item("✖ Lỗi")
            check.setForeground(QBrush(RED))
            check.setToolTip(f"{p.check_error}\nKiểm tra lúc {p.check_at}")
        cells[C_CHECK] = check

        # Cột trình duyệt
        is_open = self.browser.is_open(p.id)
        if is_open:
            browser = item("● Đang mở")
            browser.setForeground(QBrush(GREEN))
            font = QFont()
            font.setBold(True)
            browser.setFont(font)
        elif p.id in self.preparing or self.browser.is_busy(p.id):
            browser = item("Đang mở...")
        elif p.id in self.open_queue:
            browser = item("Chờ mở")
        else:
            browser = item("Đóng")
        cells[C_BROWSER] = browser

        if dup_proxy:
            cells[C_PROXY].setBackground(QBrush(ORANGE_BG))
            cells[C_PROXY].setToolTip("Proxy này đang dùng chung với profile khác")
        if dup_ip:
            cells[C_IP].setBackground(QBrush(ORANGE_BG))
            cells[C_IP].setToolTip("IP này trùng với profile khác (lần kiểm tra gần nhất)")
        if p.note:
            cells[C_NOTE].setToolTip(p.note)

        for col, it in cells.items():
            if is_open and col != C_PROXY and col != C_IP:
                it.setBackground(QBrush(OPEN_BG))
            self.table.setItem(row, col, it)

    def apply_filter(self) -> None:
        text = self.search_edit.text().strip().lower()
        group = self.group_filter.currentData()
        staff = self.staff_filter.currentData()
        status = self.status_filter.currentData()
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            p = self.profiles.get(pid)
            visible = p is not None
            if visible and group not in (None, ALL):
                visible = p.group_name == group
            if visible and staff not in (None, ALL):
                visible = p.staff == staff
            if visible and status not in (None, ALL):
                visible = {
                    "open": self.browser.is_open(pid),
                    "ok": p.check_ok is True,
                    "fail": p.check_ok is False or bool(p.proxy_error),
                    "unchecked": p.proxy is not None and p.check_ok is None,
                    "dup": pid in self._dups,
                    "noproxy": p.proxy is None,
                }[status]
            if visible and text:
                hay = " ".join([
                    p.name, p.group_name, p.staff, p.note, p.check_ip,
                    p.proxy.address if p.proxy else "",
                ]).lower()
                visible = text in hay
            self.table.setRowHidden(r, not visible)

    def _update_summary(self) -> None:
        ps = list(self.profiles.values())
        total = len(ps)
        opened = len(self.browser.open_ids())
        ok = sum(1 for p in ps if p.check_ok is True)
        fail = sum(1 for p in ps if p.check_ok is False)
        dup = len(self._dups)
        self.summary_label.setText(
            f"Tổng: {total}  |  Đang mở: {opened}  |  Proxy sống: {ok}  |  Proxy lỗi: {fail}"
            + (f"  |  ⚠ Trùng proxy/IP: {dup}" if dup else "")
        )

    def _update_actions(self) -> None:
        n = len(self.selected_ids())
        self.act_edit.setEnabled(n == 1)
        self.act_delete.setEnabled(n >= 1)
        self.act_open.setEnabled(n >= 1)
        self.act_close.setEnabled(n >= 1)
        self.act_folder.setEnabled(n == 1)

    def status(self, text: str, ms: int = 8000) -> None:
        self.statusBar().showMessage(text, ms)

    # ================================================================== thêm/sửa/xóa
    def add_profile(self) -> None:
        dlg = ProfileDialog(self, self.db, None, list(self.profiles.values()))
        if dlg.exec() and dlg.result_profile:
            p = self.db.add_profile(dlg.result_profile)
            self.profiles[p.id] = p
            self._reload_filter_options()
            self.refresh_table()
            self.status(f"Đã thêm profile {p.name}")

    def edit_profile(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        p = self.db.get_profile(ids[0])
        if p is None:
            return
        dlg = ProfileDialog(self, self.db, p, list(self.profiles.values()))
        if dlg.exec() and dlg.result_profile:
            updated = self.db.update_profile(dlg.result_profile)
            self.profiles[updated.id] = updated
            self._reload_filter_options()
            self.refresh_table()
            msg = f"Đã lưu {updated.name}"
            if self.browser.is_open(updated.id):
                msg += " (thay đổi proxy có hiệu lực ở lần mở sau)"
            self.status(msg)

    def delete_profiles(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        open_ids = [i for i in ids if self.browser.is_open(i) or self.browser.is_busy(i)]
        if open_ids:
            QMessageBox.warning(self, "Đang mở", "Hãy đóng trình duyệt của các profile này trước khi xóa.")
            return
        names = ", ".join(self.profiles[i].name for i in ids[:5]) + ("..." if len(ids) > 5 else "")
        ok, delete_folder = ask_yes_no(
            self, "Xóa profile",
            f"Xóa {len(ids)} profile: {names}?",
            "Xóa luôn thư mục dữ liệu trình duyệt (mất đăng nhập Shopee, không khôi phục được)",
        )
        if not ok:
            return
        for pid in ids:
            p = self.profiles.pop(pid, None)
            self.db.delete_profile(pid)
            if delete_folder and p and p.folder:
                shutil.rmtree(paths.profiles_dir() / p.folder, ignore_errors=True)
        self._reload_filter_options()
        self.refresh_table()
        self.status(f"Đã xóa {len(ids)} profile")

    # ================================================================== kiểm tra proxy
    def check_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            ids = [p.id for p in self.profiles.values()]
        self.check_ids(ids)

    def check_ids(self, ids: list[int]) -> None:
        todo = [i for i in ids if i in self.profiles and self.profiles[i].proxy and i not in self.checking
                and not self.profiles[i].proxy_error]
        if not todo:
            self.status("Không có proxy nào để kiểm tra.")
            return
        for pid in todo:
            self._submit_check(pid, open_after=False)
        self.status(f"Đang kiểm tra {len(todo)} proxy...")
        self.schedule_refresh()

    def _submit_check(self, pid: int, open_after: bool) -> None:
        proxy = self.profiles[pid].proxy
        self.checking.add(pid)

        def done(f: Future) -> None:
            if f.cancelled():
                return
            exc = f.exception()
            result = f.result() if exc is None else ProxyCheckResult(False, error=str(exc))
            self.signals.check_done.emit(pid, result, open_after)

        self.executor.submit(check_proxy, proxy).add_done_callback(done)

    def _on_check_done(self, pid: int, result: ProxyCheckResult, open_after: bool) -> None:
        self.checking.discard(pid)
        if pid not in self.profiles:
            self.preparing.discard(pid)
            return
        self.db.save_check_result(pid, result.ok, result.ip, result.country, result.latency_ms, result.error)
        self.profiles[pid] = self.db.get_profile(pid)
        if open_after:
            if result.ok:
                self._launch(pid)
            else:
                self.preparing.discard(pid)
                self.status(f"Không mở {self.profiles[pid].name}: proxy lỗi - {result.error}", 15000)
                self.signals.open_aborted.emit(pid, f"Proxy lỗi: {result.error}")
        if not self.checking:
            self.status("Đã kiểm tra xong proxy.")
        self.schedule_refresh()

    # ================================================================== mở/đóng trình duyệt
    def open_selected(self) -> None:
        self.open_ids(self.selected_ids())

    def is_opening(self, pid: int) -> bool:
        return pid in self.preparing or pid in self.open_queue or self.browser.is_busy(pid)

    def open_ids(self, requested: list[int]) -> list[int]:
        """Mở các profile (có hỏi xác nhận nếu cần). Trả về các profile đã mở hoặc đang được mở."""
        already = [i for i in requested if self.browser.is_open(i) or self.is_opening(i)]
        ids = [i for i in requested if i in self.profiles and i not in already]
        if not ids:
            return already
        no_proxy = [i for i in ids if self.profiles[i].proxy is None]
        if no_proxy:
            names = ", ".join(self.profiles[i].name for i in no_proxy[:5])
            ok, _ = ask_yes_no(self, "Chưa có proxy",
                               f"{len(no_proxy)} profile chưa có proxy ({names}) sẽ dùng IP thật của máy. "
                               "Vẫn mở các profile này?")
            if not ok:
                ids = [i for i in ids if i not in no_proxy]
        bad = []
        for i in list(ids):
            p = self.profiles[i]
            problem = p.proxy_error or (p.proxy.browser_problem() if p.proxy else None)
            if problem:
                bad.append(f"{p.name}: {problem}")
                ids.remove(i)
        if bad:
            QMessageBox.warning(self, "Không mở được", "\n".join(bad))
        if not ids:
            return already
        was_idle = not self.open_queue and not self.open_timer.isActive()
        self.open_queue.extend(ids)
        if was_idle:
            self._process_open_queue()
        self.schedule_refresh()
        return already + ids

    def _process_open_queue(self) -> None:
        if not self.open_queue:
            return
        pid = self.open_queue.pop(0)
        if pid in self.profiles:
            self._start_open(pid)
        if self.open_queue:
            self.open_timer.start(self.db.get_int_setting("open_delay_sec") * 1000)
        self.schedule_refresh()

    def _start_open(self, pid: int) -> None:
        p = self.profiles[pid]
        self.preparing.add(pid)
        if p.proxy and self.db.get_setting("check_before_open") == "1":
            self.status(f"Đang kiểm tra proxy của {p.name}...")
            self._submit_check(pid, open_after=True)
        else:
            self._launch(pid)

    def _launch(self, pid: int) -> None:
        p = self.profiles[pid]
        channel = self.db.get_setting("browser_channel") or "chrome"
        try:
            future = self.browser.open_profile(
                pid,
                paths.profiles_dir() / p.folder,
                p.proxy.playwright_proxy() if p.proxy else None,
                p.start_url,
                channel,
            )
        except BrowserError as exc:
            self.preparing.discard(pid)
            self.status(f"{p.name}: {exc}")
            if not self.browser.is_open(pid):
                self.signals.open_aborted.emit(pid, str(exc))
            return

        def done(f: Future) -> None:
            exc = f.exception()
            if exc is not None:
                self.signals.open_failed.emit(pid, str(exc))

        future.add_done_callback(done)
        self.status(f"Đang mở {p.name}...")

    def _on_opened(self, pid: int, channel: str) -> None:
        self.preparing.discard(pid)
        self.db.mark_opened(pid)
        if pid in self.profiles:
            self.profiles[pid] = self.db.get_profile(pid)
            wanted = self.db.get_setting("browser_channel")
            extra = "" if channel == wanted else f" (dùng {CHANNEL_LABELS.get(channel, channel)})"
            self.status(f"Đã mở {self.profiles[pid].name}{extra}")
        self.schedule_refresh()

    def _on_open_failed(self, pid: int, message: str) -> None:
        self.preparing.discard(pid)
        name = self.profiles[pid].name if pid in self.profiles else f"#{pid}"
        log.error("Mở %s thất bại: %s", name, message)
        self.signals.open_aborted.emit(pid, message)
        QMessageBox.warning(self, "Không mở được trình duyệt", f"{name}\n\n{message}")
        self.schedule_refresh()

    def _on_closed(self, pid: int) -> None:
        if pid in self.profiles:
            self.status(f"Đã đóng {self.profiles[pid].name}")
        self.schedule_refresh()

    def close_selected(self) -> None:
        ids = self.selected_ids()
        for pid in [i for i in self.open_queue if i in ids]:
            self.signals.open_aborted.emit(pid, "Đã hủy mở profile")
        self.open_queue = [i for i in self.open_queue if i not in ids]
        for pid in ids:
            if self.browser.is_open(pid):
                self.browser.close_profile(pid)
        self.schedule_refresh()

    def close_all(self) -> None:
        for pid in self.open_queue:
            self.signals.open_aborted.emit(pid, "Đã hủy mở profile")
        self.open_queue.clear()
        self.open_timer.stop()
        for pid in self.browser.open_ids():
            self.browser.close_profile(pid)
        self.schedule_refresh()

    # ================================================================== CSV
    def import_csv(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Nhập danh sách profile", "", "CSV (*.csv);;Tất cả (*.*)")
        if not path:
            return
        try:
            result = csv_io.read_csv(path)
        except (OSError, UnicodeDecodeError) as exc:
            QMessageBox.warning(self, "Lỗi đọc file", f"Không đọc được file (cần lưu dạng CSV UTF-8):\n{exc}")
            return
        if not result.profiles:
            QMessageBox.warning(self, "Không có dữ liệu", "\n".join(result.errors) or "Không có dòng nào.")
            return
        msg = f"Sẽ thêm {len(result.profiles)} profile."
        if result.errors:
            msg += f"\n\nBỏ qua {len(result.errors)} dòng lỗi:\n" + "\n".join(result.errors[:10])
            if len(result.errors) > 10:
                msg += "\n..."
        ok, _ = ask_yes_no(self, "Nhập CSV", msg)
        if not ok:
            return
        for p in result.profiles:
            new = self.db.add_profile(p)
            self.profiles[new.id] = new
        self._reload_filter_options()
        self.refresh_table()
        self.status(f"Đã nhập {len(result.profiles)} profile")

    def export_csv(self) -> None:
        ids = self.selected_ids() or [p.id for p in self.profiles.values()]
        if not ids:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Xuất danh sách profile", "profiles.csv", "CSV (*.csv)")
        if not path:
            return
        include_pw, _ = ask_yes_no(
            self, "Xuất CSV",
            "Xuất kèm tên đăng nhập và mật khẩu proxy?\n\n"
            "Chọn Có nếu dùng file này để chuyển sang máy khác. Hãy giữ file cẩn thận.",
        )
        try:
            csv_io.write_csv(path, [self.profiles[i] for i in ids], include_password=include_pw)
        except OSError as exc:
            QMessageBox.warning(self, "Lỗi ghi file", str(exc))
            return
        self.status(f"Đã xuất {len(ids)} profile ra {path}")

    def save_template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Lưu file CSV mẫu", "mau_profiles.csv", "CSV (*.csv)")
        if path:
            csv_io.write_template(path)
            self.status(f"Đã lưu file mẫu: {path}")

    # ================================================================== khác
    def backup_profiles(self) -> None:
        ids = self.selected_ids() or [p.id for p in self.profiles.values()]
        open_ids = [i for i in ids if self.browser.is_open(i)]
        if open_ids:
            QMessageBox.warning(self, "Đang mở",
                                "Hãy đóng trình duyệt của các profile cần sao lưu trước (file đang dùng sẽ bị khóa).")
            return
        ok, _ = ask_yes_no(self, "Sao lưu",
                           f"Sao lưu database và {len(ids)} thư mục profile ra file .zip?\n"
                           "Có thể mất vài phút nếu nhiều profile.")
        if not ok:
            return
        self.setCursor(Qt.CursorShape.WaitCursor)
        try:
            zip_path = backup(self.db, paths.profiles_dir(), [self.profiles[i].folder for i in ids],
                              paths.backups_dir())
        except OSError as exc:
            QMessageBox.warning(self, "Lỗi sao lưu", str(exc))
            return
        finally:
            self.unsetCursor()
        self.status(f"Đã sao lưu: {zip_path}", 15000)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(zip_path.parent)))

    def open_folder(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        folder = paths.profiles_dir() / self.profiles[ids[0]].folder
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(folder)  # noqa: S606
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def open_settings(self) -> None:
        dlg = SettingsDialog(self, self.db)
        if dlg.exec():
            workers = self.db.get_int_setting("check_workers", 1)
            if workers != self.executor._max_workers:
                old = self.executor
                self.executor = ThreadPoolExecutor(max_workers=workers)
                old.shutdown(wait=False)
            self.status("Đã lưu cài đặt")

    def closeEvent(self, event) -> None:  # noqa: N802
        opened = self.browser.open_ids()
        active_jobs = self.posting.active_count()
        if opened or active_jobs:
            extra = f"\nCòn {active_jobs} lượt đăng sản phẩm chưa xong." if active_jobs else ""
            ok, _ = ask_yes_no(self, "Thoát", f"Đang mở {len(opened)} trình duyệt.{extra}\nĐóng tất cả và thoát?")
            if not ok:
                event.ignore()
                return
        self.open_timer.stop()
        self.open_queue.clear()
        self.statusBar().showMessage("Đang đóng trình duyệt...")
        self.setCursor(Qt.CursorShape.WaitCursor)
        self.posting.shutdown()
        self.browser.shutdown()
        self.executor.shutdown(wait=False, cancel_futures=True)
        event.accept()
