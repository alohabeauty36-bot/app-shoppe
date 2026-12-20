"""Hộp thoại của sản phẩm lấy từ Kho: xem các tên / mô tả, sửa phần được phép sửa trên máy."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QSplitter,
    QVBoxLayout,
)

from ..products import Product, normalize_category, parse_int
from . import theme


def media_text(product: Product) -> str:
    """Số ảnh, video máy chủ báo, vd "1 ảnh đại diện, 8 ảnh khác, 2 video"."""
    info = product.remote_info()
    parts = [f"{info[k]} {label}" for k, label in (("covers", "ảnh đại diện"), ("images", "ảnh khác"),
                                                   ("videos", "video")) if isinstance(info.get(k), int)]
    return ", ".join(parts) or "chưa rõ số ảnh"


class LibraryProductDialog(QDialog):
    def __init__(self, parent, product: Product):
        super().__init__(parent)
        self.original = product
        self.result_product: Product | None = None
        self.setWindowTitle("Sản phẩm từ kho")
        self.resize(860, 560)
        self.rows = product.contents()
        info = product.remote_info()
        head = QLabel(product.name)
        head.setObjectName("PageTitle2")
        head.setWordWrap(True)
        head.setTextFormat(Qt.TextFormat.PlainText)
        batch = f"Đợt nội dung: {info['batch']}. " if info.get("batch") else ""
        sub = QLabel(f"{batch}Kho có {media_text(product)}. Tên, mô tả, ảnh và video do kho quản lý, "
                     "app tự tải về khi đăng.")
        sub.setObjectName("PageSubtitle")
        sub.setWordWrap(True)
        self.names = QListWidget()
        self.names.setWordWrap(True)
        self.names.setSpacing(4)
        self.names.addItems([f"{i}. {name}" for i, (name, _) in enumerate(self.rows, start=1)])
        self.desc = QPlainTextEdit()
        self.desc.setReadOnly(True)
        self.names.currentRowChanged.connect(lambda r: self.desc.setPlainText(self.rows[r][1] if r >= 0 else ""))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.names)
        split.addWidget(self.desc)
        split.setSizes([360, 460])
        self.names.setCurrentRow(0)
        self.price = QLineEdit("" if product.price is None else str(product.price))
        self.stock = QLineEdit("" if product.stock is None else str(product.stock))
        self.sku = QLineEdit(product.sku)
        self.category = QLineEdit(product.category)
        self.category.setPlaceholderText("để trống: lưu xong lần đầu app tự nhớ")
        form = QFormLayout()
        for label, w in (("Giá", self.price), ("Kho hàng", self.stock), ("SKU", self.sku),
                         ("Ngành hàng Shopee", self.category)):
            form.addRow(label, w)
        note = QLabel("Bốn ô trên là của riêng máy này, đồng bộ kho không ghi đè. Xóa trống thì lần đồng bộ sau lấy lại giá trị của kho.")
        note.setObjectName("FieldHint")
        note.setWordWrap(True)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.button(QDialogButtonBox.StandardButton.Ok).setText("Lưu")
        box.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        theme.mark_primary(box.button(QDialogButtonBox.StandardButton.Ok))
        box.accepted.connect(self._ok)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(head)
        lay.addWidget(sub)
        lay.addWidget(split, 1)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(box)

    def _ok(self) -> None:
        price, stock = parse_int(self.price.text()), parse_int(self.stock.text())
        for label, field, value in (("Giá", self.price, price), ("Kho hàng", self.stock, stock)):
            if field.text().strip() and value is None:
                QMessageBox.warning(self, "Sai số", f"Ô {label} phải là số.")
                field.setFocus()
                return
        self.result_product = replace(self.original, price=price, stock=stock, sku=self.sku.text().strip(),
                                      category=normalize_category(self.category.text()))
        self.accept()
