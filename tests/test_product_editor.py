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
                   brand="Trà Mộc Tâm", origin="Việt Nam", shelf_life="1 năm",
                   category="Thực phẩm và đồ uống > Đồ uống > Trà")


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
                 "cert_number", "cert_files", "category"):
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


def test_size_three_boxes(app, tmp_path):
    p = _good(tmp_path)
    p.size_text = "100 x 150 x 50 mm"
    dlg = ProductDialog(None, p)
    assert (dlg.size_rong.text(), dlg.size_dai.text(), dlg.size_cao.text()) == ("100", "150", "50")
    assert dlg.size_unit.currentText() == "mm"
    assert "Rộng 10 × Dài 15 × Cao 5 cm" in dlg.size_hint.text()

    dlg.size_unit.setCurrentText("cm")
    dlg.size_rong.setText("12")
    dlg.size_dai.setText("18")
    dlg.size_cao.setText("6,5")
    dlg._revalidate()
    assert "Rộng 12 × Dài 18 × Cao 7 cm" in dlg.size_hint.text()
    dlg._save()
    assert dlg.result_product.size_text == "12 x 18 x 6,5"
    assert dlg.result_product.dimensions_cm == (12, 18, 7)


def test_size_missing_or_bad_box_warns(app, tmp_path):
    dlg = ProductDialog(None, _good(tmp_path))
    dlg.size_dai.setText("")
    dlg.size_cao.setText("abc")
    issues = [i for i in dlg.issues() if i.field == "size"]
    assert len(issues) == 1 and issues[0].level == "warn"
    assert "Cao 'abc'" in issues[0].message and "Chưa nhập Dài" in issues[0].message
    for e in (dlg.size_rong, dlg.size_dai, dlg.size_cao):
        e.setText("")
    issues = [i for i in dlg.issues() if i.field == "size"]
    assert [i.message for i in issues] == ["Chưa có kích thước hộp"]


def test_size_paste_full_string_splits(app):
    dlg = ProductDialog(None)
    dlg.size_dai.textEdited.emit("10 x 15 x 5 mm")
    assert (dlg.size_rong.text(), dlg.size_dai.text(), dlg.size_cao.text()) == ("10", "15", "5")
    assert dlg.size_unit.currentText() == "mm"
    dlg.size_rong.textEdited.emit("20x30x40")       # không ghi đơn vị: giữ đơn vị đang chọn
    assert (dlg.size_rong.text(), dlg.size_dai.text(), dlg.size_cao.text()) == ("20", "30", "40")
    assert dlg.size_unit.currentText() == "mm"


def test_video_folder_card(app, tmp_path):
    from tests.test_products import make_mp4

    folder = tmp_path / "video"
    folder.mkdir()
    make_mp4(folder / "v1.mp4", 20)
    make_mp4(folder / "v2.mp4", 30)
    make_mp4(folder / "ngan.mp4", 4)
    p = _good(tmp_path)
    dlg = ProductDialog(None, p)
    assert "Để trống" in dlg.video_hint.text()                      # không bắt buộc
    dlg.video_folder.setText(str(folder))
    dlg._revalidate()
    assert "2 video hợp lệ" in dlg.video_hint.text() and "ngan.mp4" in dlg.video_hint.text()
    dlg._save()
    assert dlg.result_product.video_folder == str(folder)


def test_category_field(app, tmp_path):
    p = _good(tmp_path)
    dlg = ProductDialog(None, p, categories=["Thực phẩm và đồ uống > Đồ uống > Cà phê", "", p.category])
    assert dlg.category.text() == p.category
    assert dlg.category.completer().model().rowCount() == 2
    assert "App sẽ chọn" in dlg.category_hint.text()
    dlg.category.setText("Trà")
    dlg._revalidate()
    assert "cấp cuối" in dlg.category_hint.text()
    dlg.category.setText(" Thực phẩm và đồ uống›Đồ uống >Cà phê ")
    dlg._save()
    assert dlg.result_product.category == "Thực phẩm và đồ uống > Đồ uống > Cà phê"
    dlg = ProductDialog(None)
    assert "Để trống" in dlg.category_hint.text()


def test_spin_preview_in_editor(app, tmp_path):
    p = _good(tmp_path)
    p.name = "{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|30 túi lọc}"
    dlg = ProductDialog(None, p)
    assert "4 cách viết" in dlg.name_spin.text() and "Ví dụ" in dlg.name_spin.text()
    assert dlg.name_count.text() == "22–31/120"
    before = dlg.name_spin.text()
    texts = {before}
    for _ in range(10):
        dlg.name_spin._reroll()
        texts.add(dlg.name_spin.text())
    assert len(texts) > 1
    dlg.name.setText("Trà Mộc Tâm hộp 30 gói")
    dlg._revalidate()
    assert "Mẹo" in dlg.name_spin.text()
    dlg.name.setText("Trà {Mộc Tâm hộp 30 gói")
    dlg._dirty.add("name")
    dlg._revalidate()
    assert "Thiếu dấu }" in dlg.name_hint.text()


def test_content_preview_dialog(app):
    from app_shoppe import variants
    from app_shoppe.gui.product_dialogs import ContentPreviewDialog
    products = [Product(id=1, name="{Trà|Chè} Mộc Tâm hộp 30 gói", description="Ngon", price=100000)]
    dlg = ContentPreviewDialog(None, products, [(1, "Shop A"), (2, "Shop B"), (3, "Shop C")],
                               variants.Variation(price_pct=5))
    assert dlg.table.rowCount() == 3
    assert all(dlg.table.item(r, 1).text() in ("Trà Mộc Tâm hộp 30 gói", "Chè Mộc Tâm hộp 30 gói")
               for r in range(3))
    assert dlg.desc.toPlainText() == "Ngon"
