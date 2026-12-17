"""Hộp thoại sửa sản phẩm và chọn shop để đăng."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..db import Database, Profile
from ..products import Product, has_errors, parse_int, validate
from ..shopee_poster import PostOptions
from .product_editor import ProductDialog  # noqa: F401  (Thêm/Sửa sản phẩm, chia mục)


def _buttons(dialog, ok_text="Lưu") -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    b.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    b.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
    b.rejected.connect(dialog.reject)
    return b


class PostDialog(QDialog):
    """Chọn shop (profile) để đăng các sản phẩm đã chọn."""

    def __init__(self, parent, db: Database, products: list[Product], profiles: list[Profile],
                 is_open, saved_pairs: set[tuple[int, int]], preselect: list[int] | None = None):
        super().__init__(parent)
        self.db = db
        self.products = products
        self.profiles = profiles
        self.setWindowTitle("Đăng sản phẩm lên shop")
        self.resize(760, 620)

        info = QLabel(f"Sẽ đăng <b>{len(products)}</b> sản phẩm. Chọn các shop cần đăng:")

        self.table = QTableWidget(len(profiles), 5)
        self.table.setHorizontalHeaderLabels(["", "Tên shop", "Nhóm", "Trình duyệt", "Đã có trên shop"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        product_ids = {p.id for p in products}
        for row, prof in enumerate(profiles):
            chk = QTableWidgetItem()
            chk.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            chk.setCheckState(Qt.CheckState.Checked if preselect and prof.id in preselect
                              else Qt.CheckState.Unchecked)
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
        self.skip_saved = QCheckBox("Bỏ qua sản phẩm đã ghi nhận có trên shop đó (đã đăng / đã có sẵn)")
        self.skip_saved.setChecked(True)
        self.check_existing = QCheckBox("Kiểm tra trùng tên trên shop trước khi đăng: shop đã có sản phẩm cùng tên "
                                        "thì không đăng")
        self.check_existing.setChecked(db.get_setting("post_check_existing") == "1")
        self.check_existing.setToolTip(
            "Mở trang Sản phẩm của tôi của shop, tìm đúng tên sản phẩm. Có rồi thì ghi nhận \"Có sẵn trên shop\" "
            "và bỏ qua; chưa có mới đăng. Không kiểm tra được thì không đăng và báo trong Theo dõi đăng.")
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
        form.addRow("", self.check_existing)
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
        self.db.set_setting("post_check_existing", "1" if self.check_existing.isChecked() else "0")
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
            check_existing=self.check_existing.isChecked(),
        )
        self.accept()
