"""Trang đăng nhập và giới hạn gói trong cửa sổ chính (cửa sổ thật, máy chủ giả lập)."""

import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import account as acc  # noqa: E402
from app_shoppe import pacing, updater, variants  # noqa: E402
from app_shoppe.db import JOB_ERROR, Database, Profile  # noqa: E402
from app_shoppe.gui import main_window  # noqa: E402
from app_shoppe.gui.login import AccountController, AccountDialog, LoginDialog  # noqa: E402
from app_shoppe.gui.posting import PostRequest  # noqa: E402
from app_shoppe.shopee_poster import PostOptions  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(cond, seconds=8.0):
    end = time.time() + seconds
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("Chờ quá lâu")


@pytest.fixture
def env(app, tmp_path, monkeypatch):
    server, url = mock_api.start_background()
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("APP_SHOPPE_API", url)
    monkeypatch.setattr(updater, "check_for_update", lambda *a, **k: (_ for _ in ()).throw(updater.UpdateError("")))
    db = Database(tmp_path / "app.db")
    db.set_setting("shortcut_offered", "1")
    db.set_setting("auto_check_update", "0")
    yield server, db
    db.close()
    server.shutdown()
    server.server_close()


def login(ctl, user):
    out = []
    ctl.login(user, "demo1234", True, out.append)
    wait(lambda: out)
    assert out == [None]


@pytest.fixture
def window(env):
    server, db = env
    made = []

    def make(user, shops=0):
        for i in range(shops):
            db.add_profile(Profile(name=f"Shop {i + 1}"))
        ctl = AccountController(db)
        login(ctl, user)
        win = main_window.MainWindow(db, account=ctl)
        made.append(win)
        return win

    yield make
    for win in made:
        win.force_quit()


def test_login_page(env):
    _, db = env
    ctl = AccountController(db)
    dlg = LoginDialog(ctl)
    dlg.show()
    dlg.submit()
    assert "Nhập email" in dlg.error.text()
    dlg.username.setText("thuong")
    dlg.password.setText("sai")
    dlg.submit()
    assert not dlg.btn_login.isEnabled()
    wait(dlg.btn_login.isEnabled)
    assert "Sai tên" in dlg.error.text() and not dlg.error.isHidden()
    dlg.password.setText("demo1234")
    dlg.submit()
    wait(lambda: dlg.result() == QtWidgets.QDialog.DialogCode.Accepted)
    assert ctl.account.username == "thuong" and dlg.password.text() == ""
    # mở app lần sau: tự vào bằng phiên đã nhớ
    again = AccountController(db)
    dlg = LoginDialog(again)
    dlg.show()
    wait(lambda: dlg.result() == QtWidgets.QDialog.DialogCode.Accepted)
    assert again.account.full_name == "Nguyễn Văn An"


def test_not_remembered(env):
    _, db = env
    ctl = AccountController(db)
    out = []
    ctl.login("vip", "demo1234", False, out.append)
    wait(lambda: out)
    assert ctl.logged_in and acc.load_session(db) is None and ctl.saved_username() == ""


def test_resume_offline_then_expired(env):
    server, db = env
    ctl = AccountController(db)
    login(ctl, "thuong")
    server.shutdown()
    server.server_close()
    again, out = AccountController(db), []
    again.resume(out.append)
    wait(lambda: out)
    assert out == [None] and again.offline and again.logged_in
    # quá 24 giờ không kiểm tra được: không cho vào, nhưng giữ phiên đã nhớ
    s = acc.load_session(db)
    s.verified_at -= acc.timedelta(hours=30)
    acc.save_session(db, s)
    third, out = AccountController(db), []
    third.resume(out.append)
    wait(lambda: out)
    assert "24 giờ" in str(out[0]) and not third.logged_in and acc.load_session(db) is not None


def test_standard_plan_caps_shops(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "information", lambda *a, **k: shown.append(a[2]))
    win = window("thuong", shops=5)
    assert len(win.allowed_profile_ids()) == 3
    win.add_profile()
    assert "tối đa 3 shop" in shown[0] and len(win.db.list_profiles()) == 5
    opened = []
    monkeypatch.setattr(win, "_process_open_queue", lambda: opened.extend(win.open_queue))
    ids = sorted(win.profiles)
    assert win.open_ids(ids, interactive=False, allow_no_proxy=True) == ids[:3] == opened
    win.open_queue.clear()
    win.refresh_table()
    pills = [win.table.item(r, main_window.C_BROWSER).text() for r in range(5)]
    assert pills.count("Ngoài gói") == 2
    assert "Thường" == win.account_card.plan.text()


def test_sync_and_post_respect_plan(window, env, monkeypatch):
    _, db = env
    win = window("thuong", shops=4)
    win.products_tab.sync_library()
    wait(lambda: len(win.products_tab.products) == 3)
    tea = db.list_products()[0]
    launched = []
    monkeypatch.setattr(win.posting, "_launch", lambda job, product, pid, price, stock, opts, cfg, var=None:
                        launched.append((pid, variants.product_content(product, pid, var)[0])) and False)
    n, _ = win.posting.start(PostRequest([tea], sorted(win.profiles), None, None, PostOptions()))
    assert n == 3 and len({name for _, name in launched}) == 1


def test_vip_posts_different_names(window, env, monkeypatch):
    _, db = env
    win = window("vip", shops=4)
    assert len(win.allowed_profile_ids()) == 4
    win.products_tab.sync_library()
    wait(lambda: len(win.products_tab.products) == 3)
    win.posting.start(PostRequest([db.list_products()[0]], sorted(win.profiles), None, None, PostOptions(),
                                  pace=pacing.PaceConfig()))
    assert len({r["product_name"] for r in db.scheduled_jobs()}) == 4


def test_library_job_gets_media_loader(window, env, monkeypatch):
    _, db = env
    win = window("thuong", shops=1)
    win.products_tab.sync_library()
    wait(lambda: len(win.products_tab.products) == 3)
    pid = next(iter(win.profiles))
    got = []
    monkeypatch.setattr(win.browser, "is_open", lambda _pid: True)
    monkeypatch.setattr(win.posting, "_dispatch", lambda p, job, payload, cfg, opts: got.append(payload))
    win.posting.start(PostRequest([db.list_products()[0]], [pid], None, None, PostOptions()))
    media = got[0].media_loader(lambda _t: None, lambda: False)
    assert len(media.plan.sources) == 9 and media.video
    monkeypatch.undo()
    win.posting.active.clear()


def test_library_product_needs_login(env, app):
    _, db = env
    ctl = AccountController(db)
    login(ctl, "thuong")
    win = main_window.MainWindow(db, account=ctl)
    win.products_tab.sync_library()
    wait(lambda: len(win.products_tab.products) == 3)
    win.force_quit()
    pid = db.add_profile(Profile(name="A")).id
    plain = main_window.MainWindow(db)          # chế độ nội bộ, không có tài khoản
    assert plain.account_card is None and plain.products_tab.act_sync is None
    plain.posting.start(PostRequest([db.list_products()[0]], [pid], None, None, PostOptions()))
    assert db.conn.execute("SELECT status FROM post_jobs").fetchone()[0] == JOB_ERROR
    plain.force_quit()


def test_locked_while_running(window, env, monkeypatch):
    server, db = env
    win = window("vip", shops=1)
    win.show()
    calls = []

    class FakeLogin:
        def __init__(self, ctl, message="", **kw):
            calls.append(message)

        def exec(self):
            assert win.account_locked and win.shop_block_reason(next(iter(win.profiles)))
            return 0

    monkeypatch.setattr("app_shoppe.gui.login.LoginDialog", FakeLogin)
    quits = []
    monkeypatch.setattr(win, "force_quit", lambda: quits.append(1))
    server.state["accounts"]["vip"]["locked"] = True
    win.account.refresh()
    wait(lambda: quits)
    assert "bị khóa" in calls[0] and acc.load_session(db) is None
    monkeypatch.undo()


def test_logout_then_login_other_plan(window, env, monkeypatch):
    _, db = env
    win = window("vip", shops=4)
    win.show()
    monkeypatch.setattr(main_window, "ask_yes_no", lambda *a, **k: (True, False))

    class FakeLogin:
        def __init__(self, ctl, message="", **kw):
            assert message == "" and not win.isVisible() and not ctl.logged_in
            self.ctl = ctl

        def exec(self):
            login(self.ctl, "thuong")
            return 1

    monkeypatch.setattr("app_shoppe.gui.login.LoginDialog", FakeLogin)
    win.logout()
    assert win.isVisible() and not win.account_locked and len(win.allowed_profile_ids()) == 3
    assert win.account_card.plan.text() == "Thường"


def test_account_dialog(window):
    win = window("thuong", shops=2)
    dlg = AccountDialog(win, win.account, 2)
    assert dlg.values["Số shop"].text() == "2 / 3" and "9 ảnh" in dlg.values["Kho ảnh, video"].text()
    assert dlg.pay.isHidden()                   # người bán chưa bật tự gia hạn
    dlg._refresh()
    wait(dlg.btn_refresh.isEnabled)
    assert "Đã cập nhật" in dlg.status.text()


def test_account_dialog_shows_bank_transfer(window, env):
    server, _ = env
    server.state["renew"] = {"bank": "Vietcombank", "account_no": "0123456789", "account_name": "NGUYEN VAN CHU",
                             "prices": [{"months": 1, "amount": 150000, "qr": "000201"}]}
    win = window("thuong")
    dlg = AccountDialog(win, win.account, 0)
    assert not dlg.pay.isHidden()
    assert "Nội dung chuyển khoản: GHtk1" in dlg.pay.text() and "1 tháng 150.000đ" in dlg.pay.text()


def test_update_from_login_page(env, monkeypatch):
    """Không đăng nhập được vì bản cũ thì vẫn cập nhật được ngay ở trang đăng nhập."""
    _, db = env
    ctl = AccountController(db)
    dlg = LoginDialog(ctl)
    dlg.show()
    assert dlg.btn_update.isVisible() and dlg.forced.isHidden()
    dlg.show_error("Bản phần mềm này đã cũ.", "https://tai.vn/a.zip", "APP_OUTDATED")
    assert dlg.btn_update_now.isVisible() and dlg.btn_download.isVisible() and dlg.btn_update_now.isDefault()
    dlg.show_error("Sai tên đăng nhập hoặc mật khẩu.")
    assert dlg.forced.isHidden() and dlg.btn_login.isDefault()

    info = updater.UpdateInfo(mode="frozen", available=True, current_version="0.20.0", current_commit="",
                              latest_version="0.21.0", latest_ref="0.21.0", latest_date="", download_url="https://x/a.zip")
    dlg.set_update_info(info)
    assert dlg.btn_update.text() == "Có bản mới 0.21.0"
    opened = []

    class FakeUpdate:
        def __init__(self, host, given=None):
            opened.append(given)
            assert host.db is db
            host.force_quit()       # cài xong: trang đăng nhập đóng để app thoát và mở bản mới

        def exec(self):
            return 1

    monkeypatch.setattr("app_shoppe.gui.update_dialog.UpdateDialog", FakeUpdate)
    dlg.btn_update.click()
    assert opened == [info] and dlg.result() == QtWidgets.QDialog.DialogCode.Rejected


def test_forced_update_while_running(window, env, monkeypatch):
    """Máy chủ bắt lên bản mới lúc app đang mở: trang đăng nhập hiện lại phải có nút cập nhật."""
    win = window("vip")
    win.show()
    shown = []

    class FakeLogin(LoginDialog):
        def exec(self):
            shown.append((not self.btn_update_now.isHidden() and not self.forced.isHidden(), self.host is win))
            return 0

    monkeypatch.setattr("app_shoppe.gui.login.LoginDialog", FakeLogin)
    monkeypatch.setattr(win, "force_quit", lambda: shown.append("thoát"))
    def outdated():
        raise acc.ApiError("APP_OUTDATED", "Bản 0.20.0 đã cũ.", url="https://tai.vn/a.zip")

    monkeypatch.setattr(win.account.client, "me", outdated)
    win.account.refresh()
    wait(lambda: "thoát" in shown)
    assert shown[0] == (True, True)
    monkeypatch.undo()


def test_library_change_shows_banner_and_sync_hides_it(window, env):
    server, _ = env
    win = window("vip")
    wait(lambda: not win.notice_bar.isHidden())
    labels = [w.text() for w in win.notice_bar.findChildren(QtWidgets.QLabel) if w.isVisibleTo(win.notice_bar)]
    n = len(server.state["products"])
    assert any(f"Kho có {n} sản phẩm mới" in t for t in labels)
    sync = next(b for b in win.notice_bar.findChildren(QtWidgets.QPushButton) if b.text() == "Đồng bộ ngay")
    sync.click()
    wait(lambda: win.notice_bar.isHidden())
    assert win.db.get_setting("library_seen") == win.account.client.library["version"]
    assert any(p.remote_id for p in win.db.list_products())

    # Người bán thêm sản phẩm: lần hỏi máy chủ sau báo 1 sản phẩm mới; Để sau thì ẩn tới khi kho đổi tiếp
    server.state["products"].append({**server.state["products"][0], "id": "tra-moi"})
    win.account.refresh()
    wait(lambda: not win.notice_bar.isHidden())
    later = next(b for b in win.notice_bar.findChildren(QtWidgets.QPushButton) if b.text() == "Để sau")
    assert any("Kho có 1 sản phẩm mới" in w.text() for w in win.notice_bar.findChildren(QtWidgets.QLabel))
    later.click()
    assert win.notice_bar.isHidden()
    win.account.refresh()                       # kho không đổi thêm: không hiện lại
    end = time.time() + 0.8
    while time.time() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)
    assert win.notice_bar.isHidden()
