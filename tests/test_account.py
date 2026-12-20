"""Đăng nhập, gói Thường / VIP, nhớ phiên, dùng tạm khi mất mạng - chạy với máy chủ giả lập tools/mock_api.py."""

import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import account as acc  # noqa: E402
from app_shoppe import config, updater  # noqa: E402
from app_shoppe.db import Database  # noqa: E402


@pytest.fixture
def api():
    server, url = mock_api.start_background()
    yield server, url
    server.shutdown()
    server.server_close()


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "app.db")
    yield d
    d.close()


def code_of(fn):
    with pytest.raises(acc.ApiError) as e:
        fn()
    return e.value


def test_login_plans(api):
    _, url = api
    c = acc.ApiClient(url)
    a = c.login("thuong", "demo1234", "may1")
    assert a.plan == "standard" and a.plan_name == "Thường"
    assert a.limits == acc.STANDARD and 23 <= a.days_left() <= 25
    assert c.me().username == "thuong"
    v = acc.ApiClient(url).login("vip", "demo1234", "may1")
    assert v.limits == acc.UNLIMITED
    c.logout()
    assert code_of(c.me).code == "TOKEN_INVALID"


@pytest.mark.parametrize("user,password,code", [
    ("thuong", "sai", "INVALID_CREDENTIALS"), ("khongco", "demo1234", "INVALID_CREDENTIALS"),
    ("hethan", "demo1234", "ACCOUNT_EXPIRED"), ("khoa", "demo1234", "ACCOUNT_LOCKED")])
def test_login_refused(api, user, password, code):
    e = code_of(lambda: acc.ApiClient(api[1]).login(user, password, "may1"))
    assert e.code == code and e.blocking and not e.temporary and str(e)


def test_device_limit(api):
    _, url = api
    acc.ApiClient(url).login("thuong", "demo1234", "may1")
    acc.ApiClient(url).login("thuong", "demo1234", "may1")     # cùng máy: được
    assert code_of(lambda: acc.ApiClient(url).login("thuong", "demo1234", "may2")).code == "DEVICE_LIMIT"


def test_network_and_server_errors_are_temporary():
    e = code_of(lambda: acc.ApiClient("http://127.0.0.1:9/v1", "x").me())
    assert e.code == "OFFLINE" and e.temporary and not e.blocking
    assert acc.ApiClient._error(503, None).temporary
    assert acc.ApiClient._error(429, {"error": {"code": "TOKEN_INVALID"}}).temporary
    assert acc.ApiClient._error(401, None).code == "TOKEN_INVALID"
    # lỗi lạ không được làm mất quyền dùng app
    assert not acc.ApiClient._error(400, {"error": "x"}).blocking


def test_limits_parsing():
    f = acc.Limits.from_dict
    assert f(None, "standard") == acc.STANDARD and f(None, "vip") == acc.UNLIMITED
    assert f(None, "goi-la") == acc.STANDARD                     # gói lạ: theo mức thấp
    assert f({"max_shops": 10}, "standard").max_shops == 10
    assert f({"max_shops": None}, "standard").max_shops is None
    for bad in (-1, "5", True, 2.5):
        assert f({"max_shops": bad}, "standard").max_shops == 3
    assert f({"multi_content": "yes"}, "standard").multi_content is False
    assert acc.Limits.from_dict(acc.STANDARD.to_dict(), "vip") == acc.STANDARD


def test_bad_account_payload():
    for d in (None, {}, {"username": "a", "expires_at": "hom nay"}):
        assert code_of(lambda d=d: acc.Account.from_dict(d)).temporary


def test_session_saved_encrypted_and_offline_rules(db):
    now = acc.utcnow()
    a = acc.Account(id="1", username="an", plan_name="Thường", expires_at=now + timedelta(days=5))
    acc.save_session(db, acc.StoredSession("ma-phien-bi-mat", a, now))
    assert "ma-phien-bi-mat" not in db.get_setting(acc.SESSION_KEY)
    s = acc.load_session(db)
    assert s.token == "ma-phien-bi-mat" and s.account == a
    assert s.offline_problem(now + timedelta(hours=23)) == ""
    assert "24 giờ" in s.offline_problem(now + timedelta(hours=25))
    assert "Đồng hồ" in s.offline_problem(now - timedelta(hours=1))     # vặn lùi đồng hồ
    s.account.offline_hours = 999
    assert "hết hạn" in s.offline_problem(now + timedelta(days=6))
    db.set_setting(acc.SESSION_KEY, "b64:hong")
    assert acc.load_session(db) is None
    acc.clear_session(db)
    assert acc.load_session(db) is None


def test_device_id_stable(db):
    one = acc.device_id(db)
    assert one == acc.device_id(db) and len(one) == 32
    assert acc.short_device_id("abcd1234ffff") == "ABCD-1234"


def test_config_requires_https(monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_API", "http://api.example.com/v1")
    with pytest.raises(config.ConfigError):
        config.api_url()
    monkeypatch.setenv("APP_SHOPPE_API", "https://api.example.com/v1/")
    assert config.api_url() == "https://api.example.com/v1"
    monkeypatch.delenv("APP_SHOPPE_API")
    # bản .exe không nhận biến môi trường (không tắt được trang đăng nhập bằng cách đó)
    monkeypatch.setattr(config, "API_URL", "https://api.example.com/v1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("APP_SHOPPE_API", "")
    assert config.is_commercial()


def test_update_from_api(api, monkeypatch, tmp_path):
    server, url = api
    monkeypatch.setenv("APP_SHOPPE_API", url)
    assert updater.check_for_update(mode="frozen").available is False
    server.state["app"] = {"version": "v99.1", "url": "https://drive.google.com/file/d/ABC/view", "notes": ["Mới"],
                           "sha256": "a" * 64}
    info = updater.check_for_update(mode="frozen")
    assert info.available and info.latest_version == "99.1" and info.changes == ["Mới"]
    assert "id=ABC" in info.download_url and info.sha256 == "a" * 64
    for bad in ({"sha256": ""}, {"url": "http://x.vn/a.zip"}):
        saved = dict(server.state["app"])
        server.state["app"] = {**saved, **bad}
        with pytest.raises(updater.UpdateError):
            updater.check_for_update(mode="frozen")
        server.state["app"] = saved
    f = tmp_path / "a.zip"
    f.write_bytes(b"khac")
    with pytest.raises(updater.UpdateError):
        updater.verify_sha256(f, "a" * 64)
    assert not f.exists()


def test_admin_account(tmp_path):
    path = tmp_path / "tk.json"
    mock_api.add_admin(" Chu@Example.com ", "mat-khau-thu", path)
    assert "mat-khau-thu" not in path.read_text("utf-8")
    server, url = mock_api.start_background(own_path=path)
    c = acc.ApiClient(url)
    assert code_of(lambda: c.login("chu@example.com", "demo1234", "m")).code == "INVALID_CREDENTIALS"
    a = c.login("CHU@example.com", "mat-khau-thu", "m1")
    acc.ApiClient(url).login("chu@example.com", "mat-khau-thu", "m2")      # không giới hạn số máy
    assert a.plan == "admin" and a.plan_name == "Quản trị" and a.limits == acc.UNLIMITED
    assert a.days_left() is None and not a.expired()
    assert acc.Limits.from_dict(None, "admin") == acc.UNLIMITED
    server.shutdown()
    server.server_close()
    # mở lại: phiên cũ còn dùng được; đổi mật khẩu thì hết
    server, url = mock_api.start_background(own_path=path)
    assert acc.ApiClient(url, c.token, key=c.key).me().username == "chu@example.com"
    server.shutdown()
    server.server_close()
    mock_api.add_admin("chu@example.com", "mat-khau-moi", path)
    server, url = mock_api.start_background(own_path=path)
    assert code_of(acc.ApiClient(url, c.token, key=c.key).me).code == "TOKEN_INVALID"
    server.shutdown()
    server.server_close()


def test_failed_calls_are_reported_when_back_online(tmp_path):
    """Mất mạng, hosting trả trang lỗi: nhớ lại rồi báo cho người bán. Lỗi máy chủ đã biết thì không báo."""
    import http.server
    import threading

    class Hosting(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            self.send_response(508)
            self.end_headers()
            self.wfile.write(b"<html>Resource Limit Is Reached</html>")

        def log_message(self, *a):
            pass

    broken = http.server.HTTPServer(("127.0.0.1", 0), Hosting)
    threading.Thread(target=broken.serve_forever, daemon=True).start()
    server, url = mock_api.start_background()
    try:
        client = acc.ApiClient(url)
        client.login("vip", "demo1234", "may-1")
        for base, code in ((f"http://127.0.0.1:{broken.server_port}", "HTTP_508"), ("http://127.0.0.1:9", "OFFLINE")):
            client.base_url = base
            with pytest.raises(acc.ApiError) as e:
                client.me()
            assert e.value.temporary, code
        client.report_failures()                        # vẫn đang mất mạng: giữ lại
        assert client.has_failures()
        client.base_url = url
        with pytest.raises(acc.ApiError):
            client.request("GET", "/products/khong-co/media")     # máy chủ đã trả lời: không tính
        client.report_failures()
        sent = server.state["reported"]
        assert [r["code"] for r in sent] == ["HTTP_508", "OFFLINE"]
        assert sent[0]["status"] == 508 and sent[0]["path"] == "/me" and 0 <= sent[0]["ago"] < 60
        assert client.token not in str(sent) and not client.has_failures()
    finally:
        broken.shutdown()
        server.shutdown()


def test_old_server_without_report_api_is_fine(monkeypatch):
    client = acc.ApiClient("http://127.0.0.1:9/v1", "t")
    with pytest.raises(acc.ApiError):
        client.me()

    def not_found(*_a, **_k):
        raise acc.ApiError("NOT_FOUND")

    monkeypatch.setattr(client, "request", not_found)
    client.report_failures()
    assert not client.has_failures()
