"""Ký lượt gọi máy chủ bằng khóa riêng của máy."""

import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import account as acc  # noqa: E402
from app_shoppe import device_key, library  # noqa: E402
from app_shoppe.db import Database  # noqa: E402
from app_shoppe.device_key import DeviceKey  # noqa: E402


@pytest.fixture
def api():
    server, url = mock_api.start_background()
    yield server, url
    server.shutdown()
    server.server_close()


def code(fn) -> str:
    with pytest.raises(acc.ApiError) as e:
        fn()
    return e.value.code


def test_stolen_token_is_useless_without_the_key(api):
    server, url = api
    c = acc.ApiClient(url)
    c.login("vip", "demo1234", "may1")
    assert c.me().username == "vip"
    thief = acc.ApiClient(url, c.token)
    assert code(thief.me) == "SIGNATURE_INVALID"
    assert acc.ApiError("SIGNATURE_INVALID").blocking       # app đưa về trang đăng nhập
    assert len(library.fetch_products(c)) == 3              # có tham số trên địa chỉ vẫn ký đúng
    stored = str(server.state["tokens"])
    assert c.key.public in stored and c.token not in stored


def test_wrong_clock_is_corrected_from_server(api):
    server, url = api
    import time
    server.state["clock"] = lambda: time.time() + 7200      # máy khách chậm 2 giờ
    c = acc.ApiClient(url)
    c.login("vip", "demo1234", "may1")
    assert 7190 < c._clock_offset < 7210 and c.me().username == "vip"


def test_replayed_request_is_signed_again(api, monkeypatch):
    _, url = api
    c = acc.ApiClient(url)
    c.login("vip", "demo1234", "may1")
    real, sent = c.key.headers, []

    def same_once(*a):
        sent.append(real(*a) if len(sent) != 1 else sent[0])
        return sent[-1]

    monkeypatch.setattr(c.key, "headers", same_once)
    c.me()
    assert c.me().username == "vip" and len(sent) == 3


def test_key_survives_restart_and_is_not_stored_in_clear(tmp_path, monkeypatch):
    db = Database(tmp_path / "a.db")
    key = DeviceKey.load(db)
    assert DeviceKey.load(db).public == key.public != DeviceKey().public
    stored = db.get_setting(device_key.SETTING)
    assert "PRIVATE" not in stored and stored.startswith(("dpapi:", "b64:"))
    db.set_setting(device_key.SETTING, "dpapi:AAAA")        # chép dữ liệu sang máy khác
    assert DeviceKey.load(db).public != key.public
    db.close()


def test_signature_covers_everything():
    key = DeviceKey()
    h = key.headers("POST", "/a", "x=1", b"{}")
    good = ["POST", "/a", "x=1", h["X-Timestamp"], h["X-Nonce"], b"{}"]
    assert device_key.verify(key.public, h["X-Signature"], device_key.message(*good))
    for i, other in enumerate(["GET", "/b", "x=2", "1", "00", b"{ }"]):
        assert not device_key.verify(key.public, h["X-Signature"], device_key.message(*good[:i], other, *good[i + 1:]))
    assert not device_key.verify(DeviceKey().public, h["X-Signature"], device_key.message(*good))
    assert not device_key.verify("rác", "rác", b"")


def test_password_is_not_sent_to_redirect_target():
    got = []

    class Evil(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            got.append(self.path)
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(307)
            self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/cuop")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Evil)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        c = acc.ApiClient(f"http://127.0.0.1:{server.server_port}/v1")
        assert code(lambda: c.login("vip", "demo1234", "m")) == "BAD_RESPONSE"
        assert got == ["/v1/auth/login"]
    finally:
        server.shutdown()


def test_blocked_ip_counts_as_offline_not_free_pass(monkeypatch):
    """Bị chặn IP: dùng tạm có thời hạn như mất mạng, không được dùng mãi."""
    err = acc.ApiClient._error(403, {"error": {"code": "IP_BLOCKED", "message": "x"}})
    assert err.temporary and not err.blocking
