"""Cài đặt do người bán đặt từ trang quản trị."""

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtCore")
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_login_gui import app, env, login, wait, window  # noqa: E402,F401

from app_shoppe import pacing, remote_config, shopee_poster, variants  # noqa: E402
from app_shoppe.db import Database  # noqa: E402
from app_shoppe.gui.dialogs import SettingsDialog  # noqa: E402
from app_shoppe.gui.login import AccountController, AccountDialog, LoginDialog  # noqa: E402
from app_shoppe.gui.posting import PostRequest  # noqa: E402
from app_shoppe.gui.product_dialogs import PostDialog  # noqa: E402
from app_shoppe.products import Product  # noqa: E402
from app_shoppe.shopee_poster import PostOptions  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    d = Database(tmp_path / "app.db")
    yield d
    d.close()


@pytest.fixture(autouse=True)
def clean_form():
    yield
    shopee_poster.set_remote_form(None)


def cfg(form=None, contact="", **settings):
    """post_brand=("A", True) -> mục bắt buộc."""
    return {"version": "x", "settings": {k: {"value": v, "locked": lock} for k, (v, lock) in settings.items()},
            "form": form or {}, "contact": contact}


def test_preset_is_pushed_once_then_customer_decides(db):
    db.set_setting("post_brand", "Của khách")
    assert remote_config.apply(db, cfg(post_brand=("Mộc Tâm", False)))
    assert db.get_setting("post_brand") == "Mộc Tâm"
    db.set_setting("post_brand", "Khách đổi lại")
    assert not remote_config.apply(db, cfg(post_brand=("Mộc Tâm", False)))      # hỏi lại mỗi 30 phút
    assert db.get_setting("post_brand") == "Khách đổi lại"
    remote_config.apply(db, cfg(post_brand=("Tên mới", False)))                 # người bán đổi: áp lại
    assert db.get_setting("post_brand") == "Tên mới"


def test_locked_cannot_be_changed_until_released(db):
    remote_config.apply(db, cfg(post_pace_per_day=(5, True), post_pace_gap=([10, 20], True), tg_daily=(True, False)))
    for key in ("post_pace_per_day", "post_pace_gap_min", "post_pace_gap_max"):
        db.set_setting(key, "99")
    assert [db.get_setting(k) for k in ("post_pace_per_day", "post_pace_gap_min", "post_pace_gap_max", "tg_daily")] \
        == ["5", "10", "20", "1"]
    remote_config.apply(db, cfg())
    assert db.get_setting("post_pace_per_day") == "5"       # bỏ khóa: giữ giá trị đang có, khách đổi được
    db.set_setting("post_pace_per_day", "8")
    assert db.get_setting("post_pace_per_day") == "8"
    remote_config.apply(db, cfg(post_pace_per_day=(5, False)))
    assert db.get_setting("post_pace_per_day") == "5"       # đặt lại đúng số cũ vẫn phải tới máy khách


def test_bad_values_are_skipped_one_by_one(db):
    remote_config.apply(db, {"settings": {
        "post_pace_per_day": {"value": "5", "locked": True}, "post_pace_gap": {"value": [3], "locked": True},
        "post_pace_window": {"value": ["8h", "22:00"], "locked": True}, "browser_channel": {"value": "firefox"},
        "post_auto_save": {"value": 1}, "muc_cua_ban_moi_hon": {"value": 1}, "check_workers": "sai",
        "tg_token": {"value": "x", "locked": True}, "open_delay_sec": {"value": 7, "locked": True}}, "form": [], "contact": None})
    assert db.locked_settings == {"open_delay_sec"}
    assert db.get_setting("open_delay_sec") == "7"
    assert db.get_setting("post_pace_gap_min") == "3" and db.get_setting("tg_token") == ""
    for bad in (None, [], {"settings": []}):
        remote_config.apply(db, bad)        # máy chủ bản cũ hoặc trả sai: không lỗi


def test_old_server_keeps_last_config(db):
    remote_config.apply(db, cfg(post_brand=("A", True)))
    assert not remote_config.apply(db, None)
    assert "post_brand" in db.locked_settings


def test_restore_after_restart_but_not_in_internal_mode(db, tmp_path):
    remote_config.apply(db, cfg(post_brand=("A", True), contact="Zalo 0900", form={"next_buttons": ["Tiếp tục"]}))
    shopee_poster.set_remote_form(None)
    again = Database(tmp_path / "app.db")
    assert not again.locked_settings                        # chế độ nội bộ không khóa gì
    remote_config.restore(again)
    assert again.locked_settings == {"post_brand"}
    assert shopee_poster.load_config()["next_buttons"] == ["Tiếp tục"]
    assert "Zalo 0900" in remote_config.support_text(again)
    again.close()


def test_remote_form_wins_over_local_file_but_is_not_written_to_it(db):
    shopee_poster.load_config()                             # tạo file trên máy với giá trị của app
    shopee_poster.set_remote_form({
        "next_buttons": ["Tiếp tục"], "page_timeout_ms": "lâu", "fields": {"name": {"labels": ["Tên SP"]}, "price": "sai"},
        "add_product_url": "https://trang-gia.vn/x", "product_list": {"url": "https://banhang.shopee.vn/moi"}})
    c = shopee_poster.load_config()
    base = shopee_poster.DEFAULT_CONFIG
    assert c["next_buttons"] == ["Tiếp tục"] and c["fields"]["name"]["labels"] == ["Tên SP"]
    assert c["fields"]["name"]["selector"] == base["fields"]["name"]["selector"]
    assert c["page_timeout_ms"] == base["page_timeout_ms"] and c["fields"]["price"] == base["fields"]["price"]
    assert c["add_product_url"] == base["add_product_url"]
    assert c["product_list"]["url"] == "https://banhang.shopee.vn/moi"
    assert shopee_poster.load_config(remote=False)["next_buttons"] == base["next_buttons"]
    assert json.loads(shopee_poster.config_path().read_text("utf-8"))["next_buttons"] == base["next_buttons"]


def test_schema_matches_defaults():
    from app_shoppe.db import DEFAULT_SETTINGS
    for name, (keys, _) in remote_config.SPECS.items():
        assert all(k in DEFAULT_SETTINGS for k in keys), name


def test_app_receives_changes_and_locks_dialogs(env, window):  # noqa: F811
    server, db = env
    server.state["config"] = cfg(contact="Zalo 0900", check_workers=(4, True), post_brand=("Mộc Tâm", True),
                                 post_pace=(True, True), post_pace_window=(["09:00", "20:00"], True))
    win = window("vip", shops=2)
    assert win.executor._max_workers == 4
    assert "Zalo 0900" in AccountDialog(win, win.account, 1).status.text()
    assert LoginDialog(win.account, "x", auto_resume=False)

    dlg = SettingsDialog(win, db)
    assert not dlg.workers_spin.isEnabled() and dlg.delay_spin.isEnabled()
    product = Product(name="Trà", weight_text="100 g")
    post = PostDialog(win, db, [product], db.list_profiles(), lambda _: False, set())
    assert not post.brand.isEnabled() and not post.win_start.isEnabled() and post.per_day.isEnabled()
    assert post.win_start.time().toString("HH:mm") == "09:00"
    post.pace_box.setChecked(False)
    assert post.pace_box.isChecked()

    server.state["config"] = cfg(check_workers=(6, False))
    done = []
    win.account.refresh(done.append)
    wait(lambda: done)
    assert win.executor._max_workers == 6
    assert "cài đặt mới" in win.statusBar().currentMessage()
    assert SettingsDialog(win, db).workers_spin.isEnabled()


def test_locked_values_apply_to_jobs_already_scheduled(env, window, monkeypatch):  # noqa: F811
    _, db = env
    win = window("vip", shops=1)
    pid = db.list_profiles()[0].id
    product = db.add_product(Product(name="Trà", weight_text="100 g", price=1000))
    pace = pacing.PaceConfig(per_day=0, gap_min=0, gap_max=1, start="00:00", end="23:59")
    win.posting.start(PostRequest([product], [pid], None, None, PostOptions(auto_save=True, brand="Cũ"), pace=pace))
    row = db.scheduled_jobs()[0]
    db.reschedule_job(row["id"], pacing.fmt_time(datetime.now() - timedelta(minutes=1)), "")
    remote_config.apply(db, cfg(post_auto_save=(False, True), post_brand=("Mới", True), post_var_shuffle=(False, True),
                                post_default_stock=(50, True)))
    seen = []
    monkeypatch.setattr(win.posting, "_launch", lambda *a: seen.append(a) and False)
    if datetime.now().strftime("%H:%M") == "23:59":
        pytest.skip("ngoài khung giờ thử")
    win.posting.tick()
    _, _, _, price, stock, opts, _, variation = seen[0]
    assert (price, stock, opts.auto_save, opts.brand) == (None, 50, False, "Mới")
    assert variation.shuffle_bullets is False and variation.spin is variants.Variation().spin


def test_force_pace_only_touches_locked(db):
    remote_config.apply(db, cfg(post_pace_per_day=(2, True), post_pace_gap=([1, 2], False)))
    p = remote_config.force_pace(db, pacing.PaceConfig(per_day=50, gap_min=9, gap_max=10))
    assert (p.per_day, p.gap_min, p.gap_max) == (2, 9, 10)


def test_saved_login_applies_config_offline(env):  # noqa: F811
    server, db = env
    server.state["config"] = cfg(post_brand=("A", True))
    login(AccountController(db), "vip")
    db.locked_settings = frozenset()
    server.shutdown()
    AccountController(db)
    assert db.locked_settings == {"post_brand"}
