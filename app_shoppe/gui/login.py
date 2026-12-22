"""Trang đăng nhập, hộp thoại Tài khoản và bộ điều khiển phiên đăng nhập."""

from __future__ import annotations

import json
import logging
import threading

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__, config, post_sync, remote_config, updater
from ..account import (
    UNLIMITED, USERNAME_KEY, Account, ApiClient, ApiError, Limits, FULL_PLANS, StoredSession, clear_session, device_id,
    load_session, parse_renew, renew_lines, save_session, short_device_id, utcnow,
)
from ..device_key import DeviceKey
from . import theme

log = logging.getLogger(__name__)
REFRESH_MS = 30 * 60 * 1000     # kiểm tra lại tài khoản mỗi 30 phút khi app đang mở
EXPIRY_WARN_DAYS = 7
RENEW_KEY = "account_renew"
SYNC_DELAY_MS = 20 * 1000       # lượt đăng xong: chờ 20 giây gom các lượt khác rồi mới gửi


class AccountController(QObject):
    """Giữ phiên đăng nhập. Gọi mạng ở luồng nền, báo kết quả về luồng giao diện."""

    changed = Signal()          # thông tin tài khoản / gói vừa đổi
    config_changed = Signal()   # người bán vừa đổi cài đặt app từ trang quản trị
    locked = Signal(str)        # mất quyền dùng (hết hạn, bị khóa, đăng nhập máy khác...)
    posts_merged = Signal()     # vừa nhận lượt đăng của máy khác cùng tài khoản
    _finished = Signal(object, object, object)

    def __init__(self, db, client: ApiClient | None = None, parent=None):
        super().__init__(parent)
        self.db = db
        self.client = client or ApiClient(config.api_url(), key=DeviceKey.load(db))
        self.device = device_id(db)
        remote_config.restore(db)
        self.account: Account | None = None
        self.remember = True
        self.verified_at = None
        self.offline = False            # đang dùng tạm khi không nối được máy chủ
        self.last_error: ApiError | None = None     # lỗi làm mất quyền dùng, để trang đăng nhập biết cần cập nhật
        self._generation = 0            # bỏ kết quả về muộn của phiên đã đăng xuất
        self._finished.connect(lambda cb, result, exc: cb(result, exc))
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        db.report_posts = True          # giữ kết quả lượt đăng để báo người bán (post_sync.py)
        self._sync_timer = QTimer(self)
        self._sync_timer.setSingleShot(True)
        self._sync_timer.setInterval(SYNC_DELAY_MS)
        self._sync_timer.timeout.connect(self.sync_posts)

    # ---------------------------------------------------------------- chung
    @property
    def logged_in(self) -> bool:
        return self.account is not None

    @property
    def limits(self) -> Limits:
        return self.account.limits if self.account else UNLIMITED

    def run(self, fn, callback) -> None:
        """Chạy fn ở luồng nền rồi gọi callback(kết quả, lỗi) ở luồng giao diện."""
        def work():
            try:
                result, error = fn(), None
            except ApiError as exc:
                result, error = None, exc
            except Exception as exc:  # noqa: BLE001
                log.exception("Lỗi khi gọi máy chủ")
                result, error = None, ApiError("UNEXPECTED", f"Lỗi không mong muốn: {exc}", temporary=True)
            try:
                self._finished.emit(callback, result, error)
            except RuntimeError:    # app đã đóng
                pass

        threading.Thread(target=work, daemon=True, name="account-api").start()

    def _accept(self, account: Account, offline: bool = False) -> None:
        post_sync.use_account(self.db, account.id or account.username)
        self.account = account
        self.last_error = None
        self.offline = offline
        new_config = False
        if not offline:
            new_config = remote_config.apply(self.db, self.client.config)
            self.db.set_setting(RENEW_KEY, json.dumps(self.client.renew, ensure_ascii=False) if self.client.renew else "")
            self.verified_at = utcnow()
            if self.remember:
                save_session(self.db, StoredSession(self.client.token, account, self.verified_at))
        self.timer.start()
        self.changed.emit()
        if new_config:
            self.config_changed.emit()
        if not offline and self.client.has_failures():
            self.run(self.client.report_failures, lambda _r, _exc: None)
        if not offline:
            self.sync_posts()

    def renew_info(self) -> dict | None:
        """Cách tự gia hạn bằng chuyển khoản, lần cuối máy chủ gửi (còn dùng được khi mất mạng)."""
        try:
            return parse_renew(json.loads(self.db.get_setting(RENEW_KEY) or "null"))
        except ValueError:
            return None

    # ---------------------------------------------------------------- lượt đăng
    def sync_posts(self) -> None:
        """Gửi kết quả lượt đăng còn giữ, đọc lượt đăng của máy khác cùng tài khoản (luồng nền)."""
        if self.account is None or self.offline:
            return
        self.run(lambda: post_sync.sync(self.client, self.db), self._synced)

    def sync_posts_soon(self) -> None:
        """Lượt vừa xong: gom các lượt xong gần nhau rồi gửi một lần."""
        self._sync_timer.start()

    def _synced(self, added, error) -> None:
        if error is not None:
            log.warning("Không đồng bộ được lượt đăng: %s", error)
        elif added:
            self.posts_merged.emit()

    def _forget(self) -> None:
        self._generation += 1
        self.timer.stop()
        self.account = None
        self.client.token = ""
        clear_session(self.db)

    # ---------------------------------------------------------------- đăng nhập
    def saved_username(self) -> str:
        return self.db.get_setting(USERNAME_KEY)

    def has_saved_session(self) -> bool:
        return load_session(self.db) is not None

    def login(self, username: str, password: str, remember: bool, callback) -> None:
        """callback(lỗi hoặc None)."""
        def done(account, error):
            if error is None:
                self.remember = remember
                self.db.set_setting(USERNAME_KEY, username if remember else "")
                if not remember:
                    clear_session(self.db)
                self._accept(account)
            callback(error)

        self.run(lambda: self.client.login(username, password, self.device), done)

    def resume(self, callback) -> None:
        """Vào lại bằng phiên đã nhớ. callback(lỗi hoặc None)."""
        stored = load_session(self.db)
        if stored is None:
            callback(ApiError("TOKEN_INVALID"))
            return
        self.client.token = stored.token
        self.verified_at = stored.verified_at

        def done(account, error):
            if error is None:
                self._accept(account)
            elif error.temporary:
                problem = stored.offline_problem()
                if problem:
                    callback(ApiError(error.code, problem if error.code == "OFFLINE" else f"{error}\n{problem}",
                                      temporary=True))
                    return
                self._accept(stored.account, offline=True)
                error = None
            elif error.blocking:
                self._forget()
            callback(error)

        self.run(self.client.me, done)

    def refresh(self, callback=None) -> None:
        """Hỏi lại máy chủ: gói, hạn dùng, còn hiệu lực không."""
        if not self.logged_in:
            return
        generation = self._generation

        def done(account, error):
            if generation != self._generation:
                return
            if error is None:
                self._accept(account)
            elif error.temporary:
                self.offline = True
                problem = StoredSession(self.client.token, self.account, self.verified_at).offline_problem()
                if problem:
                    self.lock(problem, forget=False)
                else:
                    self.changed.emit()
            elif error.blocking:
                self.lock(str(error), error=error)
            if callback:
                callback(error)

        self.run(self.client.me, done)

    def lock(self, message: str, forget: bool = True, error: ApiError | None = None) -> None:
        self.last_error = error
        if forget:
            self._forget()
        else:       # chỉ mất mạng quá lâu: giữ phiên đã nhớ để có mạng là vào lại được
            self._generation += 1
            self.timer.stop()
            self.account = None
        self.locked.emit(message)

    def logout(self) -> None:
        client = ApiClient(self.client.base_url, self.client.token, key=self.client.key)
        self._forget()

        def work():
            try:
                post_sync.send_reports(client, self.db)     # gửi nốt kết quả lượt đăng trước khi bỏ phiên
            except ApiError as exc:
                log.info("Chưa gửi được kết quả lượt đăng: %s", exc)
            client.logout()

        self.run(work, lambda _r, exc: exc and log.info("Đăng xuất trên máy chủ: %s", exc))


def _link_button(text: str, slot) -> QPushButton:
    b = QPushButton(text)
    b.setObjectName("LinkButton")
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setAutoDefault(False)
    b.clicked.connect(slot)
    return b


class LoginDialog(QDialog):
    """Trang đăng nhập: hiện trước cửa sổ chính, hoặc khi phiên đăng nhập bị mất."""

    def __init__(self, ctl: AccountController, message: str = "", parent=None, auto_resume: bool = True,
                 host=None):
        super().__init__(parent)
        self.ctl = ctl
        self.host = host                # cửa sổ chính nếu đang mở: cập nhật thì hỏi nó về lượt đăng, trình duyệt
        self._error_url = ""
        self._closed = False
        self.update_info: updater.UpdateInfo | None = None
        self.setWindowTitle(f"Đăng nhập - {APP_NAME}")
        self.setWindowIcon(theme.app_icon())
        self.setFixedSize(820, 500)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_side())
        root.addWidget(self._build_form(), 1)
        last = ctl.last_error if message else None
        self.show_error(message, last.url if last else "", last.code if last else "")
        if ctl.db.get_setting("auto_check_update") != "0":
            from .update_dialog import check_async

            QTimer.singleShot(0, lambda: check_async(self.set_update_info, lambda msg: log.info(
                "Kiểm tra bản mới ở trang đăng nhập: %s", msg)))
        if auto_resume and not message and ctl.has_saved_session():
            self._set_busy(True, "Đang kiểm tra tài khoản...")
            QTimer.singleShot(0, lambda: self.ctl.resume(self._on_resumed))
        else:
            (self.password if self.username.text() else self.username).setFocus()

    # ---------------------------------------------------------------- giao diện
    def _build_side(self) -> QWidget:
        side = QFrame()
        side.setObjectName("LoginSide")
        side.setFixedWidth(300)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(34, 40, 30, 26)
        lay.setSpacing(0)
        logo = QLabel()
        logo.setPixmap(theme.app_pixmap(64))
        name = QLabel(APP_NAME)
        name.setObjectName("LoginBrand")
        tag = QLabel("Quản lý nhiều shop Shopee và đăng sản phẩm từ kho có sẵn.")
        tag.setWordWrap(True)
        lay.addWidget(logo)
        lay.addSpacing(16)
        lay.addWidget(name)
        lay.addSpacing(6)
        lay.addWidget(tag)
        lay.addStretch(1)
        version = QLabel(f"Phiên bản {__version__}")
        lay.addWidget(version)
        return side

    def _build_form(self) -> QWidget:
        form = QFrame()
        form.setObjectName("LoginForm")
        lay = QVBoxLayout(form)
        lay.setContentsMargins(56, 44, 56, 24)
        lay.setSpacing(6)
        title = QLabel("Đăng nhập")
        title.setObjectName("LoginTitle")
        self.error = QLabel()
        self.error.setObjectName("IssueBox")
        theme.set_kind(self.error, "kind", "error")
        self.error.setWordWrap(True)
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        # Máy chủ bắt lên bản mới: cập nhật ngay tại đây, không cần đăng nhập
        self.forced = QWidget()
        forced = QHBoxLayout(self.forced)
        forced.setContentsMargins(0, 4, 0, 6)
        self.btn_update_now = QPushButton(theme.icon("update", "#FFFFFF"), " Cập nhật phần mềm")
        theme.mark_primary(self.btn_update_now)
        self.btn_update_now.setAutoDefault(False)
        self.btn_update_now.clicked.connect(self.open_update)
        self.btn_download = _link_button("Tải bằng trình duyệt", self._open_download)
        forced.addWidget(self.btn_update_now)
        forced.addWidget(self.btn_download)
        forced.addStretch(1)
        self.forced.hide()

        self.username = QLineEdit(self.ctl.saved_username())
        self.username.setMaxLength(100)
        self.username.setAccessibleName("Email hoặc tên đăng nhập")
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setMaxLength(200)
        self.password.setAccessibleName("Mật khẩu")
        self.act_show = self.password.addAction(theme.icon("eye", theme.MUTED),
                                                QLineEdit.ActionPosition.TrailingPosition)
        self.act_show.setToolTip("Hiện / ẩn mật khẩu")
        self.act_show.triggered.connect(self._toggle_password)
        labels = []
        for text, field in (("Email hoặc tên đăng nhập", self.username), ("Mật khẩu", self.password)):
            lab = QLabel(text)
            lab.setObjectName("FieldLabel")
            lab.setBuddy(field)
            labels.append(lab)
        self.remember = QCheckBox("Nhớ đăng nhập trên máy này")
        self.remember.setChecked(True)
        self.btn_login = QPushButton("Đăng nhập")
        self.btn_login.setDefault(True)
        theme.mark_primary(self.btn_login)
        self.btn_login.clicked.connect(self.submit)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.busy = QLabel(" ")
        self.busy.setObjectName("PageSubtitle")

        lay.addWidget(title)
        lay.addSpacing(10)
        lay.addWidget(self.error)
        lay.addWidget(self.forced)
        lay.addWidget(labels[0])
        lay.addWidget(self.username)
        lay.addSpacing(6)
        lay.addWidget(labels[1])
        lay.addWidget(self.password)
        lay.addSpacing(6)
        lay.addWidget(self.remember)
        lay.addSpacing(10)
        lay.addWidget(self.btn_login)
        lay.addWidget(self.bar)
        lay.addWidget(self.busy)
        lay.addStretch(1)
        support = QLabel(remote_config.support_text(self.ctl.db))
        support.setObjectName("PageSubtitle")
        support.setWordWrap(True)
        lay.addWidget(support)
        row = QHBoxLayout()
        code = QLabel(f"Mã máy: {short_device_id(self.ctl.device)}")
        code.setObjectName("PageSubtitle")
        code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(code)
        row.addWidget(_link_button("Chép", lambda: QApplication.clipboard().setText(
            short_device_id(self.ctl.device))))
        row.addStretch(1)
        self.btn_update = _link_button("Cập nhật phần mềm", self.open_update)
        self.btn_update.setIcon(theme.icon("update", theme.PRIMARY))
        self.btn_update.setToolTip("Kiểm tra và cài bản mới. Không cần đăng nhập")
        row.addWidget(self.btn_update)
        lay.addLayout(row)
        self._set_busy(False)
        return form

    def _toggle_password(self) -> None:
        hidden = self.password.echoMode() == QLineEdit.EchoMode.Password
        self.password.setEchoMode(QLineEdit.EchoMode.Normal if hidden else QLineEdit.EchoMode.Password)

    def _set_busy(self, busy: bool, text: str = " ") -> None:
        for w in (self.username, self.password, self.remember, self.btn_login):
            w.setEnabled(not busy)
        self.bar.setVisible(busy)
        self.busy.setText(text)

    def show_error(self, message: str, url: str = "", code: str = "") -> None:
        self.error.setText(message)
        self.error.setVisible(bool(message))
        self._error_url = url if config.is_safe_url(url) else ""
        outdated = code == "APP_OUTDATED"
        self.forced.setVisible(outdated or bool(self._error_url))
        self.btn_update_now.setVisible(outdated)
        self.btn_download.setVisible(bool(self._error_url))
        self.btn_login.setDefault(not outdated)
        self.btn_update_now.setDefault(outdated)

    def _open_download(self) -> None:
        QDesktopServices.openUrl(QUrl(self._error_url))

    # ---------------------------------------------------------------- cập nhật phần mềm
    # UpdateDialog gọi db, set_update_info, prepare_for_update, force_quit như với cửa sổ chính
    @property
    def db(self):
        return self.ctl.db

    def open_update(self) -> None:
        from .update_dialog import UpdateDialog

        info = self.update_info if self.update_info and self.update_info.available else None
        UpdateDialog(self, info).exec()

    def set_update_info(self, info: updater.UpdateInfo) -> None:
        if self._closed:
            return
        self.update_info = info
        if self.host is not None:
            self.host.set_update_info(info)
        self.btn_update.setText(f"Có bản mới {info.latest_label}" if info.available else "Cập nhật phần mềm")
        self.btn_update.setToolTip("Bấm để cập nhật. Không cần đăng nhập" if info.available
                                   else "Bạn đang dùng bản mới nhất")

    def prepare_for_update(self) -> bool:
        if self.host is not None:
            return self.host.prepare_for_update()
        from .dialogs import ask_yes_no

        ok, _ = ask_yes_no(self, "Cập nhật phần mềm", "App sẽ tải bản mới, cài đặt rồi tự mở lại.\n"
                                                    "Dữ liệu, profile và đăng nhập Shopee được giữ nguyên.\n\nTiếp tục?")
        return ok

    def force_quit(self) -> None:
        """Cài xong bản mới: đóng trang đăng nhập là app thoát, rồi bản mới tự mở lên."""
        self.reject()

    # ---------------------------------------------------------------- thao tác
    def submit(self) -> None:
        username, password = self.username.text().strip(), self.password.text()
        if not username or not password:
            self.show_error("Nhập email (hoặc tên đăng nhập) và mật khẩu.")
            (self.password if username else self.username).setFocus()
            return
        self.show_error("")
        self._set_busy(True, "Đang đăng nhập...")
        self.ctl.login(username, password, self.remember.isChecked(), self._on_login)

    def _on_login(self, error: ApiError | None) -> None:
        if self._closed:
            return
        self._set_busy(False)
        if error is None:
            self.accept()
            return
        self.show_error(str(error), error.url)
        self.password.setFocus()
        self.password.selectAll()

    def _on_resumed(self, error: ApiError | None) -> None:
        if self._closed:
            return
        self._set_busy(False)
        if error is None:
            self.accept()
            return
        self.show_error(str(error), error.url)
        (self.password if self.username.text() else self.username).setFocus()

    def done(self, result: int) -> None:
        self._closed = True
        self.password.clear()
        super().done(result)


class AccountDialog(QDialog):
    """Thông tin tài khoản đang dùng: gói, hạn, số shop, kiểm tra lại, đăng xuất."""

    logout_requested = Signal()

    def __init__(self, parent, ctl: AccountController, shops_used: int):
        super().__init__(parent)
        self.ctl = ctl
        self.shops_used = shops_used
        self.setWindowTitle("Tài khoản")
        self.setMinimumWidth(440)
        self.title = QLabel()
        self.title.setObjectName("PageTitle")
        self.badge = QLabel()
        self.badge.setObjectName("PlanBadge")
        head = QHBoxLayout()
        head.addWidget(self.title)
        head.addWidget(self.badge)
        head.addStretch(1)
        card = QFrame()
        card.setObjectName("Card")
        self.grid = QGridLayout(card)
        self.grid.setContentsMargins(16, 12, 16, 12)
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        self.values: dict[str, QLabel] = {}
        for row, key in enumerate(("Tên đăng nhập", "Hạn dùng", "Số shop", "Kho ảnh, video", "Nhiều tên, mô tả",
                                   "Mã máy")):
            lab = QLabel(key)
            lab.setObjectName("Muted")
            val = QLabel()
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.values[key] = val
            self.grid.addWidget(lab, row, 0)
            self.grid.addWidget(val, row, 1)
        self.status = QLabel(remote_config.renew_text(ctl.db))
        self.status.setObjectName("PageSubtitle")
        self.status.setWordWrap(True)
        # Người bán bật tự gia hạn: chuyển đúng số tiền, đúng nội dung là được cộng tháng, không phải chờ
        self.pay = QLabel()
        self.pay.setObjectName("Card")
        self.pay.setWordWrap(True)
        self.pay.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.pay.setContentsMargins(16, 12, 16, 12)
        self.btn_refresh = QPushButton(theme.icon("refresh"), " Kiểm tra lại")
        self.btn_refresh.clicked.connect(self._refresh)
        btn_logout = QPushButton("Đăng xuất")
        btn_logout.clicked.connect(self._logout)
        btn_close = QPushButton("Đóng")
        btn_close.setDefault(True)
        theme.mark_primary(btn_close)
        btn_close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addWidget(self.btn_refresh)
        row.addWidget(btn_logout)
        row.addStretch(1)
        row.addWidget(btn_close)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addLayout(head)
        lay.addWidget(card)
        lay.addWidget(self.pay)
        lay.addWidget(self.status)
        lay.addLayout(row)
        self._fill()
        ctl.locked.connect(self.reject)

    def _fill(self) -> None:
        a = self.ctl.account
        if a is None:
            return
        lim = a.limits
        self.title.setText(a.display_name)
        self.badge.setText(a.plan_name)
        theme.set_kind(self.badge, "kind", "vip" if a.plan in FULL_PLANS else "normal")
        images = "không giới hạn" if lim.max_images is None else f"{lim.max_images} ảnh"
        videos = "không giới hạn" if lim.max_videos is None else f"{lim.max_videos} video"
        media = "Không giới hạn" if lim.max_images is None and lim.max_videos is None else \
            f"{images}, {videos} mỗi sản phẩm"
        for key, text in (("Tên đăng nhập", a.username), ("Hạn dùng", a.expiry_text()),
                          ("Số shop", f"{self.shops_used} / " + ("không giới hạn" if lim.max_shops is None
                                                                 else str(lim.max_shops))),
                          ("Kho ảnh, video", media), ("Nhiều tên, mô tả", "Có" if lim.multi_content else "Cần gói VIP"),
                          ("Mã máy", short_device_id(self.ctl.device))):
            self.values[key].setText(text)
        lines = renew_lines(self.ctl.renew_info())
        self.pay.setVisible(bool(lines) and a.plan not in ("admin",))
        if lines:
            self.pay.setText("Tự gia hạn bằng chuyển khoản\n" + "\n".join(lines)
                             + "\nChuyển đúng số tiền và ghi đúng nội dung thì tài khoản được cộng tháng ngay, "
                               "bấm Kiểm tra lại để thấy hạn mới.")

    def _refresh(self) -> None:
        self.btn_refresh.setEnabled(False)
        self.status.setText("Đang kiểm tra...")

        def done(error):
            self.btn_refresh.setEnabled(True)
            self.status.setText(str(error) if error else "Đã cập nhật thông tin tài khoản.")
            self._fill()

        self.ctl.refresh(done)

    def _logout(self) -> None:
        self.accept()
        self.logout_requested.emit()


def account_summary(ctl: AccountController) -> tuple[str, bool]:
    """(dòng hạn dùng ở thanh bên, có cần tô cảnh báo không)."""
    a = ctl.account
    if a is None:
        return "Chưa đăng nhập", True
    if ctl.offline:
        return "Đang dùng tạm khi mất mạng", True
    days = a.days_left()
    if days is None:
        return "Không có hạn", False
    return (f"Còn {days} ngày" if days else "Hết hạn hôm nay"), days <= EXPIRY_WARN_DAYS
