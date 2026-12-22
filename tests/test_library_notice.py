"""Câu báo kho có thay đổi (library.change_notice)."""

from app_shoppe import library
from app_shoppe.account import parse_library
from app_shoppe.db import Database
from app_shoppe.products import Product


def test_change_notice(tmp_path):
    db = Database(tmp_path / "app.db")
    try:
        assert parse_library({"version": "abc", "count": 3}) == {"version": "abc", "count": 3}
        assert parse_library({"version": "", "count": 3}) is None and parse_library(None) is None
        assert library.change_notice(db, None) == ""                             # máy chủ cũ: không báo
        assert library.change_notice(db, {"version": "v1", "count": 2}) == "Kho có 2 sản phẩm mới."
        db.set_setting(library.SEEN_KEY, "v1")
        assert library.change_notice(db, {"version": "v1", "count": 2}) == ""
        assert "vừa được cập nhật" in library.change_notice(db, {"version": "v2", "count": 0})
        db.set_setting(library.LATER_KEY, "v2")
        assert library.change_notice(db, {"version": "v2", "count": 0}) == ""
    finally:
        db.close()


def test_first_check_after_update_counts_existing_products(tmp_path):
    """Máy đã đồng bộ kho trước khi lên bản này: số sản phẩm khớp thì không báo."""
    db = Database(tmp_path / "app.db")
    try:
        db.add_product(Product(name="Trà", remote_id="tra"))
        db.add_product(Product(name="Riêng"))
        assert library.change_notice(db, {"version": "v1", "count": 1}) == ""
        assert db.get_setting(library.SEEN_KEY) == "v1"
    finally:
        db.close()
