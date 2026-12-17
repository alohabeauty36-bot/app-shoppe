"""Tab Sản phẩm: nhập Excel, kiểm tra, đăng lên shop."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import learn
from .. import products as prod
from ..shopee_poster import config_path, load_config
from .dialogs import ask_yes_no
from .posting import PostRequest
from .product_dialogs import PostDialog, ProductDialog

COLUMNS = ["ID", "Tên sản phẩm", "Quy cách", "Ảnh ĐD/khác", "Cân nặng", "Kích thước (cm)", "Giá", "Kho", "SKU",
           "Kiểm tra", "Đã đăng"]
(C_ID, C_NAME, C_PACK, C_IMG, C_WEIGHT, C_SIZE, C_PRICE, C_STOCK, C_SKU, C_CHECK, C_POSTED) = range(len(COLUMNS))
RED = QColor("#c62828")
ORANGE = QColor("#e65100")
GREEN = QColor("#2e7d32")


def _open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class ProductsTab(QWidget):
    diag_done = Signal(object, object)  # đường dẫn zip, lỗi

    def __init__(self, main):
        super().__init__()
        self.diag_done.connect(self._diagnose_done)
        self.main = main
        self.db = main.db
        self.products: dict[int, prod.Product] = {}

        tb = QToolBar()
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        def act(text, slot, tip=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if tip:
                a.setToolTip(tip)
            tb.addAction(a)
            return a

        act("📥 Nhập Excel", self.import_excel, "Thêm sản phẩm từ file .xlsx")
        act("File Excel mẫu", self.save_template)
        tb.addSeparator()
        act("➕ Thêm", self.add_product)
        self.act_edit = act("✏️ Sửa", self.edit_product)
        self.act_delete = act("🗑 Xóa", self.delete_products)
        act("🔄 Kiểm tra lại", self.refresh, "Đọc lại thư mục ảnh và kiểm tra dữ liệu")
        self.act_folder = act("📁 Thư mục ảnh", self.open_image_folder)
        self.act_preview = act("🖼 Xem thử ảnh", self.preview_images,
                               "Xem 9 ảnh sẽ đăng: cắt 1:1, gắn khung của shop, chọn ngẫu nhiên")
        tb.addSeparator()
        self.act_post = act("🚀 Đăng lên shop...", self.post_selected, "Đăng các sản phẩm đang chọn")
        tb.addSeparator()
        act("Chụp cấu trúc trang", self.diagnose,
            "Lưu ảnh chụp và cấu trúc trang Shopee đang mở, để chỉnh lại cách điền khi Shopee đổi giao diện")
        act("File cấu hình form", self.open_config)
        tb.addSeparator()
        act("🎓 Học từ extension", self.learn_from_extension,
            "Nhập file ghi thao tác từ extension Chrome để app điền form giống cách bạn làm")
        act("Thư mục extension", self.open_extension_folder,
            "Mở thư mục extension để cài vào Chrome (chrome://extensions → Tải tiện ích đã giải nén)")

        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm sản phẩm...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        self.summary = QLabel()
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.summary)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSortingEnabled(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setSortIndicator(C_ID, Qt.SortOrder.AscendingOrder)
        for col, w in ((C_ID, 50), (C_NAME, 300), (C_PACK, 120), (C_IMG, 85), (C_WEIGHT, 70), (C_SIZE, 100),
                       (C_PRICE, 90), (C_STOCK, 60), (C_SKU, 100), (C_CHECK, 200)):
            self.table.setColumnWidth(col, w)
        self.table.doubleClicked.connect(lambda _: self.edit_product())
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)

        layout = QVBoxLayout(self)
        layout.addWidget(tb)
        layout.addLayout(top)
        layout.addWidget(self.table)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(500)
        self._refresh_timer.timeout.connect(self.refresh_posted)
        main.posting.job_changed.connect(lambda _: self._refresh_timer.start())
        self.refresh()

    # ------------------------------------------------------------------ bảng
    def _menu(self, pos) -> None:
        menu = QMenu(self)
        for text, slot in (("🚀 Đăng lên shop...", self.post_selected), ("✏️ Sửa", self.edit_product),
                           ("📁 Thư mục ảnh", self.open_image_folder), ("🗑 Xóa", self.delete_products)):
            menu.addAction(text, slot)
        menu.exec(self.table.viewport().mapToGlobal(pos))

    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole)) for r in rows
                if not self.table.isRowHidden(r)]

    def refresh(self) -> None:
        self.products = {p.id: p for p in self.db.list_products()}
        saved = self.db.saved_pairs()
        posted = {}
        for product_id, _pid in saved:
            posted[product_id] = posted.get(product_id, 0) + 1
        default_price = prod.parse_int(self.db.get_setting("post_default_price"))
        default_stock = prod.parse_int(self.db.get_setting("post_default_stock"))

        self.table.setSortingEnabled(False)
        self.table.setRowCount(len(self.products))
        n_err = 0
        for row, p in enumerate(self.products.values()):
            issues = prod.validate(p, default_price, default_stock)
            errors = [i.message for i in issues if i.level == "error"]
            warns = [i.message for i in issues if i.level == "warn"]
            n_err += bool(errors)

            def it(text="", sort=None):
                item = QTableWidgetItem(str(text))
                if sort is not None:
                    item.setData(Qt.ItemDataRole.DisplayRole, sort)
                return item

            id_item = it(sort=p.id)
            id_item.setData(Qt.ItemDataRole.UserRole, p.id)
            dims = p.dimensions_cm
            weight = p.weight_grams
            n_cover, n_img = len(p.cover_images()), len(p.images())
            cells = {
                C_ID: id_item,
                C_NAME: it(p.name),
                C_PACK: it(p.pack_spec),
                C_IMG: it(f"{n_cover}/{n_img}"),
                C_WEIGHT: it(f"{weight} g" if weight else p.weight_text),
                C_SIZE: it("x".join(map(str, dims)) if dims else p.size_text),
                C_PRICE: it(f"{p.price:,}".replace(",", ".") if p.price else ""),
                C_STOCK: it("" if p.stock is None else p.stock),
                C_SKU: it(p.sku),
                C_POSTED: it(sort=posted.get(p.id, 0)),
            }
            if errors:
                check = it("✖ " + errors[0] + (f" (+{len(errors) - 1})" if len(errors) > 1 else ""))
                check.setForeground(QBrush(RED))
            elif warns:
                check = it(f"⚠ {len(warns)} lưu ý")
                check.setForeground(QBrush(ORANGE))
            else:
                check = it("✔ Sẵn sàng")
                check.setForeground(QBrush(GREEN))
            tip = []
            if errors:
                tip += ["Lỗi:"] + [f"- {e}" for e in errors]
            if warns:
                tip += ["Lưu ý:"] + [f"- {w}" for w in warns]
            check.setToolTip("\n".join(tip))
            cells[C_CHECK] = check
            cells[C_NAME].setToolTip(p.full_description()[:800])
            for col, item in cells.items():
                self.table.setItem(row, col, item)
        self.table.setSortingEnabled(True)
        self.apply_filter()
        self.summary.setText(f"{len(self.products)} sản phẩm" + (f" | {n_err} đang lỗi" if n_err else ""))
        self._update_actions()

    def refresh_posted(self) -> None:
        saved = self.db.saved_pairs()
        posted = {}
        for product_id, _pid in saved:
            posted[product_id] = posted.get(product_id, 0) + 1
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            self.table.item(r, C_POSTED).setData(Qt.ItemDataRole.DisplayRole, posted.get(pid, 0))

    def apply_filter(self) -> None:
        text = self.search.text().strip().lower()
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            p = self.products.get(pid)
            hay = f"{p.name} {p.sku} {p.pack_spec}".lower() if p else ""
            self.table.setRowHidden(r, bool(text) and text not in hay)

    def _update_actions(self) -> None:
        n = len(self.selected_ids())
        self.act_edit.setEnabled(n == 1)
        self.act_folder.setEnabled(n == 1)
        self.act_preview.setEnabled(n == 1)
        self.act_delete.setEnabled(n >= 1)
        self.act_post.setEnabled(n >= 1)

    # ------------------------------------------------------------------ thao tác
    def import_excel(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file Excel sản phẩm", "", "Excel (*.xlsx *.xlsm)")
        if not path:
            return
        result = prod.read_excel(path)
        if not result.products:
            QMessageBox.warning(self, "Không có dữ liệu", "\n".join(result.errors) or "Không có dòng nào.")
            return
        existing = {p.name.strip().lower() for p in self.products.values()}
        dup = [p for p in result.products if p.name.strip().lower() in existing]
        msg = f"Đọc được {len(result.products)} sản phẩm."
        n_bad = sum(1 for p in result.products if prod.has_errors(prod.validate(p)))
        if n_bad:
            msg += f"\n{n_bad} sản phẩm còn lỗi (vd thiếu ảnh) - vẫn nhập, sửa sau được."
        if result.errors:
            msg += "\n\nBỏ qua:\n" + "\n".join(result.errors[:8])
        skip_dup = False
        if dup:
            msg += f"\n\n{len(dup)} sản phẩm trùng tên với sản phẩm đã có."
            ok, skip_dup = ask_yes_no(self, "Nhập Excel", msg + "\n\nNhập vào danh sách?",
                                      "Bỏ qua các sản phẩm trùng tên")
        else:
            ok, _ = ask_yes_no(self, "Nhập Excel", msg + "\n\nNhập vào danh sách?")
        if not ok:
            return
        added = 0
        for p in result.products:
            if skip_dup and p.name.strip().lower() in existing:
                continue
            self.db.add_product(p)
            added += 1
        self.refresh()
        self.main.status(f"Đã nhập {added} sản phẩm từ Excel")

    def save_template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Lưu file Excel mẫu", "mau_san_pham.xlsx", "Excel (*.xlsx)")
        if path:
            prod.write_template(path)
            self.main.status(f"Đã lưu file mẫu: {path}")

    def add_product(self) -> None:
        dlg = ProductDialog(self)
        if dlg.exec() and dlg.result_product:
            self.db.add_product(dlg.result_product)
            self.refresh()

    def edit_product(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        dlg = ProductDialog(self, self.db.get_product(ids[0]))
        if dlg.exec() and dlg.result_product:
            self.db.update_product(dlg.result_product)
            self.refresh()

    def delete_products(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        ok, _ = ask_yes_no(self, "Xóa sản phẩm", f"Xóa {len(ids)} sản phẩm khỏi danh sách?\n"
                                                  "(Không xóa ảnh trên máy, không xóa sản phẩm trên Shopee)")
        if ok:
            for i in ids:
                self.db.delete_product(i)
            self.refresh()

    def open_image_folder(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        folder = Path(self.products[ids[0]].image_folder)
        if folder.is_dir():
            _open_path(folder)
        else:
            QMessageBox.warning(self, "Không thấy thư mục", str(folder))

    def post_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Đăng sản phẩm", "Hãy chọn sản phẩm cần đăng trong bảng.")
            return
        items = [self.db.get_product(i) for i in ids]
        profiles = sorted(self.main.profiles.values(), key=lambda p: (p.group_name, p.name))
        if not profiles:
            QMessageBox.information(self, "Đăng sản phẩm", "Chưa có profile/shop nào. Hãy thêm ở tab Profile.")
            return
        dlg = PostDialog(self, self.db, items, profiles, self.main.browser.is_open, self.db.saved_pairs())
        if not dlg.exec():
            return
        req = PostRequest(items, dlg.selected_profile_ids, dlg.price_value, dlg.stock_value,
                          dlg.options, dlg.skip_saved.isChecked())
        created, skipped = self.main.posting.start(req)
        msg = f"Đã tạo {created} lượt đăng"
        if skipped:
            msg += f", bỏ qua {skipped} lượt đã đăng trước đó"
        self.main.status(msg, 15000)
        if created:
            self.main.tabs.setCurrentWidget(self.main.history_tab)

    def diagnose(self) -> None:
        open_ids = self.main.browser.open_ids()
        if not open_ids:
            QMessageBox.information(
                self, "Chụp cấu trúc trang",
                "Hãy mở một profile, vào trang Thêm sản phẩm trên Kênh Người Bán, rồi bấm lại nút này.",
            )
            return
        names = [f"{self.main.profiles[i].name} (#{i})" for i in open_ids if i in self.main.profiles]
        choice, ok = QInputDialog.getItem(self, "Chụp cấu trúc trang", "Chọn profile đang mở:", names, 0, False)
        if not ok:
            return
        pid = open_ids[names.index(choice)]
        self.main.status("Đang chụp cấu trúc trang...")
        fut = self.main.posting.diagnose(pid)

        def done(f):
            exc = f.exception()
            self.diag_done.emit(None if exc else f.result(), exc)

        fut.add_done_callback(done)

    def _diagnose_done(self, path, exc) -> None:
        if exc:
            QMessageBox.warning(self, "Chụp cấu trúc trang", f"Không chụp được: {exc}")
            return
        QMessageBox.information(
            self, "Chụp cấu trúc trang",
            f"Đã lưu: {path}\n\nFile có ảnh chụp và cấu trúc trang (có thể chứa thông tin shop). "
            "Chỉ gửi cho người bạn tin tưởng để chỉnh lại cách điền form.",
        )
        _open_path(Path(path).parent)

    def open_config(self) -> None:
        load_config()  # tạo file nếu chưa có
        _open_path(config_path())

    def learn_from_extension(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn file ghi thao tác (ghi_thao_tac_shopee_....json)", "", "JSON (*.json)")
        if not path:
            return
        try:
            learned, missing, backup = learn.learn_from_file(path)
        except learn.RecordingError as exc:
            QMessageBox.warning(self, "Học từ extension", str(exc))
            return
        msg = "Đã cập nhật cách điền form:\n- " + "\n- ".join(learned or ["(không có gì mới)"])
        if missing:
            msg += ("\n\nChưa có trong bản ghi (vẫn dùng cách cũ):\n- " + "\n- ".join(missing)
                    + "\n\nCó thể ghi thêm: bấm 'Ghi tiếp' trên extension, bấm vào các ô đó và chọn 'Ô này là...'.")
        msg += f"\n\nCấu hình cũ đã lưu tại: {backup.name}"
        QMessageBox.information(self, "Học từ extension", msg)

    def open_extension_folder(self) -> None:
        folder = learn.extension_dir()
        if not folder.is_dir():
            QMessageBox.warning(self, "Thư mục extension", f"Không thấy thư mục: {folder}")
            return
        QMessageBox.information(
            self, "Cài extension",
            "Cách cài vào Chrome (làm một lần):\n"
            "1. Mở Chrome, vào địa chỉ chrome://extensions\n"
            "2. Bật 'Chế độ dành cho nhà phát triển' (góc trên bên phải)\n"
            "3. Bấm 'Tải tiện ích đã giải nén' và chọn thư mục vừa mở\n\n"
            "Có thể cài trong Chrome thường của bạn, hoặc trong cửa sổ Chrome của một profile do app mở.",
        )
        _open_path(folder)

    def preview_images(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        from .image_widgets import ImagePreviewDialog

        profiles = sorted(self.main.profiles.values(), key=lambda p: (p.group_name, p.name))
        ImagePreviewDialog(self, self.db.get_product(ids[0]), profiles).exec()
