"""Nội dung khác nhau cho từng shop: mẫu {a|b}, đảo dòng gạch đầu dòng, giá chênh."""

import random

import pytest

from app_shoppe import variants as v
from app_shoppe.products import NAME_MAX, Product, validate

NAME = "{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|{30|ba mươi} túi lọc}"


def test_parse_count_lengths():
    si = v.info(NAME)
    assert si.count == 2 * 3 and not si.error
    assert si.min_len == len("Trà Mộc Tâm 30 túi lọc") == len(si.shortest)
    assert si.longest == "Trà thảo mộc Mộc Tâm ba mươi túi lọc" and si.max_len == len(si.longest)
    assert v.info("Trà Mộc Tâm").count == 1
    assert v.info("Trà {đặc biệt} Mộc Tâm").count == 1          # {abc} không có | : giữ nguyên
    assert v.render("Trà {đặc biệt}", random.Random(1)) == "Trà {đặc biệt}"
    assert v.info("Trà {a|b").error and v.info("Trà a|b}").error
    assert v.render("Trà {a|b", random.Random(1)) == "Trà {a|b"  # mẫu lỗi: giữ nguyên văn
    assert v.has_spin(NAME) and not v.has_spin("Trà {x}") and not v.has_spin("")


def test_render_covers_all_and_plain():
    seen = {v.render(NAME, random.Random(i)) for i in range(300)}
    assert len(seen) == 6
    assert v.plain(NAME) == "Trà Mộc Tâm hộp 30 gói"


def test_same_shop_same_text_other_shops_differ():
    var = v.Variation()
    a = v.name_for(NAME, 7, 1, var)
    assert a == v.name_for(NAME, 7, 1, var)                  # đăng lại cùng shop: cùng tên
    names = {v.name_for(NAME, 7, shop, var) for shop in range(1, 40)}
    assert len(names) == 6
    assert v.name_for(NAME, 7, 1, v.Variation(spin=False)) == "Trà Mộc Tâm hộp 30 gói"
    assert v.name_for("  Trà  {a|b}  ", 1, 1, var) in ("Trà a", "Trà b")   # gom khoảng trắng


def test_shuffle_bullets():
    text = "Giới thiệu\n- một\n- hai\n- ba\n- bốn\nKết\n1. bước 1\n2. bước 2\n3. bước 3\n• x\n• y"
    outs = {v.shuffle_bullets(text, random.Random(i)) for i in range(60)}
    assert len(outs) > 1
    for out in outs:
        lines = out.split("\n")
        assert lines[0] == "Giới thiệu" and lines[5] == "Kết"
        assert sorted(lines[1:5]) == sorted(["- một", "- hai", "- ba", "- bốn"])
        assert lines[6:9] == ["1. bước 1", "2. bước 2", "3. bước 3"]   # đánh số: giữ nguyên
        assert lines[9:] == ["• x", "• y"]                               # < 3 dòng: giữ nguyên
    desc = v.description_for(text, 1, 2, v.Variation(shuffle_bullets=False))
    assert desc == text


def test_vary_price():
    rng = random.Random(3)
    prices = [v.vary_price(125000, 5, 1000, rng) for _ in range(200)]
    assert all(119000 <= p <= 131000 and p % 1000 == 0 for p in prices)
    assert len(set(prices)) > 3
    assert v.vary_price(125000, 0, 1000, rng) == 125000
    assert v.vary_price(None, 5, 1000, rng) is None
    assert v.vary_price(300, 20, 1000, rng) == 1000                 # không thấp hơn 1 bước làm tròn
    var = v.Variation(price_pct=5)
    assert v.price_for(125000, 1, 2, var) == v.price_for(125000, 1, 2, var)


def test_variation_dict_roundtrip():
    var = v.Variation(spin=False, shuffle_bullets=True, price_pct=2.5, price_round=500)
    assert v.Variation.from_dict(var.to_dict()) == var
    assert v.Variation.from_dict({"spin": False, "la": 1}).spin is False
    assert v.Variation.from_dict(None) == v.Variation()


@pytest.mark.parametrize("name, level, text", [
    ("{Trà|Trà} " + "x" * (NAME_MAX - 3), "error", "Cách viết dài nhất"),
    ("{Trà ABC|T} hộp", "warn", "Cách viết ngắn nhất"),
    ("Trà {a|b hộp 30 gói", "error", "Thiếu dấu }"),
])
def test_validate_uses_all_variants(name, level, text):
    issues = [i for i in validate(Product(name=name, description="Mô tả")) if i.field == "name"]
    assert issues and issues[0].level == level and text in issues[0].message, issues


def test_validate_description_variants():
    p = Product(name="Trà thảo mộc Mộc Tâm hộp 30 gói", description="{" + "a" * 2990 + "|b} {x|" + "y" * 20 + "}")
    issues = [i for i in validate(p) if i.field == "description"]
    assert issues and "Cách viết dài nhất của mô tả" in issues[0].message
