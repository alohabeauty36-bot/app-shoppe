"""Hộp thoại Thêm/Sửa sản phẩm chia mục: chạy Qt không cần màn hình (offscreen)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
Image = pytest.importorskip("PIL.Image")

from app_shoppe.gui.product_editor import FIELD_SECTION, SECTION_INDEX, SECTIONS, ProductDialog  # noqa: E402
from app_shoppe.products import Product, validate  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _folder(tmp_path, name, n):
    d = tmp_path / name
    d.mkdir()
    for i in range(n):
        Image.new("RGB", (40, 30), (i * 20 % 255, 100, 150)).save(d / f"{i:02}.jpg")
    return d


def _good(tmp_path) -> Product:
    return Product(id=7, name="Trà thảo mộc ABC hộp 30 gói x 3g", description="Thơm ngon, dễ uống",
                   ingredients="Hoa cúc", pack_spec="30 gói x 3 gam",
                   cover_folder=str(_folder(tmp_path, "cover", 2)), image_folder=str(_folder(tmp_path, "gal", 9)),
                   weight_text="0,5 kg", size_text="10 x 15 x 5", price=125000, stock=50, sku="TRA-ABC",
                   brand="Trà Mộc Tâm", origin="Việt Nam", shelf_life="1 năm")


def test_every_issue_field_maps_to_a_section(tmp_path):
    keys = {s.key for s in SECTIONS}
    bad = Product(name="abc", image_folder=str(tmp_path / "khong_co"), weight_text="xyz", size_text="10x",
                  origin="x" * 90)
    issues = validate(bad)
    assert issues
    for i in issues:
        assert FIELD_SECTION.get(i.field) in keys, i


def test_edit_roundtrip_keeps_all_fields(app, tmp_path):
    p = _good(tmp_path)
    dlg = ProductDialog(None, p)
    assert dlg.current_section() == "basic"
    assert [b.status.text() for b in dlg.nav_buttons] == ["✓"] * len(SECTIONS)
    dlg._save()
    out = dlg.result_product
    assert out is not None and out is not p          # bản sao, không sửa sản phẩm gốc khi chưa bấm Lưu
    for attr in ("id", "name", "description", "ingredients", "pack_spec", "cover_folder", "image_folder",
                 "weight_text", "size_text", "price", "stock", "sku", "brand", "origin", "shelf_life",
                 "cert_number", "cert_files"):
        assert getattr(out, attr) == getattr(p, attr), attr


def test_opens_at_first_section_with_errors(app, tmp_path):
    p = _good(tmp_path)
    p.weight_text = "abc"
    dlg = ProductDialog(None, p)
    assert dlg.current_section() == "shipping"
    status = {b.section.key: b.status.text() for b in dlg.nav_buttons}
    assert status["shipping"] == "1 lỗi"
    assert status["basic"] == "✓"


def test_new_product_does_not_shout_errors_until_touched(app):
    dlg = ProductDialog(None)
    assert [b.status.text() for b in dlg.nav_buttons] == [str(i + 1) for i in range(len(SECTIONS))]
    assert "✖" not in dlg.weight_hint.text()
    dlg._go(2)                       # sang Vận chuyển: mục Thông tin cơ bản coi như đã xem
    assert dlg.nav_buttons[0].status.text().endswith("lỗi")
    dlg.weight.setText("0,5kg")
    dlg._revalidate()
    assert "500 g" in dlg.weight_hint.text()


def test_non_numeric_price_is_an_error(app, tmp_path):
    p = _good(tmp_path)
    dlg = ProductDialog(None, p)
    dlg.price.setText("liên hệ")
    issues = [i for i in dlg.issues() if i.field == "price"]
    assert issues and issues[0].level == "error"


def test_navigation_buttons(app):
    dlg = ProductDialog(None)
    assert not dlg.back_btn.isEnabled()
    dlg.next_btn.click()
    assert dlg.current_section() == "images"
    dlg._go(len(SECTIONS) - 1)
    assert not dlg.next_btn.isEnabled()
    dlg._go(99)                      # ngoài phạm vi: bỏ qua
    assert dlg.current_section() == "certificate"


def test_certificate_section(app, tmp_path):
    p = _good(tmp_path)
    doc = tmp_path / "hoa_don.pdf"
    doc.write_bytes(b"%PDF")
    p.cert_number, p.cert_files = "HD-01", str(doc)
    dlg = ProductDialog(None, p)
    dlg._go(SECTION_INDEX["certificate"])
    assert "1 tệp" in dlg.cert_files_hint.text() and "hoa_don.pdf" in dlg.cert_files_hint.text()
    dlg.cert_number.setText("")
    dlg._revalidate()
    status = {b.section.key: b.status.text() for b in dlg.nav_buttons}
    assert status["certificate"] == "1 lưu ý"          # có tài liệu nhưng thiếu số chứng từ
    dlg.cert_number.setText("HD-02")
    dlg._save()
    assert dlg.result_product.cert_number == "HD-02" and dlg.result_product.cert_files == str(doc)


def test_product_line_radio_single_choice(app, tmp_path):
    p = _good(tmp_path)
    p.product_line = "Cà phê"
    dlg = ProductDialog(None, p)
    assert dlg.product_line() == "Cà phê"
    assert sum(b.isChecked() for b in dlg.line_buttons.values()) == 1
    dlg.line_buttons["Ngũ cốc"].click()
    assert dlg.product_line() == "Ngũ cốc"
    assert sum(b.isChecked() for b in dlg.line_buttons.values()) == 1
    dlg.name.setText("Trà xanh hộp 20 gói")        # đã chọn tay: không đổi theo tên
    assert dlg.product_line() == "Ngũ cốc"
    dlg._save()
    assert dlg.result_product.product_line == "Ngũ cốc"


def test_new_product_line_follows_name_until_clicked(app):
    dlg = ProductDialog(None)
    assert dlg.product_line() == "Khác"
    dlg.name.setText("Cà phê rang xay 500g")
    assert dlg.product_line() == "Cà phê"
    dlg.line_buttons["Trà"].click()
    dlg.name.setText("Ngũ cốc dinh dưỡng")
    assert dlg.product_line() == "Trà"
