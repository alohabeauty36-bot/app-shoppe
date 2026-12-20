"""Hộp thoại Cập nhật phần mềm, Giới thiệu và thông báo sau khi cập nhật."""

from __future__ import annotations

import html
import logging
import threading
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from .. import APP_NAME, __version__, config, paths, updater
from . import theme
from .widgets import lock_managed

log = logging.getLogger(__name__)


def _fmt_date(iso: str) -> str:
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
        return dt.strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return iso


def _changes_html(lines: list[str], note: str = "") -> str:
    items = "".join(f"<li style='margin-bottom:3px'>{html.escape(x)}</li>" for x in lines if x)
    out = f"<ul style='margin-left:-18px'>{items}</ul>" if items else ""
    if note:
        out += f"<p style='color:{theme.MUTED}'>{html.escape(note)}</p>"
    return out or f"<p style='color:{theme.MUTED}'>Không có ghi chú thay đổi.</p>"


class _Signals(QObject):
    checked = Signal(object)
    check_failed = Signal(str)
    progress = Signal(str, int, int)
    installed = Signal(object)
    install_failed = Signal(str)


def check_async(on_done, on_error) -> None:
    """Kiểm tra bản mới ở luồng nền, gọi lại trên luồng giao diện."""
    sig = _Signals()
    sig.checked.connect(on_done)
    sig.check_failed.connect(on_error)

    def run():
        try:
            sig.checked.emit(updater.check_for_update())
        except updater.UpdateError as exc:
            sig.check_failed.emit(str(exc))
        except Exception as exc:  # noqa: BLE001
            log.exception("Kiểm tra cập nhật lỗi")
            sig.check_failed.emit(f"Lỗi không mong muốn: {exc}")

    threading.Thread(target=run, daemon=True, name="update-check").start()


class UpdateDialog(QDialog):
    STAGES = {
        "download": "Đang tải bản mới...",
        "extract": "Đang giải nén...",
        "install": "Đang cài đặt...",
        "ready": "Đã cài xong. Đang khởi động lại...",
    }

    def __init__(self, main, info: updater.UpdateInfo | None = None):
        super().__init__(main)
        self.main = main
        self.info: updater.UpdateInfo | None = None
        self._busy = False
        self._cancel = False
        self.sig = _Signals()
        self.sig.checked.connect(self._on_checked)
        self.sig.check_failed.connect(self._on_check_failed)
        self.sig.progress.connect(self._on_progress)
        self.sig.installed.connect(self._on_installed)
        self.sig.install_failed.connect(self._on_install_failed)

        self.setWindowTitle("Cập nhật phần mềm")
        self.setMinimumWidth(540)

        # ---- đầu hộp thoại
        logo = QLabel()
        logo.setPixmap(theme.app_pixmap(52))
        title = QLabel("Cập nhật phần mềm")
        title.setObjectName("PageTitle")
        self.status = QLabel()
        self.status.setObjectName("PageSubtitle")
        self.status.setWordWrap(True)
        head_text = QVBoxLayout()
        head_text.setSpacing(2)
        head_text.addWidget(title)
        head_text.addWidget(self.status)
        head = QHBoxLayout()
        head.setSpacing(14)
        head.addWidget(logo, 0, Qt.AlignmentFlag.AlignTop)
        head.addLayout(head_text, 1)

        # ---- thẻ thông tin
        card = QFrame()
        card.setObjectName("Card")
        grid = QGridLayout(card)
        grid.setContentsMargins(16, 12, 16, 12)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(6)
        self.cur_label = QLabel()
        self.new_label = QLabel("—")
        self.date_label = QLabel("—")
        for row, (name, widget) in enumerate((("Bản đang dùng", self.cur_label),
                                               ("Bản mới nhất", self.new_label),
                                               ("Ngày phát hành", self.date_label))):
            lab = QLabel(name)
            lab.setObjectName("Muted")
            grid.addWidget(lab, row, 0)
            grid.addWidget(widget, row, 1)
        grid.setColumnStretch(1, 1)

        changes_title = QLabel("Có gì mới")
        changes_title.setStyleSheet("font-weight: 600")
        self.changes = QTextBrowser()
        self.changes.setOpenExternalLinks(True)
        self.changes.setMinimumHeight(150)

        self.stage = QLabel()
        self.stage.setObjectName("Muted")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.stage.hide()
        self.bar.hide()

        self.auto_check = QCheckBox("Tự kiểm tra bản mới mỗi khi mở app")
        self.auto_check.setChecked(main.db.get_setting("auto_check_update") != "0")
        self.auto_check.toggled.connect(
            lambda on: main.db.set_setting("auto_check_update", "1" if on else "0"))
        lock_managed(main.db, ("auto_check_update", self.auto_check))

        self.btn_check = QPushButton(theme.icon("refresh"), " Kiểm tra lại")
        self.btn_check.clicked.connect(self.start_check)
        self.btn_close = QPushButton("Đóng")
        self.btn_close.clicked.connect(self._close_or_cancel)
        self.btn_update = QPushButton(theme.icon("update", "#FFFFFF"), " Cập nhật ngay")
        theme.mark_primary(self.btn_update)
        self.btn_update.clicked.connect(self.start_install)
        self.btn_update.setEnabled(False)
        for b in (self.btn_check, self.btn_close, self.btn_update):
            b.setAutoDefault(False)
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_check)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_close)
        buttons.addWidget(self.btn_update)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(10)
        lay.addLayout(head)
        lay.addSpacing(4)
        lay.addWidget(card)
        lay.addWidget(changes_title)
        lay.addWidget(self.changes, 1)
        lay.addWidget(self.stage)
        lay.addWidget(self.bar)
        lay.addWidget(self.auto_check)
        lay.addLayout(buttons)

        cur = (updater.known_commits() or [""])[0]
        self.cur_label.setText(f"<b>{__version__}</b>" + (f" &nbsp;<span style='color:{theme.MUTED}'>"
                                                          f"({cur[:7]})</span>" if cur else ""))
        if info is not None:
            self._on_checked(info)
        else:
            self.start_check()

    # ---------------------------------------------------------------- kiểm tra
    def start_check(self) -> None:
        if self._busy:
            return
        self.status.setText("Đang kiểm tra bản mới...")
        self.btn_check.setEnabled(False)
        self.btn_update.setEnabled(False)
        self.changes.setHtml(f"<p style='color:{theme.MUTED}'>Đang kiểm tra...</p>")

        def run():
            try:
                self.sig.checked.emit(updater.check_for_update())
            except updater.UpdateError as exc:
                self.sig.check_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("Kiểm tra cập nhật lỗi")
                self.sig.check_failed.emit(f"Lỗi không mong muốn: {exc}")

        threading.Thread(target=run, daemon=True, name="update-check").start()

    def _on_checked(self, info: updater.UpdateInfo) -> None:
        self.info = info
        self.btn_check.setEnabled(True)
        self.main.set_update_info(info)
        cur = info.current_commit
        self.cur_label.setText(f"<b>{info.current_version}</b>" + (
            f" &nbsp;<span style='color:{theme.MUTED}'>({cur[:7]})</span>" if cur else ""))
        self.new_label.setText(f"<b>{html.escape(info.latest_version)}</b>" + (
            f" &nbsp;<span style='color:{theme.MUTED}'>({info.latest_ref[:7]})</span>"
            if info.mode == "source" else ""))
        self.date_label.setText(_fmt_date(info.latest_date) or "—")
        if info.available:
            self.status.setText("Đã có bản mới. Bấm Cập nhật ngay: app tự tải, cài và mở lại "
                                "(dữ liệu, profile, đăng nhập Shopee được giữ nguyên).")
            self.btn_update.setText(" Cập nhật ngay")
            self.btn_update.setEnabled(True)
            self.btn_update.setDefault(True)
            self.changes.setHtml(_changes_html(info.changes, info.note))
        else:
            self.status.setText("Bạn đang dùng bản mới nhất.")
            self.changes.setHtml(f"<p style='color:{theme.PILLS['success'][0]}'>✔ Không có thay đổi nào mới.</p>")
            # Bản mã nguồn: vẫn cho cài lại (sửa file hỏng / lỡ xóa).
            self.btn_update.setText(" Cài lại bản mới nhất")
            self.btn_update.setEnabled(info.mode == "source" and not info.older)

    def _on_check_failed(self, message: str) -> None:
        self.btn_check.setEnabled(True)
        self.status.setText("Không kiểm tra được bản mới.")
        self.changes.setHtml(f"<p style='color:{theme.PILLS['danger'][0]}'>{html.escape(message)}</p>"
                             + ("" if config.is_commercial() else
                                f"<p><a href='{updater.REPO_URL}'>Mở trang GitHub của app</a></p>"))

    # ---------------------------------------------------------------- cài
    def start_install(self) -> None:
        if self.info is None or self._busy:
            return
        if not self.main.prepare_for_update():
            return
        self._busy = True
        self._cancel = False
        self.btn_update.setEnabled(False)
        self.btn_check.setEnabled(False)
        self.btn_close.setText("Hủy")
        self.auto_check.setEnabled(False)
        self.stage.show()
        self.bar.show()
        self.bar.setRange(0, 0)
        info = self.info

        def run():
            try:
                restart = updater.install_update(
                    info, progress=lambda st, d, t: self.sig.progress.emit(st, d, t),
                    cancelled=lambda: self._cancel)
                self.sig.installed.emit(restart)
            except updater.UpdateError as exc:
                self.sig.install_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("Cập nhật lỗi")
                self.sig.install_failed.emit(f"Lỗi không mong muốn: {exc}")

        threading.Thread(target=run, daemon=True, name="update-install").start()

    def _on_progress(self, stage: str, done: int, total: int) -> None:
        text = self.STAGES.get(stage, stage)
        if stage == "download":
            if total:
                self.bar.setRange(0, 1000)
                self.bar.setValue(int(done * 1000 / total))
                text += f"  {done / 1e6:.1f} / {total / 1e6:.1f} MB"
            else:
                self.bar.setRange(0, 0)
                if done:
                    text += f"  {done / 1e6:.1f} MB"
        else:
            self.bar.setRange(0, 0)
            if stage != "download":
                self.btn_close.setEnabled(False)  # đã bắt đầu chép file: không hủy giữa chừng
        if stage == "ready":
            self.bar.setRange(0, 1)
            self.bar.setValue(1)
        self.stage.setText(text)

    def _on_installed(self, restart) -> None:
        self._on_progress("ready", 1, 1)
        self.status.setText("Cập nhật thành công. App sẽ tự mở lại sau vài giây.")

        def go():
            try:
                restart()
            except Exception as exc:  # noqa: BLE001
                log.exception("Không tự khởi động lại được")
                QMessageBox.information(self, "Đã cập nhật",
                                        f"Đã cài bản mới nhưng không tự mở lại được:\n{exc}\n\n"
                                        "Hãy đóng app rồi mở lại.")
                self._busy = False
                self.btn_close.setEnabled(True)
                self.btn_close.setText("Đóng")
                return
            self._busy = False
            self.accept()
            self.main.force_quit()

        QTimer.singleShot(700, go)

    def _on_install_failed(self, message: str) -> None:
        self._busy = False
        self.stage.hide()
        self.bar.hide()
        self.btn_close.setText("Đóng")
        self.btn_close.setEnabled(True)
        self.btn_check.setEnabled(True)
        self.auto_check.setEnabled(True)
        self.btn_update.setEnabled(self.info is not None)
        self.status.setText("Cập nhật chưa thành công.")
        if message != "Đã hủy cập nhật.":
            QMessageBox.warning(self, "Cập nhật chưa thành công", message)

    def _close_or_cancel(self) -> None:
        if self._busy:
            self._cancel = True
            self.stage.setText("Đang hủy...")
        else:
            self.accept()

    def reject(self) -> None:  # Esc / nút X
        if self._busy:
            self._cancel = True
            return
        super().reject()


class AboutDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle(f"Giới thiệu {APP_NAME}")
        self.setMinimumWidth(460)

        logo = QLabel()
        logo.setPixmap(theme.app_pixmap(76))
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        name = QLabel(APP_NAME)
        name.setObjectName("PageTitle")
        name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        commit = updater.current_commit()
        ver = QLabel(f"Phiên bản {__version__}" + (f" ({commit[:7]})" if commit else "")
                     + ("  ·  bản .exe" if updater.install_mode() == "frozen" else ""))
        ver.setObjectName("Muted")
        ver.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc = QLabel("Quản lý hàng chục tài khoản Shopee: mỗi shop một Chrome profile và proxy riêng, "
                      "đăng sản phẩm tự động từ file Excel.")
        desc.setWordWrap(True)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("Card")
        g = QGridLayout(card)
        g.setContentsMargins(14, 10, 14, 10)
        rows = [("Thư mục app", str(paths.app_dir())), ("Dữ liệu", str(paths.data_dir()))]
        if not config.is_commercial():
            rows.append(("Mã nguồn", f"<a href='{updater.REPO_URL}'>{updater.REPO}</a>"))
        for row, (k, v) in enumerate(rows):
            lab = QLabel(k)
            lab.setObjectName("Muted")
            val = QLabel(v)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
            val.setOpenExternalLinks(True)
            val.setWordWrap(True)
            g.addWidget(lab, row, 0, Qt.AlignmentFlag.AlignTop)
            g.addWidget(val, row, 1)
        g.setColumnStretch(1, 1)

        btn_shortcut = QPushButton(theme.icon("link"), " Tạo lối tắt ngoài Desktop")
        btn_shortcut.clicked.connect(self.make_shortcut)
        btn_data = QPushButton(theme.icon("folder"), " Mở thư mục dữ liệu")
        btn_data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir()))))
        btn_close = QPushButton("Đóng")
        btn_close.clicked.connect(self.accept)
        theme.mark_primary(btn_close)
        row = QHBoxLayout()
        row.addWidget(btn_shortcut)
        row.addWidget(btn_data)
        row.addStretch(1)
        row.addWidget(btn_close)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 24, 18)
        lay.setSpacing(8)
        lay.addWidget(logo)
        lay.addWidget(name)
        lay.addWidget(ver)
        lay.addSpacing(4)
        lay.addWidget(desc)
        lay.addSpacing(6)
        lay.addWidget(card)
        lay.addSpacing(6)
        lay.addLayout(row)

    def make_shortcut(self) -> None:
        from ..shortcut import create_desktop_shortcut

        try:
            path = create_desktop_shortcut()
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "Không tạo được lối tắt", str(exc))
            return
        QMessageBox.information(self, "Đã tạo lối tắt", f"Đã tạo lối tắt ngoài Desktop:\n{path}")


def show_after_update(parent) -> None:
    state = updater.read_state()
    changes = state.get("changes") or []
    prev = state.get("previous_version", "")
    box = QMessageBox(parent)
    box.setWindowTitle("Đã cập nhật")
    box.setIconPixmap(theme.app_pixmap(56))
    head = f"<b>Đã cập nhật lên bản {html.escape(__version__)}</b>"
    if prev and prev != __version__:
        head += f"<br><span style='color:{theme.MUTED}'>(trước đó: {html.escape(prev)})</span>"
    box.setText(head)
    if changes:
        box.setInformativeText("Có gì mới:" + _changes_html(changes))
    box.exec()
