"""Hộp thoại thêm/sửa profile và cài đặt."""

from __future__ import annotations

import html
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, QTime, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from .. import notify
from ..browser import CHANNEL_LABELS
from ..db import DEFAULT_START_URL, Database, Profile
from ..proxy import ProxyCheckResult, ProxyFormatError, check_proxy, parse_proxy
from . import theme
from .widgets import lock_managed, managed_note

PROXY_HINT = "1.2.3.4:8080:user:pass  hoặc  http://user:pass@1.2.3.4:8080  hoặc  socks5://1.2.3.4:1080"


class _CheckSignals(QObject):
    done = Signal(object)


class ProfileDialog(QDialog):
    """Thêm mới (profile=None) hoặc sửa một profile."""

    def __init__(self, parent, db: Database, profile: Profile | None = None,
                 all_profiles: list[Profile] | None = None):
        super().__init__(parent)
        self.db = db
        self.original = profile
        self.all_profiles = all_profiles or []
        self.result_profile: Profile | None = None
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._signals = _CheckSignals()
        self._signals.done.connect(self._on_check_done)

        self.setWindowTitle("Sửa profile" if profile else "Thêm profile")
        self.setMinimumWidth(620)

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Ví dụ: Shop Mỹ phẩm 01")

        self.group_combo = QComboBox()
        self.group_combo.setEditable(True)
        self.group_combo.addItems([""] + db.groups())

        self.staff_combo = QComboBox()
        self.staff_combo.setEditable(True)
        self.staff_combo.addItems([""] + db.staff_names())

        self.proxy_edit = QLineEdit()
        self.proxy_edit.setPlaceholderText(PROXY_HINT)
        self.check_btn = QPushButton("Kiểm tra")
        self.check_btn.clicked.connect(self._check)
        proxy_row = QHBoxLayout()
        proxy_row.addWidget(self.proxy_edit, 1)
        proxy_row.addWidget(self.check_btn)
        self.check_label = QLabel("")
        self.check_label.setWordWrap(True)

        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(DEFAULT_START_URL)

        self.note_edit = QPlainTextEdit()
        self.note_edit.setFixedHeight(70)

        from .image_widgets import FrameField

        self.frame_field = FrameField(profile.frame_path if profile else "")

        form = QFormLayout()
        form.addRow("Tên shop *", self.name_edit)
        form.addRow("Nhóm", self.group_combo)
        form.addRow("Nhân viên", self.staff_combo)
        form.addRow("Proxy", proxy_row)
        form.addRow("", self.check_label)
        form.addRow("Trang mở đầu", self.url_edit)
        form.addRow("Khung ảnh sản phẩm", self.frame_field)
        form.addRow("Ghi chú", self.note_edit)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Lưu")
        theme.mark_primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        if profile:
            self.name_edit.setText(profile.name)
            self.group_combo.setCurrentText(profile.group_name)
            self.staff_combo.setCurrentText(profile.staff)
            self.proxy_edit.setText(profile.proxy.to_text() if profile.proxy else "")
            self.url_edit.setText(profile.start_url)
            self.note_edit.setPlainText(profile.note)
            if profile.proxy_error:
                self.check_label.setText(f"⚠ {profile.proxy_error} - hãy nhập lại proxy.")
        else:
            self.url_edit.setText(DEFAULT_START_URL)

    def done(self, result: int) -> None:  # noqa: D401 - đóng hộp thoại
        self._executor.shutdown(wait=False, cancel_futures=True)
        super().done(result)

    # -------------------------------------------------------------- kiểm tra
    def _check(self) -> None:
        try:
            proxy = parse_proxy(self.proxy_edit.text())
        except ProxyFormatError as exc:
            self.check_label.setText(f"❌ {exc}")
            return
        if proxy is None:
            self.check_label.setText("Chưa nhập proxy.")
            return
        self.check_btn.setEnabled(False)
        self.check_label.setText("Đang kiểm tra...")
        future = self._executor.submit(check_proxy, proxy)
        future.add_done_callback(lambda f: self._signals.done.emit(
            f.result() if not f.cancelled() and f.exception() is None
            else ProxyCheckResult(False, error=str(f.exception() or "Đã hủy"))
        ))

    def _on_check_done(self, result: ProxyCheckResult) -> None:
        self.check_btn.setEnabled(True)
        if result.ok:
            country = f" ({result.country})" if result.country else ""
            self.check_label.setText(f"✅ Proxy hoạt động - IP {result.ip}{country}, {result.latency_ms} ms")
        else:
            self.check_label.setText(f"❌ {result.error}")

    # -------------------------------------------------------------- lưu
    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            QMessageBox.warning(self, "Thiếu thông tin", "Hãy nhập tên shop.")
            return
        try:
            proxy = parse_proxy(self.proxy_edit.text())
        except ProxyFormatError as exc:
            QMessageBox.warning(self, "Proxy không hợp lệ", str(exc))
            return
        if proxy and proxy.browser_problem():
            QMessageBox.warning(self, "Proxy không dùng được", proxy.browser_problem())
            return

        own_id = self.original.id if self.original else None
        if proxy:
            same = [
                p.name for p in self.all_profiles
                if p.id != own_id and p.proxy
                and p.proxy.host.lower() == proxy.host.lower()
                and p.proxy.port == proxy.port and p.proxy.username == proxy.username
            ]
            if same:
                answer = QMessageBox.question(
                    self, "Proxy bị trùng",
                    "Proxy này đang được dùng cho: " + ", ".join(same[:5])
                    + ("..." if len(same) > 5 else "")
                    + "\n\nNhiều tài khoản dùng chung một proxy sẽ có cùng IP. Vẫn lưu?",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
        else:
            answer = QMessageBox.question(
                self, "Chưa có proxy",
                "Profile này chưa có proxy nên sẽ dùng IP thật của máy. Vẫn lưu?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        base = self.original or Profile()
        base.name = name
        base.group_name = self.group_combo.currentText().strip()
        base.staff = self.staff_combo.currentText().strip()
        base.proxy = proxy
        base.start_url = self.url_edit.text().strip()
        base.note = self.note_edit.toPlainText().strip()
        frame_errors = self.frame_field.errors()
        if frame_errors:
            QMessageBox.warning(self, "Khung ảnh không dùng được", "\n".join(frame_errors))
            return
        try:
            base.frame_path = self.frame_field.value_to_store()
        except OSError as exc:
            QMessageBox.warning(self, "Khung ảnh", f"Không chép được file khung: {exc}")
            return
        self.result_profile = base
        self.accept()


class SettingsDialog(QDialog):
    def __init__(self, parent, db: Database):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Cài đặt")
        self.setMinimumWidth(420)

        self.channel_combo = QComboBox()
        for key, label in CHANNEL_LABELS.items():
            self.channel_combo.addItem(label, key)
        idx = self.channel_combo.findData(db.get_setting("browser_channel"))
        self.channel_combo.setCurrentIndex(max(0, idx))

        self.delay_spin = QSpinBox()
        self.delay_spin.setRange(0, 120)
        self.delay_spin.setSuffix(" giây")
        self.delay_spin.setValue(db.get_int_setting("open_delay_sec"))

        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(1, 32)
        self.workers_spin.setValue(db.get_int_setting("check_workers", 1))

        self.check_before_open = QCheckBox("Kiểm tra proxy trước khi mở (proxy chết thì không mở)")
        self.check_before_open.setChecked(db.get_setting("check_before_open") == "1")

        form = QFormLayout()
        form.addRow("Trình duyệt", self.channel_combo)
        form.addRow("Giãn cách khi mở nhiều", self.delay_spin)
        form.addRow("Số proxy kiểm tra cùng lúc", self.workers_spin)
        form.addRow("", self.check_before_open)

        note = QLabel(
            "Nếu không tìm thấy trình duyệt đã chọn, app sẽ thử lần lượt Chrome → Edge → Chromium."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: gray")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Lưu")
        theme.mark_primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        general = QWidget()
        g = QVBoxLayout(general)
        g.addLayout(form)
        g.addWidget(note)
        g.addStretch(1)
        self.tabs = QTabWidget()
        self.tabs.addTab(general, "Chung")
        self.tabs.addTab(self._build_telegram(), "Telegram")
        self.tabs.addTab(self._tg_events_page, "Loại tin báo")

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        managed = (("browser_channel", self.channel_combo), ("open_delay_sec", self.delay_spin),
                   ("check_workers", self.workers_spin), ("check_before_open", self.check_before_open),
                   ("tg_on_batch", self.tg_on_batch), ("tg_on_problem", self.tg_on_problem),
                   ("tg_on_health", self.tg_on_health), ("tg_daily", self.tg_daily),
                   ("tg_daily_time", self.tg_daily_time))
        lock_managed(db, *managed)
        layout.addWidget(managed_note(db, *(m[0] for m in managed)))
        layout.addWidget(buttons)

    # -------------------------------------------------------------- Telegram
    def _build_telegram(self) -> QWidget:
        tg = notify.TelegramSettings.load(self.db)
        page = QWidget()
        guide = QLabel(
            "<b>Cách cài:</b><br>"
            "1. Trên Telegram, nhắn cho <b>@BotFather</b>, gõ <code>/newbot</code>, đặt tên cho bot. BotFather gửi lại "
            "một dãy <b>token</b> (dạng <code>123456789:AAH...</code>): chép vào ô Bot token.<br>"
            "2. Mở bot vừa tạo, bấm <b>Start</b> (muốn báo vào nhóm: thêm bot vào nhóm rồi nhắn 1 tin trong nhóm).<br>"
            "3. Bấm <b>Lấy Chat ID</b>, rồi <b>Gửi thử</b>. Thấy tin trên Telegram là xong, bấm Lưu.")
        guide.setObjectName("InfoBox")
        guide.setWordWrap(True)
        guide.setTextFormat(Qt.TextFormat.RichText)
        guide.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.tg_enabled = QCheckBox("Bật báo qua Telegram")
        self.tg_enabled.setChecked(tg.enabled)
        self.tg_token = QLineEdit(tg.token)
        self.tg_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_token.setPlaceholderText("dán token từ @BotFather, vd 123456789:AAH...")
        show = QPushButton("Hiện")
        show.setCheckable(True)
        show.toggled.connect(lambda on: (self.tg_token.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password), show.setText("Ẩn" if on else "Hiện")))
        token_row = QHBoxLayout()
        token_row.addWidget(self.tg_token, 1)
        token_row.addWidget(show)
        self.tg_chat = QLineEdit(tg.chat_id)
        self.tg_chat.setPlaceholderText("bấm Lấy Chat ID (vd 123456789, nhóm thì có dấu - ở đầu)")
        get_chat = QPushButton("Lấy Chat ID")
        get_chat.clicked.connect(self._tg_find_chat)
        chat_row = QHBoxLayout()
        chat_row.addWidget(self.tg_chat, 1)
        chat_row.addWidget(get_chat)
        self.tg_proxy = QLineEdit(tg.proxy)
        self.tg_proxy.setPlaceholderText("không bắt buộc; vd http://user:pass@1.2.3.4:8000 hoặc socks5://1.2.3.4:1080")
        self.tg_proxy.setToolTip("Dùng khi mạng chặn Telegram. Cách viết giống proxy của shop.")

        self.tg_on_batch = QCheckBox("Đợt đăng xong (tóm tắt: đã lưu, có sẵn, lỗi)")
        self.tg_on_batch.setChecked(tg.on_batch)
        self.tg_on_problem = QCheckBox("Lượt đăng lỗi / chờ chọn ngành hàng / cần kiểm tra (gộp, mỗi phút tối đa 1 tin)")
        self.tg_on_problem.setChecked(tg.on_problem)
        self.tg_on_health = QCheckBox("Kiểm tra sức khỏe shop thấy shop có vấn đề / cần xem")
        self.tg_on_health.setChecked(tg.on_health)
        self.tg_daily = QCheckBox("Tóm tắt mỗi ngày lúc")
        self.tg_daily.setChecked(tg.daily)
        self.tg_daily_time = QTimeEdit()
        self.tg_daily_time.setDisplayFormat("HH:mm")
        h, m = (tg.daily_time.split(":") + ["0"])[:2]
        self.tg_daily_time.setTime(QTime(int(h or 21), int(m or 0)))
        daily_row = QHBoxLayout()
        daily_row.addWidget(self.tg_daily)
        daily_row.addWidget(self.tg_daily_time)
        daily_row.addStretch(1)

        test = QPushButton("Gửi thử")
        test.clicked.connect(self._tg_test)
        self.tg_status = QLabel()
        self.tg_status.setWordWrap(True)
        self.tg_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        last_ok, last_err = self.db.get_setting("tg_last_ok"), self.db.get_setting("tg_last_error")
        if last_err and last_err[:19] > last_ok:
            self.tg_status.setText(f"<span style='color:#c62828'>Lần gửi lỗi gần nhất: {html.escape(last_err)}</span>")
        elif last_ok:
            self.tg_status.setText(f"<span style='color:#2e7d32'>Gửi thành công lần cuối lúc {last_ok}</span>")
        test_row = QHBoxLayout()
        test_row.addWidget(test)
        test_row.addWidget(self.tg_status, 1)

        form = QFormLayout()
        form.addRow("", self.tg_enabled)
        form.addRow("Bot token", token_row)
        form.addRow("Chat ID", chat_row)
        form.addRow("Proxy gửi tin", self.tg_proxy)
        self._tg_events_page = QWidget()
        events = QVBoxLayout(self._tg_events_page)
        events.setSpacing(12)
        events.addWidget(QLabel("App gửi tin vào Telegram khi:"))
        for w in (self.tg_on_batch, self.tg_on_problem, self.tg_on_health):
            events.addWidget(w)
        events.addLayout(daily_row)
        events.addStretch(1)
        lay = QVBoxLayout(page)
        lay.addWidget(guide)
        lay.addLayout(form)
        lay.addLayout(test_row)
        lay.addStretch(1)
        self.setMinimumWidth(640)
        return page

    def _tg_settings(self) -> notify.TelegramSettings:
        return notify.TelegramSettings(
            enabled=self.tg_enabled.isChecked(), token=self.tg_token.text().strip(),
            chat_id=self.tg_chat.text().strip(), proxy=self.tg_proxy.text().strip(),
            on_batch=self.tg_on_batch.isChecked(), on_problem=self.tg_on_problem.isChecked(),
            on_health=self.tg_on_health.isChecked(), daily=self.tg_daily.isChecked(),
            daily_time=self.tg_daily_time.time().toString("HH:mm"))

    def _busy(self, fn):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return fn()
        finally:
            QApplication.restoreOverrideCursor()

    def _tg_find_chat(self) -> None:
        st = self._tg_settings()
        try:
            name = self._busy(lambda: notify.bot_name(st.token, st.proxy))
            chats = self._busy(lambda: notify.find_chats(st.token, st.proxy))
        except notify.TelegramError as exc:
            QMessageBox.warning(self, "Lấy Chat ID", str(exc))
            return
        if not chats:
            QMessageBox.information(
                self, "Lấy Chat ID",
                f"Bot {name} chưa nhận tin nhắn nào.\n\nMở {name} trên Telegram, bấm Start (hoặc nhắn 1 tin bất kỳ), "
                "rồi bấm Lấy Chat ID lần nữa.")
            return
        if len(chats) == 1:
            cid, label = chats[0]
        else:
            labels = [f"{label}  [{cid}]" for cid, label in chats]
            choice, ok = QInputDialog.getItem(self, "Chọn nơi nhận tin", f"Bot {name} nhận tin từ:", labels, 0, False)
            if not ok:
                return
            cid, label = chats[labels.index(choice)]
        self.tg_chat.setText(cid)
        self.tg_status.setText(f"Đã lấy Chat ID của {html.escape(label)}. Bấm Gửi thử để kiểm tra.")

    def _tg_test(self) -> None:
        st = self._tg_settings()
        try:
            self._busy(lambda: notify.send(st, notify.test_message()))
        except notify.TelegramError as exc:
            self.tg_status.setText(f"<span style='color:#c62828'>✖ {html.escape(str(exc))}</span>")
            return
        self.tg_status.setText("<span style='color:#2e7d32'>✔ Đã gửi. Kiểm tra tin nhắn trên Telegram.</span>")

    def _save(self) -> None:
        tg = self._tg_settings()
        if tg.enabled and not (tg.token and tg.chat_id):
            self.tabs.setCurrentIndex(1)
            QMessageBox.warning(self, "Telegram", "Bật báo qua Telegram cần có Bot token và Chat ID.")
            return
        if tg.proxy:
            try:
                parse_proxy(tg.proxy)
            except ProxyFormatError as exc:
                self.tabs.setCurrentIndex(1)
                QMessageBox.warning(self, "Telegram", f"Proxy gửi tin viết sai: {exc}")
                return
        tg.save(self.db)
        self.db.set_setting("browser_channel", self.channel_combo.currentData())
        self.db.set_setting("open_delay_sec", str(self.delay_spin.value()))
        self.db.set_setting("check_workers", str(self.workers_spin.value()))
        self.db.set_setting("check_before_open", "1" if self.check_before_open.isChecked() else "0")
        self.accept()


def ask_yes_no(parent, title: str, text: str, checkbox_text: str | None = None) -> tuple[bool, bool]:
    """Hỏi Có/Không, có thể kèm ô tích. Trả về (đồng ý, đã tích)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Question)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.button(QMessageBox.StandardButton.Yes).setText("Có")
    box.button(QMessageBox.StandardButton.No).setText("Không")
    box.setDefaultButton(QMessageBox.StandardButton.No)
    cb = None
    if checkbox_text:
        cb = QCheckBox(checkbox_text)
        box.setCheckBox(cb)
    ok = box.exec() == QMessageBox.StandardButton.Yes
    return ok, bool(cb and cb.isChecked())

