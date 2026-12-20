"""Chạy thật ShopeePoster trên trang mô phỏng form 2 bước của Shopee (Chrome headless).

Bỏ qua nếu máy không có trình duyệt cho Playwright.
"""

import asyncio
import shutil
from pathlib import Path

import pytest

from app_shoppe.db import JOB_SAVED, STEP_OK, STEP_SKIP, STEP_WAIT, STEP_WARN
from app_shoppe.shopee_poster import DEFAULT_CONFIG, PostOptions, PostPayload, ShopeePoster, _merge

FIXTURE = Path(__file__).parent / "fixtures" / "shopee_form_2step.html"
FORM_URL = "https://banhang.shopee.vn/portal/product/new"


async def _launch(p):
    tries = [{}, {"channel": "chrome"}, {"channel": "msedge"}]
    exe = shutil.which("google-chrome") or shutil.which("chromium")
    if exe:
        tries.append({"executable_path": exe})
    for kw in tries:
        try:
            return await p.chromium.launch(headless=True, **kw)
        except Exception:  # noqa: BLE001
            continue
    pytest.skip("Không có trình duyệt cho Playwright")


async def _run_flow(tmp_path, query: str, auto_save: bool, user_saves: bool, plan=None, extra=None,
                    brand: str = "", attributes: dict | None = None, cert: tuple | None = None,
                    video: str = "", video_folder: str = "", category: str = "", learned: list | None = None,
                    loader=None):
    from playwright.async_api import async_playwright

    html = FIXTURE.read_text(encoding="utf-8")
    images = []
    for i in range(1, 3):
        img = tmp_path / f"{i}.png"
        img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 64)
        images.append(str(img))

    cfg = _merge(DEFAULT_CONFIG, {"add_product_url": FORM_URL + query, "next_wait_sec": 20,
                                  "step2_timeout_sec": 10})
    payload = PostPayload(job_id=1, name="Trà thảo mộc hoa cúc hộp 30 gói x 3g",
                          description="Trà hoa cúc thơm dịu.\nThành phần: Hoa cúc, cỏ ngọt",
                          images=images, price=125000, stock=50, weight_g=120, dims=(10, 15, 5), sku="TRA-01")
    payload.attributes = dict(attributes or {})
    payload.category = category
    payload.video, payload.video_folder = video, video_folder or (str(Path(video).parent) if video else "")
    if cert is not None:
        payload.cert_number, payload.cert_files = cert[0], list(cert[1])
    if plan is not None:
        payload.images, payload.image_plan = [], plan
    if loader is not None:
        payload.images, payload.media_loader = [], loader
    reports, steps, history = [], {}, []

    def on_step(job, key, status, detail, hint, shot):
        steps[key] = (status, detail)
        history.append((key, status, detail))

    poster = ShopeePoster(lambda j, s, n: reports.append((s, n)), on_step,
                          learn=lambda j, k, v: learned.append((k, v)) if learned is not None else None)
    opts = PostOptions(auto_save=auto_save, wait_fields_minutes=0.5, watch_minutes=0.5, poll_sec=0.3, brand=brand)

    async with async_playwright() as p:
        browser = await _launch(p)
        context = await browser.new_context()
        await context.route("https://banhang.shopee.vn/**", lambda route: route.fulfill(
            status=200, content_type="text/html; charset=utf-8", body=html))
        task = asyncio.create_task(poster.run_job(context, 1, payload, cfg, opts))
        saved = page = None
        for _ in range(300):
            await asyncio.sleep(0.2)
            page = poster._pages.get(1) or page
            if user_saves and page and steps.get("save", ("",))[0] == STEP_WAIT:
                await page.click("#save")  # người dùng tự bấm Lưu
                user_saves = False
            if page and not page.is_closed():
                try:  # trang có thể đang chuyển (bấm Lưu) đúng lúc đọc
                    saved = await page.evaluate("window.savedData || null") or saved
                    if extra is not None:
                        extra["cat_opened"] = await page.evaluate("window.catOpened || 0")
                    if extra is not None:
                        extra["uploaded"] = await page.evaluate("window.uploadedNames || []") or extra.get("uploaded")
                except Exception:  # noqa: BLE001
                    pass
            if task.done():
                break
        await task
        await browser.close()
    return reports, steps, history, saved


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))


def test_two_step_form_manual_save(tmp_path):
    reports, steps, history, saved = asyncio.run(_run_flow(tmp_path, "", auto_save=True, user_saves=True))
    assert steps["next"][0] == STEP_OK, steps["next"]
    for key in ("images", "name", "description", "price", "stock", "weight", "dimensions", "sku", "category"):
        assert steps[key][0] == STEP_OK, (key, steps[key])
    assert "Trà thảo mộc" in steps["category"][1]
    # Thương hiệu, Xuất xứ còn trống -> app không tự bấm Lưu, chờ người dùng.
    waits = [d for k, s, d in history if k == "attributes" and s == STEP_WAIT]
    assert waits and "Thương hiệu" in waits[0] and "Xuất xứ" in waits[0] and "Thành phần" not in waits[0]
    assert any(k == "save" and s == STEP_WAIT and "thuộc tính" in d for k, s, d in history)
    assert steps["attributes"][0] == STEP_OK and steps["save"][0] == STEP_OK
    saved.pop("attrs")
    assert saved.pop("category") == "Thực phẩm và đồ uống > Đồ uống > Trà thảo mộc"
    assert saved.pop("cert") is None
    assert saved.pop("video") == ""
    assert any(k == "video" and s == STEP_SKIP for k, s, d in history)
    assert any(k == "certificate" and s == STEP_SKIP for k, s, d in history)
    assert saved == {"name": "Trà thảo mộc hoa cúc hộp 30 gói x 3g",
                     "description": "Trà hoa cúc thơm dịu.\nThành phần: Hoa cúc, cỏ ngọt",
                     "price": "125000", "stock": "50", "weight": "120", "w": "10", "l": "15", "h": "5",
                     "sku": "TRA-01", "brand": ""}
    assert any(k == "brand" and s == STEP_SKIP for k, s, d in history)
    assert reports[-1][0] == JOB_SAVED


def test_two_step_form_cover_fallback_and_auto_save(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_auto_cover=1&no_required_attrs=1", auto_save=True, user_saves=False))
    assert "ảnh bìa" in steps["images"][1].lower()
    assert steps["attributes"][0] == STEP_OK
    assert saved and saved["price"] == "125000"
    assert reports[-1][0] == JOB_SAVED
    assert any(k == "save" and "Đã bấm Lưu" in d for k, s, d in history)  # app tự bấm Lưu


def _make_plan(tmp_path):
    from PIL import Image

    from app_shoppe import images as imgs

    (tmp_path / "dd").mkdir()
    (tmp_path / "sp").mkdir()
    for i in range(2):
        Image.new("RGB", (1000, 1300), (200, 30 * i, 40)).save(tmp_path / "dd" / f"dai_dien_{i}.jpg")
    for i in range(11):
        Image.effect_noise((2400, 1800), 90).convert("RGB").save(tmp_path / "sp" / f"anh_{i}.jpg", quality=100)
    frame = Image.new("RGBA", (1000, 1000), (0, 0, 0, 0))
    for x in range(1000):
        for y in range(40):
            frame.putpixel((x, y), (238, 77, 45, 255))
    frame.save(tmp_path / "khung.png")
    return imgs.pick_images(str(tmp_path / "dd"), str(tmp_path / "sp"), frame=str(tmp_path / "khung.png"))


def test_nine_images_prepared_and_uploaded(tmp_path):
    from app_shoppe import images as imgs

    plan = _make_plan(tmp_path)
    extra = {}
    reports, steps, history, saved = asyncio.run(_run_flow(
        tmp_path, "?no_required_attrs=1&upload_ms=300", auto_save=True, user_saves=False, plan=plan, extra=extra))
    assert steps["prepare"][0] == STEP_OK, steps["prepare"]
    assert "khung.png" in steps["prepare"][1] and Path(plan.cover).name in steps["prepare"][1]
    assert steps["images"][0] == STEP_OK and "có 9 ảnh" in steps["images"][1], steps["images"]
    names = [u.split(":")[0] for u in extra["uploaded"]]
    sizes = [int(u.split(":")[1]) for u in extra["uploaded"]]
    assert names == ["01_dai_dien.jpg"] + [f"{i:02d}.jpg" for i in range(2, 10)]
    assert max(sizes) <= imgs.MAX_BYTES
    assert reports[-1][0] == JOB_SAVED  # đủ 9 ảnh, không còn vấn đề -> tự bấm Lưu


def test_missing_images_blocks_auto_save(tmp_path):
    from app_shoppe.db import STEP_ERROR

    plan = _make_plan(tmp_path)
    reports, steps, history, saved = asyncio.run(_run_flow(
        tmp_path, "?no_required_attrs=1&upload_ms=300&max_images=7", auto_save=True, user_saves=True, plan=plan))
    assert steps["images"][0] == STEP_ERROR and "7/9" in steps["images"][1], steps["images"]
    # Thiếu ảnh -> app không tự bấm Lưu, chờ người dùng xử lý.
    assert any(k == "save" and s == STEP_WAIT for k, s, d in history)
    assert not any(k == "save" and "Đã bấm Lưu" in d for k, s, d in history)


def test_brand_from_suggestion_chip(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "", auto_save=True, user_saves=True, brand="trà  mộc tâm"))
    assert steps["brand"][0] == STEP_OK and "gợi ý" in steps["brand"][1], steps["brand"]
    waits = [d for k, s, d in history if k == "attributes" and s == STEP_WAIT]
    assert waits and "Xuất xứ" in waits[0] and "Thương hiệu" not in waits[0]
    assert saved["brand"] == "Trà Mộc Tâm"


def test_brand_by_search_when_no_chip(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_brand_chips=1", auto_save=True, user_saves=True, brand="Trà Mộc Tâm"))
    assert steps["brand"][0] == STEP_OK and "danh sách" in steps["brand"][1], steps["brand"]
    assert saved["brand"] == "Trà Mộc Tâm"


def test_brand_not_in_list_warns(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1", auto_save=True, user_saves=True, brand="Thương Hiệu Lạ"))
    assert steps["brand"][0] == STEP_WARN and "Không thấy" in steps["brand"][1], steps["brand"]
    # Có cảnh báo -> app không tự bấm Lưu, người dùng tự bấm.
    assert not any(k == "save" and "Đã bấm Lưu" in d for k, s, d in history)
    assert saved["brand"] == ""


def test_all_detail_attributes(tmp_path):
    attributes = {
        "Thương hiệu": "Trà Mộc Tâm",
        "Xuất xứ": "Viet Nam",                       # gõ thiếu dấu vẫn chọn đúng "Việt Nam"
        "Hạn sử dụng": "18 tháng",                   # không có trong danh sách -> thêm mới
        "Tên tổ chức chịu trách nhiệm sản xuất": "Công ty TNHH Mộc Tâm",
        "Địa chỉ tổ chức chịu trách nhiệm sản xuất": "Số 1 đường ABC, TP. Hồ Chí Minh",
    }
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "", auto_save=True, user_saves=False, attributes=attributes))
    for key in ("brand", "origin", "shelf_life", "maker_name", "maker_address"):
        assert steps[key][0] == STEP_OK, (key, steps[key])
    assert "gợi ý" in steps["origin"][1]
    assert "thêm giá trị mới" in steps["shelf_life"][1]
    assert steps["attributes"][0] == STEP_OK  # đủ ô bắt buộc -> app tự bấm Lưu
    assert reports[-1][0] == JOB_SAVED
    a = saved["attrs"]
    assert a["Thương hiệu"] == ["Trà Mộc Tâm"] and a["Xuất xứ"] == ["Việt Nam"]
    assert a["Hạn sử dụng"] == ["18 tháng"]
    assert a["Tên tổ chức chịu trách nhiệm sản xuất"] == ["Công ty TNHH Mộc Tâm"]
    assert a["Địa chỉ tổ chức chịu trách nhiệm sản xuất"] == ["Số 1 đường ABC, TP. Hồ Chí Minh"]


def test_detail_attribute_from_list_and_brand_fallback(tmp_path):
    # Sản phẩm không có thương hiệu riêng -> dùng thương hiệu chung; Hạn sử dụng có sẵn trong danh sách.
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_brand_chips=1", auto_save=False, user_saves=True, brand="Trà Mộc Tâm",
                  attributes={"Hạn sử dụng": "24 tháng", "Xuất xứ": ""}))
    assert steps["brand"][0] == STEP_OK and "danh sách" in steps["brand"][1]
    assert steps["shelf_life"][0] == STEP_OK and "danh sách" in steps["shelf_life"][1], steps["shelf_life"]
    assert steps["origin"][0] == STEP_SKIP
    assert saved["attrs"]["Hạn sử dụng"] == ["24 tháng"] and saved["attrs"]["Xuất xứ"] == []


def test_add_new_value_needs_real_key_press(tmp_path):
    # Như Shopee thật: nút ✓ chỉ sáng khi có phím gõ; app gõ giá trị từ phần mềm rồi bấm ✓.
    attributes = {"Tên tổ chức chịu trách nhiệm sản xuất": "Công ty TNHH Mộc Tâm",
                  "Địa chỉ tổ chức chịu trách nhiệm sản xuất": "Số 1 đường ABC, TP. Hồ Chí Minh",
                  "Hạn sử dụng": "18 tháng"}
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?confirm_needs_key=1", auto_save=False, user_saves=True, attributes=attributes))
    for key in ("maker_name", "maker_address", "shelf_life"):
        assert steps[key][0] == STEP_OK and "thêm giá trị mới" in steps[key][1], (key, steps[key])
    a = saved["attrs"]
    assert a["Tên tổ chức chịu trách nhiệm sản xuất"] == ["Công ty TNHH Mộc Tâm"]
    assert a["Địa chỉ tổ chức chịu trách nhiệm sản xuất"] == ["Số 1 đường ABC, TP. Hồ Chí Minh"]
    assert a["Hạn sử dụng"] == ["18 tháng"]


def _cert_files(tmp_path, names=("hoa_don.pdf", "giay_phep.jpg")):
    out = []
    for n in names:
        f = tmp_path / n
        f.write_bytes(b"%PDF-1.4 test" if n.endswith(".pdf") else b"\xff\xd8\xff\xe0 test")
        out.append(str(f))
    return out


def test_certificate_popup_filled_and_confirmed(tmp_path):
    files = _cert_files(tmp_path)
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1&confirm_needs_key=1", auto_save=True, user_saves=False,
                  cert=("HD-0012345", files)))
    assert steps["certificate"][0] == STEP_OK, steps["certificate"]
    assert "HD-0012345" in steps["certificate"][1] and "2 tệp" in steps["certificate"][1]
    assert "vĩnh viễn" in steps["certificate"][1]
    assert saved["cert"] == {"number": "HD-0012345", "files": 2, "names": ["hoa_don.pdf", "giay_phep.jpg"],
                             "forever": True}
    assert reports[-1][0] == JOB_SAVED  # đủ chứng từ -> app tự bấm Lưu


def test_certificate_waits_for_green_upload_bar(tmp_path):
    # Bộ đếm (n/3) tăng ngay nhưng thanh xanh chạy 6 giây: app phải chờ thanh xanh mất rồi mới Xác nhận.
    files = _cert_files(tmp_path, ("a.pdf", "b.jpg", "c.png"))
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1&cert_upload_ms=6000", auto_save=True, user_saves=False,
                  cert=("HD-9", files)))
    assert steps["certificate"][0] == STEP_OK, steps["certificate"]
    assert "3 tệp đã tải xong" in steps["certificate"][1]
    assert saved["cert"]["files"] == 3
    assert reports[-1][0] == JOB_SAVED


def test_certificate_missing_files_not_opened(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1", auto_save=True, user_saves=True,
                  cert=("HD-1", [str(tmp_path / "khong_co.pdf")])))
    assert steps["certificate"][0] == STEP_WARN and "thiếu" in steps["certificate"][1].lower()
    assert not any(k == "save" and "Đã bấm Lưu" in d for k, s, d in history)  # không tự Lưu
    assert saved["cert"] is None


def test_certificate_absent_for_category(tmp_path):
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_cert=1&no_required_attrs=1", auto_save=True, user_saves=False,
                  cert=("HD-1", _cert_files(tmp_path, ("a.png",)))))
    assert steps["certificate"][0] == STEP_SKIP and "không có mục" in steps["certificate"][1]
    assert reports[-1][0] == JOB_SAVED


def test_video_uploaded_and_waits_for_bar(tmp_path):
    from tests.test_products import make_mp4

    video = make_mp4(tmp_path / "clip_2.mp4", seconds=20)
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1&video_upload_ms=5000", auto_save=True, user_saves=False,
                  video=str(video)))
    assert steps["video"][0] == STEP_OK and "clip_2.mp4" in steps["video"][1], steps["video"]
    assert saved["video"] == "clip_2.mp4"
    assert reports[-1][0] == JOB_SAVED


def test_video_error_warns_and_no_auto_save(tmp_path):
    from tests.test_products import make_mp4

    video = make_mp4(tmp_path / "clip.mp4", seconds=20)
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1&video_error=1&video_upload_ms=1500", auto_save=True,
                  user_saves=True, video=str(video)))
    assert steps["video"][0] == STEP_WARN and "thất bại" in steps["video"][1], steps["video"]
    assert not any(k == "save" and "Đã bấm Lưu" in d for k, s, d in history)


# ------------------------------------------------------------------ ngành hàng
def _cat_run(tmp_path, category, query="?no_required_attrs=1", auto_save=True, user_saves=False):
    learned, extra = [], {}
    reports, steps, history, saved = asyncio.run(_run_flow(
        tmp_path, query, auto_save=auto_save, user_saves=user_saves, category=category, learned=learned, extra=extra))
    return reports, steps, history, saved, learned, extra


def test_category_picked_level_by_level(tmp_path):
    path = "Thực phẩm và đồ uống > Đồ uống > Trà"     # Shopee gợi ý "Trà thảo mộc" -> app đổi sang "Trà"
    reports, steps, history, saved, learned, extra = _cat_run(tmp_path, path)
    assert steps["category"][0] == STEP_OK and "chọn từng cấp" in steps["category"][1], steps["category"]
    assert saved["category"] == path
    assert saved["price"] == "125000" and saved["w"] == "10"     # các ô sau vẫn được điền
    assert reports[-1][0] == JOB_SAVED                            # chọn được -> vẫn tự bấm Lưu
    assert learned == [("category", path)]


def test_category_leaf_only_uses_search(tmp_path):
    reports, steps, history, saved, learned, extra = _cat_run(tmp_path, "cà phê")
    assert steps["category"][0] == STEP_OK and "tìm theo tên" in steps["category"][1], steps["category"]
    assert saved["category"] == "Thực phẩm và đồ uống > Đồ uống > Cà phê"


def test_category_already_right_does_not_open_picker(tmp_path):
    reports, steps, history, saved, learned, extra = _cat_run(tmp_path, "Đồ uống > Trà thảo mộc")
    assert steps["category"][0] == STEP_OK and "Đã đúng" in steps["category"][1], steps["category"]
    assert extra.get("cat_opened") == 0


def test_category_not_found_falls_back_to_user(tmp_path, monkeypatch):
    reports, steps, history, saved, learned, extra = _cat_run(
        tmp_path, "Thực phẩm và đồ uống > Đồ uống > Sữa hạt", user_saves=True)
    assert steps["category"][0] == STEP_WARN, steps["category"]
    assert "Không tìm thấy" in steps["category"][1] and "Trà thảo mộc" in steps["category"][1]
    # không tự bấm Lưu khi chưa chọn được ngành hàng; người dùng bấm Lưu -> app nhớ ngành hàng lúc lưu
    assert any(k == "save" and s == STEP_WAIT and "không tự bấm" in d for k, s, d in history)
    assert saved["category"] == "Thực phẩm và đồ uống > Đồ uống > Trà thảo mộc"
    assert learned == [("category", "Thực phẩm và đồ uống > Đồ uống > Trà thảo mộc")]
    dumps = list((tmp_path / "data" / "diagnostics").glob("nganh_hang_luot1_*.html"))
    assert dumps and "Chỉnh sửa Ngành hàng" in dumps[0].read_text(encoding="utf-8")


def test_category_picker_missing(tmp_path):
    reports, steps, history, saved, learned, extra = _cat_run(
        tmp_path, "Thực phẩm và đồ uống > Đồ uống > Trà", query="?no_required_attrs=1&cat_no_modal=1",
        user_saves=True)
    assert steps["category"][0] == STEP_WARN and "không thấy bảng chọn" in steps["category"][1]
    assert reports[-1][0] == JOB_SAVED


def test_learns_shopee_suggestion_when_product_has_no_category(tmp_path):
    reports, steps, history, saved, learned, extra = _cat_run(tmp_path, "")
    assert learned == [("category", "Thực phẩm và đồ uống > Đồ uống > Trà thảo mộc")]
    assert "nhớ" in [d for k, s, d in history if k == "category"][0]


def test_library_media_loaded_during_post(tmp_path):
    """Sản phẩm từ kho: ảnh + video tải về ở bước chuẩn bị rồi đăng như bình thường."""
    from PIL import Image

    from app_shoppe.images import ImagePlan
    from app_shoppe.library import CloudMedia

    files = []
    for i in range(9):
        f = tmp_path / f"kho{i}.jpg"
        Image.new("RGB", (900, 900), (20 * i, 100, 150)).save(f)
        files.append(str(f))

    def loader(progress, cancelled):
        progress("Đang tải ảnh từ kho (5/9)")
        assert not cancelled()
        return CloudMedia(ImagePlan(files[0], files[1:], from_library=True), video_note="Video trong kho bị lỗi")

    extra = {}
    reports, steps, history, saved = asyncio.run(
        _run_flow(tmp_path, "?no_required_attrs=1", auto_save=False, user_saves=True, loader=loader, extra=extra))
    assert ("prepare", "Đang làm", "Đang tải ảnh từ kho (5/9)") in history
    assert steps["prepare"][0] == STEP_OK and "Ảnh từ kho" in steps["prepare"][1]
    assert steps["images"][0] == STEP_OK, steps["images"]
    assert any(k == "video" and s == STEP_WARN and "bị lỗi" in d for k, s, d in history)
    assert reports[-1][0] == JOB_SAVED


def test_library_media_error_stops_post(tmp_path):
    from app_shoppe.db import JOB_ERROR, STEP_ERROR
    from app_shoppe.library import MediaError

    def loader(progress, cancelled):
        raise MediaError("anh1.jpg chưa chia sẻ công khai")

    reports, steps, _, saved = asyncio.run(
        _run_flow(tmp_path, "", auto_save=True, user_saves=False, loader=loader))
    assert steps["prepare"] == (STEP_ERROR, "anh1.jpg chưa chia sẻ công khai") and saved is None
    assert reports[-1][0] == JOB_ERROR
