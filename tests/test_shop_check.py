"""Kiểm tra trùng tên trên shop trước khi đăng: chạy thật trên trang mô phỏng "Sản phẩm của tôi"."""

import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

import pytest

from app_shoppe import shop_check
from app_shoppe.db import JOB_EXISTS, STEP_ERROR, STEP_OK, STEP_SKIP
from app_shoppe.shopee_poster import DEFAULT_CONFIG, PostOptions, PostPayload, ShopeePoster, _merge

from test_poster_flow import _launch

FIXTURE = (Path(__file__).parent / "fixtures" / "shopee_product_list.html").read_text(encoding="utf-8")
NAME = "Trà thảo mộc hoa cúc hộp 30 gói x 3g"


def test_norm_and_collect_names():
    assert shop_check.same_name("  Trà  HOA cúc ", "trà hoa cúc")
    # dấu tổ hợp (NFD) và dựng sẵn (NFC) coi là một
    import unicodedata
    assert shop_check.same_name(unicodedata.normalize("NFD", "Trà"), "Trà")
    assert not shop_check.same_name("", "")
    data = {"data": {"products": [{"id": 1, "name": "A", "model": [{"name": "Phân loại"}]},
                                  {"item_name": "B"}], "total": 2, "title": 3}}
    assert sorted(shop_check.collect_names(data)) == ["A", "B", "Phân loại"]


async def _check(tmp_path, shop: list[str], query: str = "", cfg_extra: dict | None = None):
    from playwright.async_api import async_playwright

    cfg = _merge(DEFAULT_CONFIG, {"product_list": {
        "url": "https://banhang.shopee.vn/portal/product/list/all?shop=" + quote(json.dumps(shop)) + query,
        "ready_timeout_sec": 5, "result_wait_sec": 4, "settle_sec": 0.5, **(cfg_extra or {})}})

    async def api(route):
        kw = parse_qs(urlparse(route.request.url).query).get("keyword", [""])[0]
        hits = [{"id": i, "name": n} for i, n in enumerate(shop) if kw.casefold() in n.casefold()]
        await route.fulfill(status=200, content_type="application/json",
                            body=json.dumps({"data": {"products": hits, "total": len(hits)}}))

    async with async_playwright() as p:
        browser = await _launch(p)
        context = await browser.new_context()
        await context.route("**/api/**", api)
        await context.route("**/portal/**", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8",
                                                                 body=FIXTURE))
        await context.route("**/account/**", lambda r: r.fulfill(status=200, content_type="text/html",
                                                                  body="<p>Đăng nhập</p>"))
        res = await shop_check.check_product_on_shop(context, NAME, cfg, tmp_path / "diag", tag="t")
        assert context.pages == []   # tab kiểm tra đã đóng
        await browser.close()
    return res


def test_found_by_api(tmp_path):
    res = asyncio.run(_check(tmp_path, ["Trà thảo mộc hoa cúc hộp 30 gói x 3G", "Trà khác"]))
    assert res.status == shop_check.STATUS_FOUND, res
    assert res.matches == ["Trà thảo mộc hoa cúc hộp 30 gói x 3G"]


def test_absent_when_only_similar_names(tmp_path):
    # Tên dài hơn (chứa tên cần tìm) không tính là trùng; lịch sử tìm kiếm có đúng chữ cũng không tính.
    res = asyncio.run(_check(tmp_path, ["Trà thảo mộc hoa cúc hộp 30 gói x 3g - loại 2"]))
    assert res.status == shop_check.STATUS_ABSENT, res
    assert res.seen == 1


def test_absent_by_empty_text_without_api(tmp_path):
    res = asyncio.run(_check(tmp_path, ["Cà phê"], "&api=0"))
    assert res.status == shop_check.STATUS_ABSENT, res


def test_found_on_page_without_api(tmp_path):
    res = asyncio.run(_check(tmp_path, [NAME], "&api=0"))
    assert res.status == shop_check.STATUS_FOUND, res


def test_unknown_when_no_search_box_saves_debug(tmp_path):
    res = asyncio.run(_check(tmp_path, [], "&nosearch=1"))
    assert res.status == shop_check.STATUS_UNKNOWN
    assert res.debug_file and Path(res.debug_file).exists()
    assert json.loads(Path(res.debug_file).read_text(encoding="utf-8"))["name"] == NAME


def test_unknown_when_results_unreadable(tmp_path):
    # Không có API và trang không báo "Không tìm thấy" -> không chắc -> không đăng
    res = asyncio.run(_check(tmp_path, ["Cà phê"], "&api=0", {"empty_texts": ["(không có)"]}))
    assert res.status == shop_check.STATUS_UNKNOWN


def test_login(tmp_path):
    res = asyncio.run(_check(tmp_path, [], "&login=1"))
    assert res.status == shop_check.STATUS_LOGIN


# ---------------------------------------------------------------- trong luồng đăng
async def _post(tmp_path, shop: list[str], check: bool):
    from playwright.async_api import async_playwright

    cfg = _merge(DEFAULT_CONFIG, {
        "add_product_url": "https://banhang.shopee.vn/portal/product/new", "form_ready_timeout_sec": 2,
        "product_list": {"url": "https://banhang.shopee.vn/portal/product/list/all?api=0&shop="
                                + quote(json.dumps(shop)), "ready_timeout_sec": 5, "result_wait_sec": 4,
                         "settle_sec": 0.5}})
    payload = PostPayload(job_id=5, name=NAME, description="x", images=[])
    reports, steps, opened = [], {}, []
    poster = ShopeePoster(lambda j, s, n: reports.append((s, n)),
                          lambda job, key, status, detail, hint, shot: steps.__setitem__(key, (status, detail)))

    async def page(route):
        opened.append(unquote(route.request.url))
        body = FIXTURE if "/list/" in route.request.url else "<p>form</p>"
        await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

    async with async_playwright() as p:
        browser = await _launch(p)
        context = await browser.new_context()
        await context.route("**/portal/**", page)
        await poster.run_job(context, 1, payload, cfg, PostOptions(check_existing=check, poll_sec=0.2))
        await browser.close()
    return reports, steps, opened


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))


def test_poster_skips_product_already_on_shop(tmp_path):
    reports, steps, opened = asyncio.run(_post(tmp_path, [NAME], check=True))
    assert reports[-1][0] == JOB_EXISTS
    assert steps["exists"][0] == STEP_OK and NAME in steps["exists"][1]
    assert steps["open"][0] == STEP_SKIP and steps["save"][0] == STEP_SKIP
    assert not any("/product/new" in u for u in opened)   # không mở trang thêm sản phẩm


def test_poster_continues_when_absent(tmp_path):
    reports, steps, opened = asyncio.run(_post(tmp_path, ["Cà phê"], check=True))
    assert steps["exists"][0] == STEP_OK and "Chưa có" in steps["exists"][1]
    assert any("/product/new" in u for u in opened)       # đã sang bước đăng
    assert steps["form"][0] == STEP_ERROR                  # (trang giả không có form - dừng ở đây)


def test_poster_check_off(tmp_path):
    reports, steps, opened = asyncio.run(_post(tmp_path, [NAME], check=False))
    assert steps["exists"][0] == STEP_SKIP
    assert not any("/list/" in u for u in opened)
