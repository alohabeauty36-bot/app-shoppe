"""Cửa sổ Tình trạng theo shop (Qt offscreen)."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from app_shoppe.db import JOB_EXISTS, JOB_SAVED, Database, Profile  # noqa: E402
from app_shoppe.gui.shop_status import ShopStatusDialog, export_xlsx  # noqa: E402
from app_shoppe.products import Product  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _setup(tmp_path):
    db = Database(tmp_path / "app.db")
    prods = [db.add_product(Product(name=n)) for n in ("Trà A", "Trà B", "Cà phê C")]
    shops = [Profile(id=1, name="Shop 1"), Profile(id=2, name="Shop 2")]
    for p, s, st in ((0, 1, JOB_SAVED), (1, 1, JOB_EXISTS), (0, 2, JOB_SAVED)):
        db.update_job(db.create_job(prods[p].id, s, prods[p].name, f"Shop {s}"), st)
    return db, prods, shops


def test_matrix_filter_and_post_missing(app, tmp_path):
    db, prods, shops = _setup(tmp_path)
    posted = []
    dlg = ShopStatusDialog(None, db, prods, shops, on_post=lambda ids, sid: posted.append((ids, sid)))
    assert dlg.table.columnCount() == 3 + 2 + 1
    assert [dlg.table.item(r, 5).data(0) for r in range(3)] == [0, 1, 2]   # số shop chưa đăng
    assert not dlg.btn_post.isEnabled()                                    # chưa chọn 1 shop
    dlg.shop.setCurrentIndex(dlg.shop.findData(1))
    dlg.only_missing.setChecked(True)
    shown = [dlg.table.item(r, 1).text() for r in range(dlg.table.rowCount()) if not dlg.table.isRowHidden(r)]
    assert shown == ["Cà phê C"]
    dlg._post_missing()
    assert posted == [([prods[2].id], 1)]


def test_unmark_and_export(app, tmp_path, monkeypatch):
    db, prods, shops = _setup(tmp_path)
    dlg = ShopStatusDialog(None, db, prods, shops)
    dlg.table.setCurrentCell(1, 3)              # Trà B - Shop 1 (Có sẵn)
    assert dlg.btn_unmark.isEnabled()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question",
                        lambda *a, **k: QtWidgets.QMessageBox.StandardButton.Yes)
    dlg._unmark()
    assert (prods[1].id, 1) not in db.saved_pairs()
    assert dlg.table.item(1, 3).text() == "Chưa đăng"
    from openpyxl import load_workbook

    export_xlsx(tmp_path / "x.xlsx", prods, shops, db.shop_posts())
    wb = load_workbook(tmp_path / "x.xlsx")
    assert wb.sheetnames == ["Theo shop", "Nhật ký"]
    assert [c.value for c in wb["Theo shop"][2]][:5] == [prods[0].id, "Trà A", None, "✔ Đã đăng", "✔ Đã đăng"]
