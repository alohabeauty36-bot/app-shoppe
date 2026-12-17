import json

import pytest

from app_shoppe import learn
from app_shoppe.shopee_poster import DEFAULT_CONFIG


def _rec(**tags):
    return {"format": learn.FORMAT, "version": 1, "start_url": "https://banhang.shopee.vn/portal/product/new?x=1",
            "exported_at": "2026-12-17T00:00:00Z", "steps": [{"type": "focus"}], "tags": tags}


def d(label="", selector="", stable=False, **kw):
    return {"label": label, "selector": selector, "stable": stable,
            "url": "https://banhang.shopee.vn/portal/product/new", **kw}


def test_apply_full_recording():
    rec = _rec(
        name=d("Tên hàng hóa", 'input[placeholder="Nhập tên"]', True),
        description=d("Mô tả sản phẩm", "div > textarea", False),
        price=d("Giá bán lẻ", "#price", True),
        stock=d("Kho hàng"), weight=d("Cân nặng"),
        dim_rong=d("Kích cỡ", "#r", True, group_index=0), dim_dai=d("Kích cỡ", "#d", True, group_index=1),
        dim_cao=d("Kích cỡ", "#c", True, group_index=2),
        images=d("Hình ảnh sản phẩm", 'input[type="file"][accept="image/*"]', True),
        save_show=d(text="Lưu & Hiển thị mới"),
        category=d("Ngành hàng", "#cat", True, text="Chọn ngành hàng"),
    )
    cfg, learned, missing = learn.apply_recording(rec, DEFAULT_CONFIG)
    f = cfg["fields"]
    assert f["name"]["labels"][0] == "Tên hàng hóa" and "Tên sản phẩm" in f["name"]["labels"]
    assert f["name"]["selector"] == 'input[placeholder="Nhập tên"]'
    # selector không ổn định -> giữ selector mặc định
    assert f["description"]["selector"] == DEFAULT_CONFIG["fields"]["description"]["selector"]
    assert f["price"]["selector"] == "#price"
    assert f["dimensions"]["selectors"] == {"rong": "#r", "dai": "#d", "cao": "#c"}
    assert cfg["images"]["selector"].startswith('input[type="file"]')
    assert cfg["save_buttons"]["show"][0] == "Lưu & Hiển thị mới"
    assert cfg["add_product_url"] == "https://banhang.shopee.vn/portal/product/new"
    assert cfg["category"]["selector"] == "#cat"
    assert missing == []
    # không sửa cấu hình gốc
    assert DEFAULT_CONFIG["fields"]["name"]["selector"] == '[data-product-edit-field-unique-id="name"] input'


def test_apply_partial_recording_reports_missing():
    rec = _rec(name=d("Tên sản phẩm"), dim_dai=d("Kích thước", "x", False, group_index=1))
    cfg, learned, missing = learn.apply_recording(rec, DEFAULT_CONFIG)
    assert cfg["fields"]["name"]["labels"].count("Tên sản phẩm") == 1
    assert "Giá" in missing and "Ảnh sản phẩm" in missing and "Kích thước - rong" in missing


def test_learn_from_file(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    path = tmp_path / "rec.json"
    path.write_text(json.dumps(_rec(price=d("Giá", "#p", True))), encoding="utf-8")
    learned, missing, backup = learn.learn_from_file(path)
    assert backup.exists()
    saved = json.loads((tmp_path / "data" / "shopee_form.json").read_text(encoding="utf-8"))
    assert saved["fields"]["price"]["selector"] == "#p"
    assert any("Giá" in line for line in learned)


def test_reject_other_files(tmp_path):
    p = tmp_path / "x.json"
    p.write_text('{"a": 1}', encoding="utf-8")
    with pytest.raises(learn.RecordingError):
        learn.load_recording(p)
    p.write_text("not json", encoding="utf-8")
    with pytest.raises(learn.RecordingError):
        learn.load_recording(p)


def test_extension_files_present():
    ext = learn.extension_dir()
    manifest = json.loads((ext / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    for f in ("content.js", "background.js", "popup.html", "popup.js", "icons/icon48.png"):
        assert (ext / f).exists(), f
