"""Các màn hình chia tab: phải mở đúng tab có chỗ cần người dùng xem."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtCore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402
from test_login_gui import app, env, window  # noqa: E402,F401

from app_shoppe.db import STEP_OK, Profile  # noqa: E402
from app_shoppe.gui.dialogs import SettingsDialog  # noqa: E402
from app_shoppe.gui.product_dialogs import PostDialog  # noqa: E402
from app_shoppe.products import Product  # noqa: E402


def current(tabs) -> str:
    return tabs.tabText(tabs.currentIndex())


def test_post_dialog_opens_tab_with_the_problem(env, window, monkeypatch):  # noqa: F811
    _, db = env
    win = window("vip", shops=2)
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a[1]))
    dlg = PostDialog(win, db, [Product(name="Trà hoa cúc", weight_text="100 g")], db.list_profiles(), lambda _: False, set())
    assert current(dlg.option_tabs) == "Chọn shop"
    dlg.option_tabs.setCurrentIndex(1)
    dlg._ok()
    assert current(dlg.option_tabs) == "Chọn shop" and said == ["Chưa chọn shop"]

    dlg.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
    dlg._update_estimate()
    assert current(dlg.option_tabs) == "Chọn shop (1)"
    dlg.gap_min.setValue(9)
    dlg.gap_max.setValue(2)
    dlg._ok()
    assert current(dlg.option_tabs) == "Nhịp đăng" and len(said) == 2


def test_settings_warns_on_telegram_tab(env, window, monkeypatch):  # noqa: F811
    _, db = env
    dlg = SettingsDialog(window("vip"), db)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    dlg.tg_enabled.setChecked(True)
    dlg._save()
    assert current(dlg.tabs) == "Telegram"


def test_health_page_sees_shops_added_after_start(env, window):  # noqa: F811
    _, db = env
    win = window("vip")
    db.add_profile(Profile(name="Shop mới"))
    win.reload()
    win.show()
    win.tabs.setCurrentIndex(3)
    assert win.health_tab.table.rowCount() == 1


def test_screenshot_tab_only_when_step_has_one(env, window, tmp_path):  # noqa: F811
    from PIL import Image

    _, db = env
    win = window("vip", shops=1)
    shot = tmp_path / "x.png"
    Image.new("RGB", (40, 30)).save(shot)
    product = db.add_product(Product(name="Trà", weight_text="100 g"))
    job = db.create_job(product.id, db.list_profiles()[0].id, "Trà", "Shop 1", batch="b")
    db.init_steps(job)
    first, second = db.list_steps(job)[:2]
    db.set_step(job, first["key"], STEP_OK, "", "", str(shot))
    tab = win.history_tab
    tab.refresh()
    tab.jobs.selectRow(0)
    tab.steps.selectRow(0)
    assert tab.side.isTabEnabled(1) and not tab.shot_label.pixmap().isNull()
    tab.steps.selectRow(1)
    assert second["key"] and not tab.side.isTabEnabled(1)
