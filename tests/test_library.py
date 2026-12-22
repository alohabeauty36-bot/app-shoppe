"""Kho sản phẩm: đồng bộ theo gói, chọn nội dung theo shop, tải ảnh / video."""

import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mock_api  # noqa: E402

from app_shoppe import images as imgs  # noqa: E402
from app_shoppe import library as lib  # noqa: E402
from app_shoppe import variants  # noqa: E402
from app_shoppe.account import STANDARD, UNLIMITED, ApiClient  # noqa: E402
from app_shoppe.db import Database  # noqa: E402
from app_shoppe.products import NameIndex, Product, has_errors, validate  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(lib.time, "sleep", lambda _: None)
    server, url = mock_api.start_background()
    db = Database(tmp_path / "app.db")

    def login(user):
        c = ApiClient(url)
        return c, c.login(user, "demo1234", "may").limits

    yield server, db, login
    db.close()
    server.shutdown()
    server.server_close()


def test_sync_by_plan(env):
    _, db, login = env
    client, limits = login("thuong")
    res = lib.sync(db, lib.fetch_products(client), limits)
    assert (res.added, res.updated, res.removed) == (3, 0, 0)
    tea = db.list_products()[0]
    assert tea.remote_id == "tra-hoa-cuc" and len(tea.contents()) == 1 and tea.product_line == "Trà"
    assert tea.remote_info()["images"] == 8 and tea.remote_info()["videos"] == 2
    assert not has_errors(validate(tea))
    assert "Thành phần: Hoa cúc" in tea.contents()[0][1]
    # lên VIP: cập nhật tại chỗ, không tạo trùng
    client, limits = login("vip")
    res = lib.sync(db, lib.fetch_products(client), limits)
    assert res.added == 0 and res.updated == 3
    tea = db.list_products()[0]
    assert len(tea.contents()) == 4 and tea.remote_info()["images"] == 24 + mock_api.VIP_IMAGES  # cộng ảnh kho VIP
    assert lib.sync(db, lib.fetch_products(client), limits).updated == 0


def test_sync_keeps_local_edits_and_marks_removed(env):
    server, db, login = env
    client, limits = login("vip")
    lib.sync(db, lib.fetch_products(client), limits)
    own = db.add_product(Product(name="Sản phẩm tự nhập", weight_text="1 kg"))
    p = db.list_products()[0]
    p.price, p.category = 88000, "Trà"
    db.update_product(p)
    server.state["products"][0]["price"] = 1
    server.state["products"][0]["contents"][0]["name"] = "Tên đợt mới của trà hoa cúc"
    gone = server.state["products"].pop()
    res = lib.sync(db, lib.fetch_products(client), limits)
    p = db.get_product(p.id)
    assert p.price == 88000 and p.category == "Trà" and p.name == "Tên đợt mới của trà hoa cúc"
    assert res.removed == 1 and any("không còn trong kho" in i.message for i in validate(db.list_products()[2]))
    assert db.get_product(own.id) == own
    assert lib.sync(db, lib.fetch_products(client), limits).removed == 0
    server.state["products"].append(gone)
    lib.sync(db, lib.fetch_products(client), limits)
    assert not has_errors(validate(db.list_products()[2]))


def test_paging_and_bad_rows(env):
    server, db, login = env
    client, limits = login("vip")
    base = server.state["products"][0]
    server.state["products"] = [{**base, "id": f"sp{i}"} for i in range(250)]
    assert len(lib.fetch_products(client)) == 250
    res = lib.sync(db, [{"id": "x"}, {"contents": [{"name": "a"}]}, {"id": "y", "contents": [{"name": "Tên y"}]}],
                   limits)
    assert res.added == 1 and res.skipped == 2


def test_each_shop_gets_its_own_content(env):
    _, db, login = env
    client, limits = login("vip")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    var = variants.Variation()
    names = [variants.product_content(tea, shop, var)[0] for shop in range(1, 5)]
    assert len(set(names)) == 4
    assert names == [variants.product_content(tea, shop, var)[0] for shop in range(1, 5)]
    for shop in range(1, 5):    # tên và mô tả đi cùng một bộ
        name, desc = variants.product_content(tea, shop, variants.Variation(shuffle_bullets=False))
        assert desc.startswith(name)
    off = variants.Variation(spin=False)
    assert {variants.product_content(tea, s, off)[0] for s in range(1, 5)} == {tea.name}
    assert NameIndex([tea]).find(names[1])


def test_prepare_downloads_and_caches(env, tmp_path):
    server, db, login = env
    client, limits = login("thuong")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    seen = []
    media = lib.prepare(client, tea, limits, progress=seen.append, rng=random.Random(1))
    assert len(set(media.plan.sources)) == 9 and media.video.endswith(".mp4") and not media.video_note
    assert "(9/9)" in " ".join(seen)
    out = imgs.prepare_images(media.plan, tmp_path / "out")
    assert len(out.images) == 9 and "Ảnh từ kho" in imgs.describe(out, media.plan)
    # máy chủ ngừng: dùng danh sách và ảnh đã tải
    server.shutdown()
    server.server_close()
    again = lib.prepare(client, tea, limits, with_video=False)
    assert set(again.plan.sources) == set(media.plan.sources)


def test_standard_limits_enforced_by_app_too():
    rows = {k: [{"id": f"{k}{i}", "url": f"https://x.vn/{k}{i}"} for i in range(20)]
            for k in ("covers", "images", "videos")}
    m = lib.parse_media(rows, STANDARD)
    assert (len(m.covers), len(m.images), len(m.videos)) == (1, 8, 2)
    m = lib.parse_media(rows, UNLIMITED)
    assert (len(m.covers), len(m.images), len(m.videos)) == (20, 20, 20)
    assert lib.parse_media({"covers": "x", "images": [None, {"id": 1}]}, UNLIMITED) == lib.MediaSet()


def test_no_media_errors(env):
    server, db, login = env
    client, limits = login("vip")
    lib.sync(db, lib.fetch_products(client), limits)
    tea = db.list_products()[0]
    server.state["products"][0]["images"] = 5
    with pytest.raises(lib.MediaError, match="cần ít nhất 8"):
        lib.prepare(client, tea, limits)
    server.state["products"][0]["covers"] = 0
    with pytest.raises(lib.MediaError, match="ảnh đại diện"):
        lib.prepare(client, tea, limits)
    with pytest.raises(lib.Cancelled):
        server.state["products"][0].update(covers=2, images=20)
        lib.prepare(client, tea, limits, cancelled=lambda: True)


@pytest.mark.parametrize("url,want", [
    ("https://drive.google.com/file/d/1AbC_-9/view?usp=sharing", "id=1AbC_-9"),
    ("https://drive.google.com/open?id=XYZ", "id=XYZ"),
    ("https://drive.google.com/uc?export=download&id=XYZ", "id=XYZ"),
    ("https://drive.google.com/file/d/A1/view?resourcekey=0-k", "resourcekey=0-k")])
def test_drive_links(url, want):
    got = lib.direct_url(url)
    assert got.startswith("https://drive.usercontent.google.com/download?") and want in got


def test_drive_folder_link_rejected():
    with pytest.raises(lib.MediaError, match="thư mục"):
        lib.direct_url("https://drive.google.com/drive/folders/ABC")
    assert lib.direct_url("https://cdn.vn/a.jpg") == "https://cdn.vn/a.jpg"


class FakeHttp:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0

    def get(self, url, **kw):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class Reply:
    def __init__(self, body=b"", status=200, kind="image/jpeg"):
        self.status_code, self.body, self.headers = status, body, {"Content-Type": kind}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, _n):
        yield self.body


def test_download_failures(env):
    import requests

    item = lib.MediaItem("a", "https://drive.google.com/file/d/A/view", "anh.jpg")
    with pytest.raises(lib.MediaError, match="trang web"):
        lib.download(item, "image", session=FakeHttp(Reply(b"<html>", kind="text/html; charset=utf-8")))
    with pytest.raises(lib.MediaError, match="chưa chia sẻ"):
        lib.download(item, "image", session=FakeHttp(Reply(status=403)))
    with pytest.raises(lib.MediaError, match="không phải ảnh"):
        lib.download(item, "image", session=FakeHttp(Reply(b"hello world, not an image")))
    with pytest.raises(lib.MediaError, match="https"):
        lib.download(lib.MediaItem("b", "http://x.vn/a.jpg"), "image", session=FakeHttp())
    assert not list(lib.cache_dir().iterdir())      # không để lại file dở
    jpg = mock_api.make_image("x")
    http = FakeHttp(requests.ConnectionError(), Reply(status=502), Reply(jpg))
    path = lib.download(item, "image", session=http)
    assert path.read_bytes() == jpg and path.suffix == ".jpg" and http.calls == 3
    assert lib.download(item, "image", session=FakeHttp()) == path      # lần sau lấy từ bộ nhớ tạm


def test_prune_cache(env):
    import os

    for i in range(4):
        f = lib.cache_dir() / f"{i}.jpg"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (1000 + i, 1000 + i))
    assert lib.prune_cache(2000) == 2
    assert sorted(p.name for p in lib.cache_dir().iterdir()) == ["2.jpg", "3.jpg"]
