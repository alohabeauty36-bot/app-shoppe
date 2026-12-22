"""Khai shop theo gói và báo lượt đăng cho máy chủ (post_sync.py), chạy với máy chủ giả lập tools/mock_api.py."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import library as lib  # noqa: E402
from app_shoppe import post_sync  # noqa: E402
from app_shoppe.account import ApiClient  # noqa: E402
from app_shoppe.db import JOB_CLOSED, JOB_ERROR, JOB_EXISTS, JOB_SAVED, Database, Profile  # noqa: E402
from app_shoppe.shopee_poster import PostPayload, ShopeePoster  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    server, url = mock_api.start_background()
    dbs = []

    def device(user: str, name: str):
        db = Database(tmp_path / f"{name}.db")
        db.report_posts = True
        dbs.append(db)
        client = ApiClient(url)
        limits = client.login(user, "demo1234", name).limits
        return client, db, limits

    yield server, device
    for db in dbs:
        db.close()
    server.shutdown()
    server.server_close()


def test_shop_key_from_cookies():
    read = post_sync.shop_key_from_cookies
    assert read([{"name": "SPC_F", "value": "abc"}, {"name": "SPC_U", "value": "123456789"}]) == "123456789"
    assert read([{"name": "SPC_U", "value": "-"}, {"name": "SPC_SC_UD", "value": "987"}]) == "987"
    assert read([{"name": "SPC_U", "value": "-"}]) == ""
    assert read([]) == ""


def test_standard_plan_limited_by_server(env):
    _, device = env
    client, db, _ = device("thuong", "may1")
    pids = [db.add_profile(Profile(name=f"Shop {i}")).id for i in range(5)]
    for i in range(3):
        assert post_sync.check_shop(client, db, pids[i], f"Shop {i}", f"11{i}") == ""
        assert db.profile_shop(pids[i])[0] == f"11{i}" and db.profile_shop(pids[i])[1]
    assert post_sync.check_shop(client, db, pids[0], "Shop 0", "110") == ""       # shop cũ: vẫn được
    reason = post_sync.check_shop(client, db, pids[3], "Shop 3", "999")
    assert "3 shop" in reason and "110, 111, 112" in reason
    assert db.profile_shop(pids[3]) == ("999", "")
    # Không đọc được mã shop (chưa đăng nhập Shopee): để bước kiểm tra đăng nhập báo
    assert post_sync.check_shop(client, db, pids[4], "Shop 4", "") == ""


def test_shop_check_offline_allows_only_known_shops(env):
    _, device = env
    client, db, _ = device("vip", "may1")
    known = db.add_profile(Profile(name="Cũ")).id
    new = db.add_profile(Profile(name="Mới")).id
    assert post_sync.check_shop(client, db, known, "Cũ", "111") == ""
    client.base_url = "http://127.0.0.1:9/v1"     # mất mạng
    assert post_sync.check_shop(client, db, known, "Cũ", "111") == ""
    assert "cần có mạng" in post_sync.check_shop(client, db, new, "Mới", "222")
    assert "cần có mạng" in post_sync.check_shop(client, db, known, "Cũ", "333")     # profile đổi sang shop khác


def test_old_server_without_shop_api_does_not_block(env):
    server, device = env
    client, db, _ = device("thuong", "may1")
    pid = db.add_profile(Profile(name="Shop")).id
    server.RequestHandlerClass = type("OldHandler", (mock_api.Handler,), {
        "shop": lambda self, acc, body: self.fail(404, "NOT_FOUND")})
    assert post_sync.check_shop(client, db, pid, "Shop", "111") == ""


def _job(db, product, pid, status):
    job = db.create_job(product.id, pid, product.name, "Shop")
    db.update_job(job, status, "ghi chú" if status == JOB_ERROR else "")
    return job


def test_reports_sent_once_and_shared_between_devices(env):
    server, device = env
    c1, db1, limits = device("vip", "may1")
    c2, db2, _ = device("vip", "may2")
    for client, db in ((c1, db1), (c2, db2)):
        lib.sync(db, lib.fetch_products(client), limits)
    tea1, ginger1, _ = db1.list_products()
    shop1 = db1.add_profile(Profile(name="Shop An")).id
    db1.set_profile_shop(shop1, "555", ok=True)
    _job(db1, tea1, shop1, JOB_SAVED)
    _job(db1, ginger1, shop1, JOB_EXISTS)
    _job(db1, tea1, shop1, JOB_ERROR)
    _job(db1, tea1, shop1, JOB_CLOSED)            # đóng tab: không báo
    assert len(db1.pending_post_reports()) == 3

    assert post_sync.sync(c1, db1) == 0
    assert db1.pending_post_reports() == []
    posts = server.state["posts"]
    assert [(p["status"], p["product_id"], p["shop"]) for p in posts] == [
        ("posted", "tra-hoa-cuc", "555"), ("exists", "tra-gung", "555"), ("failed", "tra-hoa-cuc", "555")]
    assert posts[2]["message"] == "ghi chú"
    assert post_sync.sync(c1, db1) == 0 and len(posts) == 3      # gửi lại không trùng

    # Máy 2 có profile cùng shop: nhận được đánh dấu đã đăng
    shop2 = db2.add_profile(Profile(name="Shop An (máy 2)")).id
    db2.set_profile_shop(shop2, "555", ok=True)
    assert post_sync.sync(c2, db2) == 2
    tea2, ginger2, _ = db2.list_products()
    marks = db2.shop_posts()
    assert marks[(tea2.id, shop2)]["status"] == "posted" and marks[(ginger2.id, shop2)]["status"] == "exists"
    assert "máy khác" in marks[(tea2.id, shop2)]["note"]
    assert post_sync.sync(c2, db2) == 0


def test_reports_kept_while_offline(env):
    _, device = env
    client, db, limits = device("vip", "may1")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    pid = db.add_profile(Profile(name="Shop")).id
    _job(db, tea, pid, JOB_SAVED)
    url = client.base_url
    client.base_url = "http://127.0.0.1:9/v1"
    post_sync.sync(client, db)
    assert len(db.pending_post_reports()) == 1
    client.base_url = url
    post_sync.sync(client, db)
    assert db.pending_post_reports() == []


def test_internal_mode_keeps_no_reports(tmp_path):
    db = Database(tmp_path / "app.db")
    pid = db.add_profile(Profile(name="Shop")).id
    from app_shoppe.products import Product

    product = db.add_product(Product(name="Trà", weight_text="100 g"))
    _job(db, product, pid, JOB_SAVED)
    assert db.pending_post_reports() == []
    db.close()


class FakeContext:
    def __init__(self, cookies):
        self._cookies = cookies

    async def cookies(self, urls=None):
        return self._cookies


def test_poster_stops_when_shop_over_plan():
    reports, steps, seen = [], [], []
    poster = ShopeePoster(report=lambda job, status, msg: reports.append((status, msg)),
                          step_report=lambda job, key, status, detail, hint, shot: steps.append((key, status, detail)))

    def gate(key):
        seen.append(key)
        return "Gói Thường đăng được trên 3 shop"

    payload = PostPayload(job_id=7, name="Trà", description="", images=[], shop_gate=gate)
    ctx = FakeContext([{"name": "SPC_U", "value": "4242"}])
    assert asyncio.run(poster._check_shop(ctx, payload)) is False
    assert seen == ["4242"]
    assert reports == [(JOB_ERROR, "Gói Thường đăng được trên 3 shop")]
    assert steps[0][:2] == ("exists", "Lỗi") and all(s[1] == "Bỏ qua" for s in steps[1:])

    payload.shop_gate = lambda key: ""
    assert asyncio.run(poster._check_shop(ctx, payload)) is True


def test_media_sent_with_shop_key(env, tmp_path):
    _, device = env
    client, db, limits = device("thuong", "may1")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    with pytest.raises(lib.MediaError, match="chưa được khai"):
        lib.fetch_media(client, tea.remote_id, limits, shop="777")
    pid = db.add_profile(Profile(name="Shop")).id
    assert db.any_allowed_shop() == ""
    assert post_sync.check_shop(client, db, pid, "Shop", "777") == ""
    assert db.any_allowed_shop() == "777"
    assert len(lib.fetch_media(client, tea.remote_id, limits, shop="777").images) == 8


def test_poster_passes_shop_key_to_media_loader():
    poster = ShopeePoster(report=lambda *a: None, step_report=lambda *a: None)
    payload = PostPayload(job_id=1, name="Trà", description="", images=[], shop_gate=lambda key: "")
    assert asyncio.run(poster._check_shop(FakeContext([{"name": "SPC_U", "value": "4242"}]), payload)) is True
    assert payload.shop_key == "4242"


def test_shop_check_cached_for_an_hour(env, monkeypatch):
    server, device = env
    client, db, _ = device("vip", "may1")
    pid = db.add_profile(Profile(name="Shop")).id
    calls = []
    server.RequestHandlerClass = type("Counting", (mock_api.Handler,), {
        "shop": lambda self, acc, body: (calls.append(body["key"]), mock_api.Handler.shop(self, acc, body))})
    for _ in range(3):
        assert post_sync.check_shop(client, db, pid, "Shop", "111") == ""
    assert calls == ["111"]
    db.conn.execute("UPDATE profiles SET shop_ok='2020-01-01 00:00:00'")      # quá 1 giờ: hỏi lại
    assert post_sync.check_shop(client, db, pid, "Shop", "111") == ""
    assert calls == ["111", "111"]
    assert post_sync.check_shop(client, db, pid, "Shop", "222") == ""          # profile đổi sang shop khác
    assert calls == ["111", "111", "222"]


def test_switch_account_drops_old_account_data(env):
    _, device = env
    client, db, limits = device("vip", "may1")
    post_sync.use_account(db, "tk2")
    lib.sync(db, lib.fetch_products(client), limits)
    pid = db.add_profile(Profile(name="Shop")).id
    assert post_sync.check_shop(client, db, pid, "Shop", "111") == ""
    _job(db, db.list_products()[0], pid, JOB_SAVED)
    db.set_setting(post_sync.SINCE_KEY, "42")
    post_sync.use_account(db, "tk2")                    # cùng tài khoản: giữ nguyên
    assert len(db.pending_post_reports()) == 1 and db.get_setting(post_sync.SINCE_KEY) == "42"
    post_sync.use_account(db, "tk1")
    assert db.pending_post_reports() == [] and db.get_setting(post_sync.SINCE_KEY) == "0"
    assert db.profile_shop(pid) == ("111", "")
    assert db.get_setting(post_sync.OWNER_KEY) == "tk1"


def test_old_server_404_stops_calls_for_a_while(env):
    """Máy chủ chưa lên bản mới đếm 404 là gọi sai và tự chặn IP: app gặp 404 thì thôi gọi 6 giờ."""
    server, device = env
    client, db, limits = device("vip", "may1")
    lib.sync(db, lib.fetch_products(client), limits)
    pid = db.add_profile(Profile(name="Shop")).id
    calls = []

    def missing(self, *args):
        calls.append(self.path)
        self.fail(404, "NOT_FOUND", "Không có API này.")

    server.RequestHandlerClass = type("OldServer", (mock_api.Handler,), {"shop": missing, "save_posts": missing})
    assert post_sync.check_shop(client, db, pid, "Shop", "111") == ""
    _job(db, db.list_products()[0], pid, JOB_SAVED)
    post_sync.sync(client, db)
    assert post_sync.check_shop(client, db, pid, "Shop", "222") == ""
    post_sync.sync(client, db)
    assert calls == ["/v1/shops"]
    assert len(db.pending_post_reports()) == 1          # giữ lại, gửi khi máy chủ đã lên bản mới
    db.set_setting(post_sync.MISSING_KEY, "0")          # hết 6 giờ
    server.RequestHandlerClass = mock_api.Handler
    post_sync.sync(client, db)
    assert db.pending_post_reports() == []


def test_vip_media_downloaded_through_server(env):
    """Kho VIP: file riêng tư tải qua máy chủ bằng lượt gọi có chữ ký, gói Thường không nhận."""
    _, device = env
    client, db, limits = device("vip", "may-vip")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    media = lib.fetch_media(client, tea.remote_id, limits)
    private = [i for i in media.images + media.videos if i.private]
    assert len(private) == mock_api.VIP_IMAGES + 1
    assert all(i.url.startswith(f"/products/{tea.remote_id}/media/") for i in private)
    with pytest.raises(lib.MediaError, match="tải qua máy chủ"):
        lib.download(private[0], "image")
    path = lib.download(private[0], "image", client=client)
    assert path.suffix == ".jpg" and path.stat().st_size > 0
    video = next(i for i in private if i in media.videos)
    assert lib.download(video, "video", client=client).suffix == ".mp4"

    # Gói Thường không nhận file VIP, gọi thẳng cũng bị từ chối mà không bị đăng xuất
    thuong, _, tlimits = device("thuong", "may-thuong")
    assert not [i for i in lib.fetch_media(thuong, tea.remote_id, tlimits).images if i.private]
    with pytest.raises(lib.MediaError, match="gói VIP") as err:
        lib.download(lib.MediaItem("x", private[1].url, "vip.jpg", True), "image", client=thuong)
    assert thuong.token

    # Link riêng tư phải là đường dẫn trên máy chủ: không gửi token sang nơi khác
    bad = lib.parse_media({"images": [{"id": "z", "url": "https://la.vn/products/a/media/b/file", "private": True}]}, limits)
    assert bad.images == []
