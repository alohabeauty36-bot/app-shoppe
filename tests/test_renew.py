"""Tự gia hạn bằng chuyển khoản: app đọc phần "renew" của /me và hiện hướng dẫn."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import account as acc  # noqa: E402

INFO = {"bank": "Vietcombank", "account_no": "0123456789", "account_name": "NGUYEN VAN CHU",
        "prices": [{"months": 1, "amount": 150000, "qr": "000201..."}, {"months": 3, "amount": 400000, "qr": "..."}]}


def test_parse_renew():
    info = acc.parse_renew({**INFO, "code": "GH15"})
    assert info["code"] == "GH15" and info["prices"] == [{"months": 1, "amount": 150000}, {"months": 3, "amount": 400000}]
    assert acc.parse_renew(None) is None
    assert acc.parse_renew({**INFO, "code": ""}) is None                       # thiếu nội dung chuyển khoản
    assert acc.parse_renew({**INFO, "code": "GH1", "prices": [{"months": "1", "amount": 1}]}) is None
    lines = acc.renew_lines(info)
    assert "Nội dung chuyển khoản: GH15" in lines and "Số tiền: 1 tháng 150.000đ, 3 tháng 400.000đ" in lines
    assert acc.renew_lines(None) == []


def test_login_and_me_carry_renew():
    server, url = mock_api.start_background()
    try:
        c = acc.ApiClient(url)
        c.login("thuong", "demo1234", "may1")
        assert c.renew is None                          # người bán chưa bật
        server.state["renew"] = INFO
        c.me()
        assert c.renew["code"] == "GHtk1" and c.renew["bank"] == "Vietcombank"
    finally:
        server.shutdown()
        server.server_close()
