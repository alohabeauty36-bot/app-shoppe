"""Điểm khởi động ứng dụng."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, __version__, config, paths
from .db import Database


def setup_logging() -> None:
    handler = RotatingFileHandler(paths.log_path(), maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None:  # bản .exe không có cửa sổ console
        root.addHandler(logging.StreamHandler())


def selftest() -> int:
    """Kiểm tra nhanh bản đóng gói: Playwright khởi động được và mã hóa hoạt động."""
    from playwright.sync_api import sync_playwright

    from . import secret

    try:
        assert secret.decrypt(secret.encrypt("thử")) == "thử"
        from . import device_key

        key = device_key.DeviceKey()
        h = key.headers("GET", "/me", "", b"")
        assert device_key.verify(key.public, h["X-Signature"], device_key.message(
            "GET", "/me", "", h["X-Timestamp"], h["X-Nonce"], b"")), "chữ ký gọi máy chủ không chạy"
        import openpyxl  # noqa: F401  (đọc file Excel sản phẩm)
        import PIL  # noqa: F401  (cắt ảnh 1:1, gắn khung)
        from PySide6 import QtSvg  # noqa: F401  (icon giao diện)

        from .gui import theme
        assert (theme.ASSETS / "app.png").exists(), "thiếu icon app"
        with sync_playwright():
            pass
    except Exception:
        logging.getLogger("app_shoppe").exception("Selftest thất bại")
        return 2
    logging.getLogger("app_shoppe").info("Selftest OK")
    return 0


def _windows_app_id() -> None:
    """Để thanh taskbar Windows hiện icon App Shoppe thay vì icon Python."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AlohaBeauty.AppShoppe")
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    if "--selftest" in sys.argv:
        setup_logging()
        return selftest()
    setup_logging()
    log = logging.getLogger("app_shoppe")
    after_update = "--after-update" in sys.argv
    log.info("Khởi động %s %s, dữ liệu tại %s%s", APP_NAME, __version__, paths.data_dir(),
             " (vừa cập nhật)" if after_update else "")

    _windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    from .gui import theme

    theme.apply(app)

    # Chỉ cho chạy 1 cửa sổ app trên cùng thư mục dữ liệu, tránh 2 nơi cùng mở 1 profile.
    # Vừa cập nhật xong thì chờ bản cũ thoát hẳn.
    lock = QLockFile(str(paths.data_dir() / "app.lock"))
    if not lock.tryLock(30000 if after_update else 100):
        QMessageBox.warning(None, APP_NAME, "Ứng dụng đang chạy rồi (cùng thư mục dữ liệu).")
        return 1

    from .gui.main_window import MainWindow

    db = Database(paths.db_path())
    try:
        account = None
        try:
            commercial = config.is_commercial()
        except config.ConfigError as exc:
            QMessageBox.critical(None, APP_NAME, str(exc))
            return 1
        if commercial:
            from .gui.login import AccountController, LoginDialog

            account = AccountController(db)
            # Đóng trang đăng nhập = thoát app, không mở cửa sổ chính
            app.setQuitOnLastWindowClosed(False)
            if not LoginDialog(account).exec():
                return 0
            app.setQuitOnLastWindowClosed(True)
        window = MainWindow(db, after_update=after_update, account=account)
        window.show()
        return app.exec()
    finally:
        db.close()
        lock.unlock()


if __name__ == "__main__":
    sys.exit(main())
