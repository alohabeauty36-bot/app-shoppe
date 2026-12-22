"""Cửa sổ chính: bảng danh sách profile và các thao tác."""

from __future__ import annotations

import logging
import os
import shutil
import sys
from concurrent.futures import Future, ThreadPoolExecutor

from PySide6.QtCore import QItemSelectionModel, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__, csv_io, library, paths, post_sync, remote_config, updater
from ..account import FULL_PLANS, UNLIMITED, Limits
from ..backup import backup
from ..browser import CHANNEL_LABELS, BrowserError, BrowserManager
from ..db import Database, Profile, duplicate_ip_ids, find_duplicate_proxies
from ..proxy import ProxyCheckResult, check_proxy
from . import theme
from .dialogs import ProfileDialog, SettingsDialog, ask_yes_no
from .widgets import ActionBar, EmptyState, SideNav, StatsBar

log = logging.getLogger(__name__)

COLUMNS = ["ID", "Tên shop", "Nhóm", "Nhân viên", "Proxy", "Kiểm tra", "IP", "Quốc gia",
           "Độ trễ", "Trình duyệt", "Mở lần cuối", "Ghi chú"]
(C_ID, C_NAME, C_GROUP, C_STAFF, C_PROXY, C_CHECK, C_IP, C_COUNTRY,
 C_LATENCY, C_BROWSER, C_LAST, C_NOTE) = range(len(COLUMNS))

ALL = "__all__"
ORANGE_BG = QColor("#FFE8D6")
OPEN_BG = QColor("#F0FBF3")
UPDATE_CHECK_MS = 6 * 3600 * 1000  # tự kiểm tra lại mỗi 6 giờ khi app mở lâu


class _Signals(QObject):
    check_done = Signal(int, object, bool)  # profile_id, ProxyCheckResult, mở sau khi kiểm tra
    opened = Signal(int, str)
    closed = Signal(int)
    open_failed = Signal(int, str)
    open_aborted = Signal(int, str)  # không mở được (proxy lỗi, lỗi trình duyệt, bị hủy khỏi hàng chờ)


class MainWindow(QMainWindow):
    def __init__(self, db: Database, after_update: bool = False, account=None):
        super().__init__()
        self.db = db
        self.account = account      # login.AccountController, None = chế độ nội bộ không đăng nhập
        self.account_locked = False
        self._force_quit = False
        self._login_open = False
        self.update_info: updater.UpdateInfo | None = None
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
        self._quiet_open: set[int] = set()   # profile đang được mở tự động: lỗi thì không hiện hộp thoại
        self.preparing: set[int] = set()  # đang kiểm tra proxy trước khi mở / đang khởi động
        self.open_queue: list[int] = []
        self.open_timer = QTimer(self)
        self.open_timer.setSingleShot(True)
        self.open_timer.timeout.connect(self._process_open_queue)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(150)
        self.refresh_timer.timeout.connect(self.refresh_table)

        self.setWindowTitle(f"{APP_NAME} {__version__} - Quản lý đa shop Shopee")
        self.setWindowIcon(theme.app_icon())
        self.resize(1360, 780)
        self.setMinimumSize(1000, 600)
        self._build_ui()
        self.reload()

        # Cập nhật: dọn file tải về của lần trước, tự kiểm tra bản mới sau khi app mở.
        QTimer.singleShot(0, self._cleanup_update_files)
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(UPDATE_CHECK_MS)
        self.update_timer.timeout.connect(self._auto_check_update)
        self.update_timer.start()
        QTimer.singleShot(4000, self._auto_check_update)
        if after_update:
            from .update_dialog import show_after_update
            QTimer.singleShot(400, lambda: show_after_update(self))
        elif sys.platform == "win32" and self.db.get_setting("shortcut_offered") != "1":
            QTimer.singleShot(1500, self._offer_desktop_shortcut)

    # ================================================================== UI
    def _build_ui(self) -> None:
        profile_page = QWidget()
        tb = ActionBar(profile_page)
        self.act_add = tb.add("Thêm profile", self.add_profile, "plus", "Thêm profile / shop mới", "Ctrl+N",
                              primary=True)
        self.act_edit = tb.add("Sửa", self.edit_profile, "edit", None, "F2")
        self.act_delete = tb.add("Xóa", self.delete_profiles, "trash", None, "Delete")
        tb.addSeparator()
        self.act_open = tb.add("Mở", self.open_selected, "play",
                               "Mở trình duyệt cho các profile đang chọn", "Ctrl+O")
        self.act_close = tb.add("Đóng", self.close_selected, "stop", "Đóng trình duyệt của các profile đang chọn")
        self.act_close_all = tb.add("Đóng tất cả", self.close_all, "close_all", "Đóng mọi trình duyệt đang mở")
        tb.addSeparator()
        self.act_check = tb.add("Kiểm tra proxy", self.check_selected, "shield",
                                "Kiểm tra proxy của các dòng đang chọn (không chọn = tất cả)", "F5")
        tb.addSeparator()
        self.act_import = tb.make("Nhập CSV...", self.import_csv, "import")
        self.act_export = tb.make("Xuất CSV...", self.export_csv, "export")
        self.act_template = tb.make("Lưu file CSV mẫu...", self.save_template, "file")
        self.act_backup = tb.make("Sao lưu ra file .zip...", self.backup_profiles, "archive",
                                  "Sao lưu database và thư mục profile ra file .zip")
        self.act_folder = tb.make("Mở thư mục profile", self.open_folder, "folder",
                                  "Mở thư mục dữ liệu trình duyệt của profile đang chọn")
        tb.add_menu("Dữ liệu", "archive", [self.act_import, self.act_export, self.act_template, None,
                                           self.act_backup, self.act_folder],
                    "Nhập / xuất danh sách profile (CSV mở được bằng Excel), sao lưu, mở thư mục")

        # ----- bộ lọc
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Tìm theo tên shop, nhóm, nhân viên, proxy, IP, ghi chú...")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.addAction(theme.icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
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
            combo.setMinimumWidth(150)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        filters.addWidget(self.search_edit, 1)
        filters.addSpacing(6)
        filters.addWidget(QLabel("Nhóm"))
        filters.addWidget(self.group_filter)
        filters.addWidget(QLabel("Nhân viên"))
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
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.pill_delegate = theme.PillDelegate(self.table)
        for col in (C_CHECK, C_BROWSER):
            self.table.setItemDelegateForColumn(col, self.pill_delegate)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setSortIndicator(C_ID, Qt.SortOrder.AscendingOrder)
        for col, width in ((C_ID, 50), (C_NAME, 170), (C_GROUP, 88), (C_STAFF, 88), (C_PROXY, 165),
                           (C_CHECK, 122), (C_IP, 112), (C_COUNTRY, 80), (C_LATENCY, 72),
                           (C_BROWSER, 112), (C_LAST, 140)):
            self.table.setColumnWidth(col, width)
        self.table.doubleClicked.connect(lambda _: self.open_selected())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.itemSelectionChanged.connect(self._update_actions)

        self.empty = EmptyState(self.table, "users", "Chưa có profile nào",
                                "Mỗi profile là một tài khoản Shopee với trình duyệt và proxy riêng. "
                                "Thêm từng profile hoặc nhập cả danh sách từ file CSV.",
                                "Thêm profile đầu tiên", self.add_profile)

        layout = QVBoxLayout(profile_page)
        layout.setSpacing(10)
        layout.addWidget(tb)
        layout.addLayout(filters)
        layout.addWidget(self.table)

        from .history_tab import HistoryTab
        from .posting import PostingController
        from .products_tab import ProductsTab

        self.posting = PostingController(self)
        self.products_tab = ProductsTab(self)
        self.history_tab = HistoryTab(self)
        self.stats = StatsBar()
        self.tabs = SideNav(APP_NAME, "Quản lý đa shop Shopee")
        self.tabs.addTab(profile_page, "Profile / Shop", "store",
                         "Mỗi shop một trình duyệt riêng, mỗi trình duyệt một proxy", self.stats)
        self.tabs.addTab(self.products_tab, "Sản phẩm", "box",
                         "Nhập sản phẩm từ Excel, kiểm tra và đăng lên nhiều shop")
        self.tabs.addTab(self.history_tab, HistoryTab.TAB_TITLE, "activity",
                         "Từng bước của mỗi lượt đăng, lỗi và việc cần bạn xử lý")
        from .health_tab import HealthTab

        self.health_tab = HealthTab(self)
        self.tabs.addTab(self.health_tab, HealthTab.TAB_TITLE, "heart",
                         "Proxy, đăng nhập, sản phẩm vi phạm, Sao Quả Tạ của từng shop")
        from .notifier import Notifier

        self.notifier = Notifier(self)
        self.health_tab.checker.finished.connect(lambda: self.notifier.on_health(self.health_tab.checker.last_run))
        self.btn_update = self.tabs.add_system_button("Cập nhật", "update", self.open_update)
        self.btn_update.setToolTip("Kiểm tra và cài bản mới")
        self.tabs.add_system_button("Cài đặt", "settings", self.open_settings)
        self.tabs.add_system_button("Giới thiệu", "info", self.open_about)
        self.tabs.version_label.setText(f"Phiên bản {__version__}")
        self.account_card = None
        if self.account is not None:
            self.account_card = self.tabs.add_account_card(self.open_account)
            self.account.changed.connect(self._on_account_changed)
            self.account.posts_merged.connect(self.schedule_refresh)
            self.account.config_changed.connect(self._on_remote_config)
            self.account.locked.connect(self._on_account_locked)
            self._show_account()
        if self.account is not None:
            # Thông báo người bán viết ở trang quản trị: dải trên cùng, nằm cạnh thanh bên
            from .notice_bar import NoticeBar

            self.notice_bar = NoticeBar(self.db)
            self.tabs.add_top_widget(self.notice_bar)
            QTimer.singleShot(0, self.check_library)
        self.setCentralWidget(self.tabs)
        self.statusBar().setSizeGripEnabled(False)

    # ================================================================== tài khoản, gói
    @property
    def limits(self) -> Limits:
        return self.account.limits if self.account is not None else UNLIMITED

    def allowed_profile_ids(self) -> set[int]:
        """Shop dùng được theo gói: các shop thêm trước được giữ, phần vượt gói bị khóa (không xóa)."""
        ids = sorted(self.profiles)
        return set(ids if self.limits.max_shops is None else ids[:self.limits.max_shops])

    def shop_block_reason(self, pid: int) -> str:
        if self.account_locked:
            return "Cần đăng nhập lại tài khoản phần mềm"
        if pid in self.profiles and pid not in self.allowed_profile_ids():
            return f"Shop vượt quá {self.limits.max_shops} shop của gói {self.account.account.plan_name}"
        return ""

    def _room_for_shops(self, wanted: int) -> int:
        """Số shop được thêm (tối đa ``wanted``); hết chỗ thì báo."""
        cap = self.limits.max_shops
        room = wanted if cap is None else max(0, min(wanted, cap - len(self.profiles)))
        if room == 0 and wanted:
            QMessageBox.information(
                self, "Đủ số shop của gói",
                f"Gói {self.account.account.plan_name} quản lý tối đa {cap} shop, bạn đang có "
                f"{len(self.profiles)}.\n{remote_config.renew_text(self.db)}")
        return room

    def shop_gate(self, pid: int):
        """Hàm khai shop với máy chủ trước khi đăng (chạy ở luồng nền). None = chế độ nội bộ."""
        if self.account is None or not self.account.logged_in:
            return None
        client, name = self.account.client, self.profiles[pid].name if pid in self.profiles else ""
        return lambda key: post_sync.check_shop(client, self.db, pid, name, key)

    def media_loader(self, product, frame: str):
        """Hàm tải ảnh, video của một sản phẩm kho (chạy ở luồng nền khi đăng)."""
        if self.account is None or not self.account.logged_in:
            return None
        client, limits = self.account.client, self.limits
        return lambda progress, cancelled, shop="": library.prepare(client, product, limits, frame, progress, cancelled,
                                                                   shop=shop)

    def _show_account(self) -> None:
        from .login import account_summary

        a = self.account.account
        if a is not None:
            text, warn = account_summary(self.account)
            self.account_card.set_account(a.display_name, a.plan_name, text, a.plan in FULL_PLANS, warn)

    def _on_account_changed(self) -> None:
        self._show_account()
        self.schedule_refresh()
        self.check_library()

    # ---------------------------------------------------------------- kho có thay đổi
    def check_library(self) -> None:
        """Máy chủ báo phiên bản kho khác lần đồng bộ trước: hiện dải "Kho có sản phẩm mới" cho khách tự quyết."""
        if getattr(self, "notice_bar", None) is None or self.account is None or not self.account.logged_in:
            return
        text = library.change_notice(self.db, self.account.client.library)
        self.notice_bar.set_library(text, self.products_tab.sync_library, self._library_later)

    def _library_later(self) -> None:
        if self.account is not None and self.account.client.library:
            self.db.set_setting(library.LATER_KEY, self.account.client.library["version"])
        self.notice_bar.set_library("")

    def library_synced(self) -> None:
        """Đồng bộ kho xong: nhớ phiên bản kho, bỏ dải báo."""
        info = self.account.client.library if self.account is not None else None
        if info:
            self.db.set_setting(library.SEEN_KEY, info["version"])
        if getattr(self, "notice_bar", None) is not None:
            self.notice_bar.set_library("")

    def _on_remote_config(self) -> None:
        self._apply_workers()
        self.status("Đã nhận cài đặt mới từ người bán phần mềm")
        if getattr(self, "notice_bar", None) is not None:
            self.notice_bar.reload()

    def open_account(self) -> None:
        from .login import AccountDialog

        dlg = AccountDialog(self, self.account, len(self.profiles))
        dlg.logout_requested.connect(self.logout)
        dlg.exec()

    def logout(self) -> None:
        active = self.posting.active_count()
        if active:
            QMessageBox.warning(self, "Đang đăng sản phẩm",
                                f"Còn {active} lượt đăng chưa xong. Chờ xong hoặc hủy rồi đăng xuất.")
            return
        ok, _ = ask_yes_no(self, "Đăng xuất", "Đăng xuất khỏi phần mềm?\n"
                                              "Shop, sản phẩm và lịch đăng trên máy được giữ nguyên.")
        if ok:
            self.account.logout()
            self._login_again("")

    def _on_account_locked(self, message: str) -> None:
        log.info("Tài khoản bị khóa trong app: %s", message)
        # Hiện trang đăng nhập ở lượt sau của vòng lặp, sau khi hộp thoại Tài khoản (nếu có) đã đóng
        self.account_locked = True
        QTimer.singleShot(0, lambda: self._login_again(message))

    def _login_again(self, message: str) -> None:
        """Chờ đăng nhập lại (tự đăng xuất thì ẩn cửa sổ chính). Đóng trang đăng nhập = thoát app."""
        from .login import LoginDialog

        if self._login_open:
            return
        self._login_open = True
        self.account_locked = True
        app = QApplication.instance()
        quit_on_close = app.quitOnLastWindowClosed()
        app.setQuitOnLastWindowClosed(False)
        if not message:
            self.hide()
        try:
            ok = LoginDialog(self.account, message, auto_resume=False, host=self).exec()
        finally:
            self._login_open = False
            app.setQuitOnLastWindowClosed(quit_on_close)
        if not ok:
            self.force_quit()
            return
        self.account_locked = False
        self.show()
        self.products_tab.refresh()
        QTimer.singleShot(0, self.posting.tick)

    def _context_menu(self, pos) -> None:
        if not self.selected_ids():
            return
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
            theme.set_pill(check, "info")
        elif p.proxy_error:
            check = item("Lỗi mật khẩu")
            theme.set_pill(check, "danger")
            check.setToolTip(p.proxy_error)
        elif p.proxy is None:
            check = item("Không proxy")
            theme.set_pill(check, "neutral")
        elif p.check_ok is None:
            check = item("Chưa kiểm tra")
            theme.set_pill(check, "neutral")
        elif p.check_ok:
            check = item("✔ Sống")
            theme.set_pill(check, "success")
            check.setToolTip(f"Kiểm tra lúc {p.check_at}")
        else:
            check = item("✖ Lỗi")
            theme.set_pill(check, "danger")
            check.setToolTip(f"{p.check_error}\nKiểm tra lúc {p.check_at}")
        cells[C_CHECK] = check

        # Cột trình duyệt
        is_open = self.browser.is_open(p.id)
        blocked = "" if is_open else self.shop_block_reason(p.id)
        if blocked:
            browser = item("Ngoài gói")
            theme.set_pill(browser, "warning")
            browser.setToolTip(blocked)
        elif is_open:
            browser = item("● Đang mở")
            theme.set_pill(browser, "success")
        elif p.id in self.preparing or self.browser.is_busy(p.id):
            browser = item("Đang mở...")
            theme.set_pill(browser, "info")
        elif p.id in self.open_queue:
            browser = item("Chờ mở")
            theme.set_pill(browser, "warning")
        else:
            browser = item("Đóng")
            browser.setForeground(QBrush(QColor(theme.MUTED)))
        cells[C_BROWSER] = browser
        name_font = QFont()
        name_font.setWeight(QFont.Weight.DemiBold)
        cells[C_NAME].setFont(name_font)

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
        stats = [("profile", total, None), ("đang mở", opened, "success"), ("proxy sống", ok, "success"),
                 ("proxy lỗi", fail, "danger" if fail else None)]
        if dup:
            stats.append(("trùng proxy/IP", dup, "warning"))
        self.stats.set_stats(stats)
        self.empty.set_shown(total == 0)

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
        if not self._room_for_shops(1):
            return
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
                self._quiet_open.discard(pid)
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

    def open_ids(self, requested: list[int], interactive: bool = True, allow_no_proxy: bool = False) -> list[int]:
        """Mở các profile (có hỏi xác nhận nếu cần). Trả về các profile đã mở hoặc đang được mở.

        interactive=False (lượt đăng theo lịch, có thể không ai ngồi máy): không hiện hộp thoại nào;
        profile chưa có proxy chỉ mở khi allow_no_proxy, profile proxy lỗi thì không mở.
        """
        already = [i for i in requested if self.browser.is_open(i) or self.is_opening(i)]
        ids = [i for i in requested if i in self.profiles and i not in already]
        blocked = [i for i in ids if self.shop_block_reason(i)]
        if blocked:
            ids = [i for i in ids if i not in blocked]
            self.status(f"Không mở {self.profiles[blocked[0]].name}: {self.shop_block_reason(blocked[0])}", 15000)
        if not ids:
            return already
        no_proxy = [i for i in ids if self.profiles[i].proxy is None]
        if not interactive:
            self._quiet_open.update(ids)
        if no_proxy and not interactive:
            if not allow_no_proxy:
                ids = [i for i in ids if i not in no_proxy]
        elif no_proxy:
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
        if bad and interactive:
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
        self._quiet_open.discard(pid)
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
        if pid in self._quiet_open:   # mở tự động (theo lịch / kiểm tra sức khỏe): không hiện hộp thoại
            self._quiet_open.discard(pid)
            self.status(f"Không mở được {name}: {message}", 15000)
        else:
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
        room = self._room_for_shops(len(result.profiles))
        if not room:
            return
        msg = f"Sẽ thêm {room} profile."
        if room < len(result.profiles):
            msg += (f"\nFile có {len(result.profiles)} profile, gói hiện tại chỉ còn chỗ cho {room} "
                    "nên app lấy các dòng đầu.")
            result.profiles = result.profiles[:room]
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
            self._apply_workers()
            self.status("Đã lưu cài đặt")

    def _apply_workers(self) -> None:
        workers = self.db.get_int_setting("check_workers", 1)
        if workers != self.executor._max_workers:
            old = self.executor
            self.executor = ThreadPoolExecutor(max_workers=workers)
            old.shutdown(wait=False)

    # ================================================================== cập nhật / giới thiệu
    def _cleanup_update_files(self) -> None:
        try:
            updater.cleanup_downloads()
            library.prune_cache()
        except OSError:
            log.debug("Không dọn được thư mục cập nhật", exc_info=True)

    def _offer_desktop_shortcut(self) -> None:
        """Lần đầu mở app: hỏi một lần có tạo lối tắt ngoài Desktop không."""
        self.db.set_setting("shortcut_offered", "1")
        ok, _ = ask_yes_no(self, "Lối tắt ngoài Desktop",
                           "Tạo biểu tượng App Shoppe ngoài màn hình Desktop để lần sau bấm đúp là mở?\n\n"
                           "(Làm lại bất cứ lúc nào ở Giới thiệu → Tạo lối tắt ngoài Desktop.)")
        if not ok:
            return
        from ..shortcut import create_desktop_shortcut

        try:
            create_desktop_shortcut()
            self.status("Đã tạo lối tắt App Shoppe ngoài Desktop.")
        except Exception as exc:  # noqa: BLE001
            log.warning("Không tạo được lối tắt: %s", exc)
            self.status(f"Không tạo được lối tắt: {exc}", 15000)

    def _auto_check_update(self) -> None:
        if self.db.get_setting("auto_check_update") == "0":
            return
        from .update_dialog import check_async

        check_async(self.set_update_info, lambda msg: log.info("Tự kiểm tra cập nhật: %s", msg))

    def set_update_info(self, info: updater.UpdateInfo) -> None:
        was_known = self.update_info is not None and self.update_info.available
        self.update_info = info
        self.btn_update.set_dot(info.available)
        if info.available:
            self.btn_update.setText("Có bản mới")
            self.btn_update.setToolTip(f"Có bản mới {info.latest_label}. Bấm để cập nhật.")
            if not was_known:
                self.status(f"Đã có bản mới {info.latest_label}: bấm \"Có bản mới\" ở cột trái để cập nhật.",
                            20000)
        else:
            self.btn_update.setText("Cập nhật")
            self.btn_update.setToolTip("Bạn đang dùng bản mới nhất")

    def open_update(self) -> None:
        from .update_dialog import UpdateDialog

        info = self.update_info if self.update_info and self.update_info.available else None
        UpdateDialog(self, info).exec()

    def open_about(self) -> None:
        from .update_dialog import AboutDialog

        AboutDialog(self).exec()

    def prepare_for_update(self) -> bool:
        """Hỏi trước khi cập nhật. App sẽ thoát và mở lại nên phải đóng trình duyệt."""
        active_jobs = self.posting.active_count()
        if active_jobs:
            QMessageBox.warning(self, "Đang đăng sản phẩm",
                                f"Còn {active_jobs} lượt đăng sản phẩm chưa xong.\n"
                                "Hãy chờ xong hoặc hủy các lượt đó rồi cập nhật.")
            return False
        opened = self.browser.open_ids()
        text = "App sẽ tải bản mới, cài đặt rồi tự khởi động lại.\n" \
               "Dữ liệu, profile và đăng nhập Shopee được giữ nguyên."
        if opened:
            text += f"\n\n{len(opened)} trình duyệt đang mở sẽ được đóng khi app khởi động lại."
        ok, _ = ask_yes_no(self, "Cập nhật phần mềm", text + "\n\nTiếp tục?")
        return ok

    def force_quit(self) -> None:
        """Thoát không hỏi (dùng khi cập nhật xong để app mở lại)."""
        self._force_quit = True
        self.close()
        QApplication.instance().quit()

    def closeEvent(self, event) -> None:  # noqa: N802
        opened = self.browser.open_ids()
        active_jobs = self.posting.active_count()
        scheduled = self.posting.scheduled_count()
        if (opened or active_jobs or scheduled) and not self._force_quit:
            extra = f"\nCòn {active_jobs} lượt đăng sản phẩm chưa xong." if active_jobs else ""
            if scheduled:
                extra += (f"\nCòn {scheduled} lượt \"Chờ đến giờ\": các lượt này chỉ chạy khi app đang mở "
                          "(mở lại app thì app chạy tiếp, vẫn giữ nhịp).")
            head = f"Đang mở {len(opened)} trình duyệt." if opened else "Thoát app?"
            ok, _ = ask_yes_no(self, "Thoát", f"{head}{extra}\nĐóng tất cả và thoát?")
            if not ok:
                event.ignore()
                return
        self.open_timer.stop()
        self.update_timer.stop()
        self.open_queue.clear()
        self.statusBar().showMessage("Đang đóng trình duyệt...")
        self.setCursor(Qt.CursorShape.WaitCursor)
        self.posting.shutdown()
        self.notifier.shutdown()
        self.browser.shutdown()
        self.executor.shutdown(wait=False, cancel_futures=True)
        event.accept()
