"""Cảnh báo trùng tên khi thêm sản phẩm: so tên, cửa sổ Thêm/Sửa, Nhập Excel."""

import os
import unicodedata
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from app_shoppe import variants  # noqa: E402
from app_shoppe.db import Database  # noqa: E402
from app_shoppe.gui import products_tab as tab_mod  # noqa: E402
from app_shoppe.gui.product_editor import ProductDialog  # noqa: E402
from app_shoppe.products import ExcelResult, NameIndex, Product  # noqa: E402

TEA = "Trà hoa cúc Mộc Tâm hộp 30 gói"


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def boxes(monkeypatch):
    """Thay hộp thoại: ghi lại nội dung, tự bấm nút có chữ trong `answer`."""
    state = SimpleNamespace(answer=[], shown=[])

    def fake_exec(box):
        state.shown.append((box.windowTitle(), box.text() + "\n" + box.informativeText()))
        want = state.answer.pop(0)
        state.clicked = next(b for b in box.buttons() if b.text() == want)

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", fake_exec)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton", lambda box: state.clicked)
    return state


# ---------------------------------------------------------------- so tên
def test_expand():
    assert variants.expand("{Trà|Trà thảo mộc} A {1|{2|3}}") == [
        "Trà A 1", "Trà A 2", "Trà A 3", "Trà thảo mộc A 1", "Trà thảo mộc A 2", "Trà thảo mộc A 3"]
    assert variants.expand("{giữ nguyên} x") == ["{giữ nguyên} x"]
    assert variants.expand("lỗi {a|b") == ["lỗi {a|b"]
    assert variants.expand("") == [""]
    assert len(variants.expand("{a|b}" * 60, limit=50)) == 50       # 2^60 cách viết: không treo


def test_index_ignores_case_spaces_unicode_form():
    idx = NameIndex([Product(id=1, name=TEA), Product(id=2, name="")])
    for same in (TEA, f"  {TEA.upper()} ", TEA.replace(" ", "  "), unicodedata.normalize("NFD", TEA)):
        assert [(m.product.id, m.wording) for m in idx.find(same)] == [(1, "")], same
    for other in (TEA + " x 3g", "Tra hoa cuc Moc Tam hop 30 goi", "", "   "):
        assert idx.find(other) == [], other
    assert idx.find(TEA, exclude_id=1) == []


def test_index_understands_templates():
    idx = NameIndex([Product(id=1, name="Trà hoa cúc {Mộc Tâm hộp 30 gói|30 túi lọc}")])
    assert [(m.product.id, m.wording) for m in idx.find(TEA)] == [(1, TEA)]
    assert idx.find("trà hoa cúc {mộc tâm hộp 30 gói|30 túi lọc}")[0].wording == ""
    assert len(idx.find("Trà hoa cúc {30 túi lọc|Mộc Tâm hộp 30 gói}")) == 1     # trùng 2 cách viết: báo 1 lần
    assert idx.find("Trà hoa cúc hộp 50 gói") == []


# ---------------------------------------------------------------- cửa sổ Thêm / Sửa
def _existing():
    return [Product(id=3, name=TEA, product_line="Trà", pack_spec="30 gói x 3 gam", sku="CUC-30"),
            Product(id=4, name="Cà phê rang xay 500g", product_line="Cà phê")]


def test_warns_while_typing(app):
    dlg = ProductDialog(None, existing=_existing())
    dlg.name.setText(TEA.lower())
    dlg._revalidate()
    assert "đã có trong danh sách" in dlg.name_hint.text() and "ID 3" in dlg.name_hint.text()
    dlg.name.setText(TEA + " loại mới")
    dlg._revalidate()
    assert "đã có" not in dlg.name_hint.text()


def test_add_same_name_asks_and_can_go_back(app, boxes):
    dlg = ProductDialog(None, existing=_existing())
    dlg.name.setText(TEA)
    dlg._go(2)
    boxes.answer = ["Sửa tên"]
    dlg._save()
    title, text = boxes.shown[0]
    assert title == "Trùng tên sản phẩm"
    assert "ID 3" in text and TEA in text and "CUC-30" in text and "ID 4" not in text
    assert dlg.result_product is None                 # chưa lưu
    assert dlg.current_section() == "basic" and dlg.name.selectedText() == TEA


def test_add_same_name_can_keep(app, boxes):
    dlg = ProductDialog(None, existing=_existing())
    dlg.name.setText(TEA)
    boxes.answer = ["Vẫn thêm", "Vẫn lưu"]            # sau đó là hộp thoại "Sản phẩm còn lỗi" như cũ
    dlg._save()
    assert [t for t, _ in boxes.shown] == ["Trùng tên sản phẩm", "Sản phẩm còn lỗi"]
    assert dlg.result_product.name == TEA


def test_new_name_is_not_asked(app, boxes):
    dlg = ProductDialog(None, existing=_existing())
    dlg.name.setText("Trà atiso hộp 20 gói")
    boxes.answer = ["Vẫn lưu"]
    dlg._save()
    assert [t for t, _ in boxes.shown] == ["Sản phẩm còn lỗi"]


def test_edit_only_asks_when_renamed_to_existing(app, boxes):
    old = _existing()
    dlg = ProductDialog(None, old[1], existing=old)   # chính nó không tính là trùng
    assert dlg.same_name_products() == []
    dlg.name.setText(TEA)
    boxes.answer = ["Sửa tên"]
    dlg._save()
    assert boxes.shown[0][0] == "Trùng tên sản phẩm" and dlg.result_product is None

    twins = [Product(id=1, name=TEA), Product(id=2, name=TEA)]      # đã trùng từ trước: chỉ lưu ý, không hỏi
    dlg = ProductDialog(None, twins[1], existing=twins)
    assert "ID 1" in dlg.name_hint.text()
    boxes.shown.clear()
    boxes.answer = ["Vẫn lưu"]
    dlg._save()
    assert [t for t, _ in boxes.shown] == ["Sản phẩm còn lỗi"]


# ---------------------------------------------------------------- Nhập Excel / nút Thêm
class _Signal:
    def connect(self, _f):
        pass


@pytest.fixture
def tab(app, tmp_path):
    db = Database(tmp_path / "t.db")
    db.add_product(Product(name=TEA))
    messages = []
    main = SimpleNamespace(db=db, profiles={}, status=lambda m, *_: messages.append(m),
                           posting=SimpleNamespace(job_changed=_Signal(), product_learned=_Signal()))
    t = tab_mod.ProductsTab(main)
    t.messages = messages
    return t


@pytest.mark.parametrize("skip, total, status", [(True, 2, "Đã nhập 1 sản phẩm từ Excel, bỏ qua 2 sản phẩm trùng tên"),
                                                 (False, 4, "Đã nhập 3 sản phẩm từ Excel")])
def test_import_lists_same_names(tab, monkeypatch, skip, total, status):
    rows = [Product(name=TEA.upper()), Product(name="Cà phê rang xay 500g"), Product(name="cà phê  rang xay 500g")]
    monkeypatch.setattr(tab_mod.QFileDialog, "getOpenFileName", lambda *a, **k: ("x.xlsx", ""))
    monkeypatch.setattr(tab_mod.prod, "read_excel", lambda _p: ExcelResult(products=rows))
    asked = []
    monkeypatch.setattr(tab_mod, "ask_yes_no", lambda _w, _t, text, cb=None: (asked.append((text, cb)), (True, skip))[1])
    tab.import_excel()
    text, checkbox = asked[0]
    assert "2 sản phẩm trùng tên" in text and checkbox
    assert f"{TEA.upper()} (đã có, ID 1)" in text
    assert "cà phê  rang xay 500g (trùng dòng khác trong file)" in text
    assert len(tab.db.list_products()) == total
    assert tab.messages[-1] == status


def test_add_button_passes_current_list(tab, monkeypatch):
    seen = {}

    class Fake(ProductDialog):
        def exec(self):
            self.name.setText(TEA)
            seen["ids"] = [m.product.id for m in self.same_name_products()]
            return 0

    monkeypatch.setattr(tab_mod, "ProductDialog", Fake)
    tab.add_product()
    assert seen["ids"] == [1]
