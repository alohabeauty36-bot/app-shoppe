"""Hộp thoại thêm/sửa profile và cài đặt."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..browser import CHANNEL_LABELS
from ..db import DEFAULT_START_URL, Database, Profile
from ..proxy import ProxyCheckResult, ProxyFormatError, check_proxy, parse_proxy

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
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _save(self) -> None:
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

