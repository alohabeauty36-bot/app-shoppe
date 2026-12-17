"""Hộp thoại sửa sản phẩm và chọn shop để đăng."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..db import Database, Profile
from ..products import NAME_MAX, Product, has_errors, list_images, normalize_folder, parse_int, validate
from ..shopee_poster import PostOptions


def _buttons(dialog, ok_text="Lưu") -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    b.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    b.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
    b.rejected.connect(dialog.reject)
    return b


class ProductDialog(QDialog):
    def __init__(self, parent, product: Product | None = None):
        super().__init__(parent)
        self.setWindowTitle("Sửa sản phẩm" if product else "Thêm sản phẩm")
        self.setMinimumWidth(640)
        self.original = product
        self.result_product: Product | None = None

        self.name = QLineEdit()
        self.name_count = QLabel()
        self.name.textChanged.connect(lambda t: self.name_count.setText(f"{len(t)}/{NAME_MAX}"))
        name_row = QHBoxLayout()
        name_row.addWidget(self.name, 1)
        name_row.addWidget(self.name_count)

        self.desc = QPlainTextEdit()
        self.desc.setMinimumHeight(120)
        self.ingredients = QPlainTextEdit()
        self.ingredients.setFixedHeight(60)
        self.pack = QLineEdit()
        self.pack.setPlaceholderText("30 gói x 3 gam")

        self.cover_folder = QLineEdit()
        self.cover_folder.textChanged.connect(self._update_image_count)
        browse_cover = QPushButton("Chọn...")
        browse_cover.clicked.connect(lambda: self._browse(self.cover_folder, "Chọn thư mục ảnh đại diện"))
        cover_row = QHBoxLayout()
        cover_row.addWidget(self.cover_folder, 1)
        cover_row.addWidget(browse_cover)

        self.folder = QLineEdit()
        self.folder.textChanged.connect(self._update_image_count)
        browse = QPushButton("Chọn...")
        browse.clicked.connect(lambda: self._browse(self.folder, "Chọn thư mục ảnh sản phẩm (8 ảnh)"))
        self.image_count = QLabel()
        self.image_count.setWordWrap(True)
        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)

        self.weight = QLineEdit()
        self.weight.setPlaceholderText("100 gam")
        self.size = QLineEdit()
        self.size.setPlaceholderText("10 x 15 x 5 (rộng x dài x cao, cm)")
        self.price = QLineEdit()
        self.price.setPlaceholderText("để trống nếu tự nhập trên Shopee")
        self.stock = QLineEdit()
        self.sku = QLineEdit()

        # Thông tin chi tiết trên Shopee: app tự chọn/điền đúng các ô này khi đăng.
        self.brand = QLineEdit()
        self.brand.setPlaceholderText("vd Trà Mộc Tâm - để trống = dùng thương hiệu chung khi đăng")
        self.origin = QLineEdit()
        self.origin.setPlaceholderText("vd Việt Nam")
        self.shelf_life = QLineEdit()
        self.shelf_life.setPlaceholderText("vd 12 tháng (gõ 12 cũng được)")
        self.maker_name = QLineEdit()
        self.maker_name.setPlaceholderText("vd Công ty TNHH ...")
        self.maker_address = QLineEdit()
        self.maker_address.setPlaceholderText("tối đa 80 ký tự")
        for edit in (self.brand, self.origin, self.shelf_life, self.maker_name, self.maker_address):
            edit.setMaxLength(80)

        form = QFormLayout()
        form.addRow("Tên sản phẩm *", name_row)
        form.addRow("Mô tả *", self.desc)
        form.addRow("Thành phần", self.ingredients)
        form.addRow("Quy cách hộp", self.pack)
        form.addRow("Thư mục ảnh đại diện *", cover_row)
        form.addRow("Thư mục ảnh sản phẩm *", folder_row)
        form.addRow("", self.image_count)
        form.addRow("Trọng lượng 1 hộp *", self.weight)
        form.addRow("Kích thước hộp", self.size)
        form.addRow("Giá (đ)", self.price)
        form.addRow("Kho hàng", self.stock)
        form.addRow("SKU", self.sku)
        detail = QLabel("<b>Thông tin chi tiết trên Shopee</b> (app tự chọn trong danh sách của Shopee, "
                        "chưa có thì tự thêm giá trị mới)")
        detail.setWordWrap(True)
        form.addRow(detail)
        form.addRow("Thương hiệu", self.brand)
        form.addRow("Xuất xứ", self.origin)
        form.addRow("Hạn sử dụng", self.shelf_life)
        form.addRow("Tên tổ chức chịu trách nhiệm sản xuất", self.maker_name)
        form.addRow("Địa chỉ tổ chức chịu trách nhiệm sản xuất", self.maker_address)

        buttons = _buttons(self)
        buttons.accepted.connect(self._save)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

        p = product or Product()
        self.name.setText(p.name)
        self.desc.setPlainText(p.description)
        self.ingredients.setPlainText(p.ingredients)
        self.pack.setText(p.pack_spec)
        self.folder.setText(p.image_folder)
        self.cover_folder.setText(p.cover_folder)
        self.weight.setText(p.weight_text)
        self.size.setText(p.size_text)
        self.price.setText("" if p.price is None else str(p.price))
        self.stock.setText("" if p.stock is None else str(p.stock))
        self.sku.setText(p.sku)
        self.brand.setText(p.brand)
        self.origin.setText(p.origin)
        self.shelf_life.setText(p.shelf_life)
        self.maker_name.setText(p.maker_name)
        self.maker_address.setText(p.maker_address)
        self.name_count.setText(f"{len(p.name)}/{NAME_MAX}")
        self._update_image_count()

    def _browse(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, edit.text())
        if d:
            edit.setText(str(Path(d)))

    def _update_image_count(self) -> None:
        if not hasattr(self, "cover_folder") or not hasattr(self, "folder"):
            return
        parts = []
        for label, edit in (("Ảnh đại diện", self.cover_folder), ("Ảnh sản phẩm", self.folder)):
            folder = normalize_folder(edit.text())
            if not folder:
                continue
            if not Path(folder).is_dir():
                parts.append(f"{label}: ⚠ không thấy thư mục")
            else:
                parts.append(f"{label}: {len(list_images(folder))} ảnh .jpg/.png")
        parts.append("Mỗi lần đăng: 1 ảnh đại diện ngẫu nhiên + 8 ảnh sản phẩm ngẫu nhiên (cần ≥ 8 ảnh).")
        self.image_count.setText(" | ".join(parts[:-1]) + ("\n" if len(parts) > 1 else "") + parts[-1])

    def _save(self) -> None:
        p = self.original or Product()
        p.name = self.name.text().strip()
        p.description = self.desc.toPlainText().strip()
        p.ingredients = self.ingredients.toPlainText().strip()
        p.pack_spec = self.pack.text().strip()
        p.image_folder = normalize_folder(self.folder.text())
        p.cover_folder = normalize_folder(self.cover_folder.text())
        p.weight_text = self.weight.text().strip()
        p.size_text = self.size.text().strip()
        p.price = parse_int(self.price.text())
        p.stock = parse_int(self.stock.text())
        p.sku = self.sku.text().strip()
        p.brand = self.brand.text().strip()
        p.origin = self.origin.text().strip()
        p.shelf_life = self.shelf_life.text().strip()
        p.maker_name = self.maker_name.text().strip()
        p.maker_address = self.maker_address.text().strip()
        if not p.name:
            QMessageBox.warning(self, "Thiếu thông tin", "Hãy nhập tên sản phẩm.")
            return
        issues = validate(p)
        errors = [i.message for i in issues if i.level == "error"]
        if errors:
            box = QMessageBox.question(
                self, "Sản phẩm còn lỗi",
                "Sản phẩm sẽ chưa đăng được cho đến khi sửa:\n- " + "\n- ".join(errors) + "\n\nVẫn lưu?",
            )
            if box != QMessageBox.StandardButton.Yes:
                return
        self.result_product = p
        self.accept()


class PostDialog(QDialog):
    """Chọn shop (profile) để đăng các sản phẩm đã chọn."""

    def __init__(self, parent, db: Database, products: list[Product], profiles: list[Profile],
                 is_open, saved_pairs: set[tuple[int, int]]):
        super().__init__(parent)
        self.db = db
        self.products = products
        self.profiles = profiles
        self.setWindowTitle("Đăng sản phẩm lên shop")
        self.resize(760, 620)

        info = QLabel(f"Sẽ đăng <b>{len(products)}</b> sản phẩm. Chọn các shop cần đăng:")

        self.table = QTableWidget(len(profiles), 5)
        self.table.setHorizontalHeaderLabels(["", "Tên shop", "Nhóm", "Trình duyệt", "Đã đăng trước"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        product_ids = {p.id for p in products}
        for row, prof in enumerate(profiles):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Unchecked)
            chk.setData(Qt.ItemDataRole.UserRole, prof.id)
            self.table.setItem(row, 0, chk)
            self.table.setItem(row, 1, QTableWidgetItem(prof.name))
            self.table.setItem(row, 2, QTableWidgetItem(prof.group_name))
            self.table.setItem(row, 3, QTableWidgetItem("Đang mở" if is_open(prof.id) else "Đóng (sẽ tự mở)"))
            done = sum(1 for pid in product_ids if (pid, prof.id) in saved_pairs)
            self.table.setItem(row, 4, QTableWidgetItem(f"{done}/{len(products)}" if done else ""))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)

        self.group_combo = QComboBox()
        self.group_combo.addItems(sorted({p.group_name for p in profiles if p.group_name}))
        pick_group = QPushButton("Chọn cả nhóm")
        pick_group.clicked.connect(self._pick_group)
        pick_open = QPushButton("Chọn shop đang mở")
        pick_open.clicked.connect(lambda: self._pick(lambda p: is_open(p.id)))
        clear = QPushButton("Bỏ chọn hết")
        clear.clicked.connect(lambda: self._pick(lambda p: False, reset=True))
        quick = QHBoxLayout()
        quick.addWidget(QLabel("Nhóm:"))
        quick.addWidget(self.group_combo)
        quick.addWidget(pick_group)
        quick.addWidget(pick_open)
        quick.addWidget(clear)
        quick.addStretch(1)

        self.default_price = QLineEdit(db.get_setting("post_default_price"))
        self.default_price.setPlaceholderText("dùng khi Excel không có giá")
        self.default_stock = QLineEdit(db.get_setting("post_default_stock"))
        self.default_stock.setPlaceholderText("dùng khi Excel không có kho")
        self.brand = QLineEdit(db.get_setting("post_brand"))
        self.brand.setPlaceholderText("dùng cho sản phẩm chưa nhập Thương hiệu; trống = bạn tự chọn")
        self.brand.setToolTip("App tìm đúng tên này trong danh sách Thương hiệu của Shopee và chọn. "
                              "Thương hiệu phải có sẵn trong danh sách (đã đăng ký với Shopee).")
        self.tabs_spin = QSpinBox()
        self.tabs_spin.setRange(1, 10)
        self.tabs_spin.setValue(db.get_int_setting("post_tabs_per_profile", 1))
        self.skip_saved = QCheckBox("Bỏ qua sản phẩm đã đăng thành công lên shop đó")
        self.skip_saved.setChecked(True)
        self.auto_save = QCheckBox("Tự bấm nút Lưu sau khi điền đủ")
        self.auto_save.setChecked(db.get_setting("post_auto_save") == "1")
        self.save_mode = QComboBox()
        self.save_mode.addItem("Lưu & Hiển thị", "show")
        self.save_mode.addItem("Lưu & Ẩn", "hide")
        self.save_mode.setCurrentIndex(max(0, self.save_mode.findData(db.get_setting("post_save_mode"))))
        save_row = QHBoxLayout()
        save_row.addWidget(self.auto_save)
        save_row.addWidget(self.save_mode)
        save_row.addStretch(1)

        form = QFormLayout()
        form.addRow("Giá mặc định (đ)", self.default_price)
        form.addRow("Kho mặc định", self.default_stock)
        form.addRow("Thương hiệu chung", self.brand)
        form.addRow("Số tab cùng lúc mỗi shop", self.tabs_spin)
        form.addRow("", self.skip_saved)
        form.addRow("", save_row)

        note = QLabel(
            "Cách chạy: app mở trang thêm sản phẩm trong trình duyệt của từng shop, tải ảnh, điền tên, mô tả. "
            "Bạn chọn <b>Ngành hàng</b> trong tab đó, app tự điền giá, kho, cân nặng, kích thước. "
            "App chọn Thương hiệu theo ô trên. Bạn kiểm tra thuộc tính bắt buộc còn lại (xuất xứ, hạn sử dụng...) "
            "rồi bấm Lưu.<br>"
            "⚠ Đăng cùng một nội dung y hệt lên nhiều shop dễ bị Shopee coi là đăng trùng. "
            "Nên chỉnh tên/mô tả/ảnh cho khác nhau giữa các shop."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #555")

        buttons = _buttons(self, "Bắt đầu đăng")
        buttons.accepted.connect(self._ok)

        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(quick)
        layout.addWidget(self.table, 1)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addWidget(buttons)

        self.selected_profile_ids: list[int] = []
        self.options: PostOptions | None = None
        self.price_value: int | None = None
        self.stock_value: int | None = None

    def _pick(self, pred, reset=False) -> None:
        for row, prof in enumerate(self.profiles):
            item = self.table.item(row, 0)
            if pred(prof):
                item.setCheckState(Qt.CheckState.Checked)
            elif reset:
                item.setCheckState(Qt.CheckState.Unchecked)

    def _pick_group(self) -> None:
        g = self.group_combo.currentText()
        self._pick(lambda p: p.group_name == g)

    def _ok(self) -> None:
        ids = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.table.rowCount())
               if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]
        if not ids:
            QMessageBox.warning(self, "Chưa chọn shop", "Hãy tích chọn ít nhất một shop.")
            return
        price = parse_int(self.default_price.text())
        stock = parse_int(self.default_stock.text())
        self.db.set_setting("post_default_price", "" if price is None else str(price))
        self.db.set_setting("post_default_stock", "" if stock is None else str(stock))
        self.db.set_setting("post_tabs_per_profile", str(self.tabs_spin.value()))
        self.db.set_setting("post_brand", self.brand.text().strip())
        self.db.set_setting("post_auto_save", "1" if self.auto_save.isChecked() else "0")
        self.db.set_setting("post_save_mode", self.save_mode.currentData())
        bad = [p.name for p in self.products if has_errors(validate(p, price, stock))]
        if bad:
            QMessageBox.warning(self, "Sản phẩm lỗi", "Các sản phẩm sau đang lỗi, hãy sửa trước:\n" + "\n".join(bad[:10]))
            return
        self.selected_profile_ids = ids
        self.price_value = price
        self.stock_value = stock
        self.options = PostOptions(
            auto_save=self.auto_save.isChecked(),
            save_mode=self.save_mode.currentData(),
            tabs_per_profile=self.tabs_spin.value(),
            brand=self.brand.text().strip(),
        )
        self.accept()
