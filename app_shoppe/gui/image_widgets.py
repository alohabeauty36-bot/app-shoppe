"""Ô chọn khung ảnh cho shop và hộp thoại xem thử 9 ảnh trước khi đăng."""

from __future__ import annotations

import html
import random
import tempfile
import threading
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .. import images as imgs
from ..db import Profile
from ..products import Product


def _pixmap(data: bytes, size: int) -> QPixmap:
    pix = QPixmap()
    pix.loadFromData(data)
    return pix.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


class FrameField(QWidget):
    """Chọn file khung PNG cho shop, có ảnh xem thử và cảnh báo."""

    def __init__(self, stored: str = "", parent=None):
        super().__init__(parent)
        self.stored = stored          # giá trị lưu trong profile (tương đối trong data/ hoặc tuyệt đối)
        self.new_source = ""          # file người dùng vừa chọn, chép vào data/frames khi lưu
        self.name_label = QLabel()
        self.name_label.setWordWrap(True)
        pick = QPushButton("Chọn khung...")
        pick.clicked.connect(self._pick)
        clear = QPushButton("Bỏ khung")
        clear.clicked.connect(self._clear)
        self.preview = QLabel()
        self.preview.setFixedSize(150, 150)
        self.preview.setStyleSheet("border:1px solid #ddd")
        self.warn_label = QLabel()
        self.warn_label.setWordWrap(True)
        self.warn_label.setStyleSheet("color:#e65100")

        buttons = QHBoxLayout()
        buttons.addWidget(pick)
        buttons.addWidget(clear)
        buttons.addStretch(1)
        right = QVBoxLayout()
        right.addWidget(self.name_label)
        right.addLayout(buttons)
        right.addWidget(self.warn_label)
        right.addStretch(1)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.preview)
        row.addLayout(right, 1)
        self._refresh()

    def current_file(self) -> str:
        return self.new_source or imgs.frame_file(self.stored)

    def _pick(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn khung ảnh (PNG nền trong suốt)", "",
                                              "Ảnh PNG (*.png);;Ảnh (*.png *.jpg *.jpeg *.webp)")
        if path:
            self.new_source = path
            self._refresh()

    def _clear(self) -> None:
        self.new_source = ""
        self.stored = ""
        self._refresh()

    def _refresh(self) -> None:
        f = self.current_file()
        if not f:
            self.name_label.setText("Chưa có khung - ảnh đăng lên sẽ không có khung.")
            self.warn_label.setText("")
            self.preview.setPixmap(_pixmap(imgs.preview_png(""), 148))
            return
        self.name_label.setText(f"Khung: {Path(f).name}\nGắn lên cả 9 ảnh, ảnh được cắt vuông 1:1 trước khi gắn.")
        errors, warns = imgs.frame_problems(f)
        self.warn_label.setText("\n".join(["⚠ " + e for e in errors + warns]))
        if errors:
            self.preview.setText("Không đọc được khung")
            return
        self.preview.setPixmap(_pixmap(imgs.preview_png(f), 148))

    def errors(self) -> list[str]:
        f = self.current_file()
        return imgs.frame_problems(f)[0] if f else []

    def value_to_store(self) -> str:
        """Gọi khi bấm Lưu: chép khung mới vào data/frames, trả về giá trị lưu vào profile."""
        if self.new_source:
            self.stored = imgs.store_frame(self.new_source)
            self.new_source = ""
        return self.stored


class ImagePreviewDialog(QDialog):
    """Xem thử 9 ảnh của một sản phẩm sau khi cắt 1:1 và gắn khung của một shop."""

    _loaded = Signal(object, str)

    def __init__(self, parent, product: Product, profiles: list[Profile], load_plan=None):
        """load_plan: sản phẩm từ kho, hàm (cancelled) -> ImagePlan chạy ở luồng nền để tải ảnh về."""
        super().__init__(parent)
        self.product = product
        self._load_plan = load_plan
        self._plan = None
        self._stop = False
        self._loaded.connect(self._on_loaded)
        self.profiles = profiles
        self.setWindowTitle(f"Xem thử ảnh - {product.name}")
        self.resize(820, 760)
        self.shop = QComboBox()
        self.shop.addItem("(không khung)", "")
        for p in profiles:
            self.shop.addItem(f"{p.name}" + ("" if p.frame_path else " - chưa có khung"), p.frame_path)
        self.shop.currentIndexChanged.connect(self.render)
        self.again = again = QPushButton("🎲 Chọn ngẫu nhiên lại")
        again.clicked.connect(self._pick_again)
        top = QHBoxLayout()
        top.addWidget(QLabel("Khung của shop:"))
        top.addWidget(self.shop, 1)
        top.addWidget(again)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.grid = QGridLayout()
        self.cells: list[QLabel] = []
        for i in range(imgs.TOTAL_IMAGES):
            cell = QLabel()
            cell.setFixedSize(240, 240)
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cell.setStyleSheet("border:1px solid #ddd")
            self.grid.addWidget(cell, i // 3, i % 3)
            self.cells.append(cell)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Đóng")
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(self.info)
        layout.addLayout(self.grid)
        layout.addWidget(buttons)
        self._tmp = tempfile.TemporaryDirectory(prefix="appshoppe_xemthu_")
        self._pick_again()

    def _pick_again(self) -> None:
        self._plan = None
        if self._load_plan is None:
            self.render()
            return
        for c in self.cells:
            c.clear()
        self.info.setText("Đang tải ảnh từ kho...")
        self.again.setEnabled(False)

        def work():
            try:
                plan, error = self._load_plan(lambda: self._stop), ""
            except Exception as exc:  # noqa: BLE001
                plan, error = None, str(exc) or "Đã hủy"
            try:
                self._loaded.emit(plan, error)
            except RuntimeError:    # cửa sổ đã đóng
                pass

        threading.Thread(target=work, daemon=True, name="library-preview").start()

    def _on_loaded(self, plan, error: str) -> None:
        if self._stop:
            return
        self.again.setEnabled(True)
        if error:
            self.info.setText(f"<b style='color:#c62828'>{html.escape(error)}</b>")
            return
        self._plan = plan
        self.render()

    def _current_plan(self, frame: str) -> imgs.ImagePlan:
        if self._load_plan is None:
            return imgs.pick_images(self.product.cover_folder, self.product.image_folder, random.Random(), frame)
        return replace(self._plan, frame=frame)

    def done(self, result: int) -> None:
        self._stop = True
        self._tmp.cleanup()
        super().done(result)

    def render(self) -> None:
        if self._load_plan is not None and self._plan is None:
            return      # đang tải ảnh từ kho
        for c in self.cells:
            c.clear()
        frame = imgs.frame_file(self.shop.currentData() or "")
        try:
            plan = self._current_plan(frame)
        except imgs.ImageError as exc:
            self.info.setText(f"<b style='color:#c62828'>{exc}</b>")
            return
        self.setCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            result = imgs.prepare_images(plan, Path(self._tmp.name))
        except imgs.ImageError as exc:
            self.info.setText(f"<b style='color:#c62828'>{exc}</b>")
            return
        finally:
            self.unsetCursor()
        warn = ("<br><span style='color:#e65100'>⚠ " + " ".join(result.warnings) + "</span>") if result.warnings else ""
        self.info.setText("Mỗi lần đăng lên mỗi shop app chọn ngẫu nhiên lại như thế này. "
                          "Ô đầu tiên là ảnh đại diện." + warn)
        for i, (cell, im) in enumerate(zip(self.cells, result.images)):
            pix = QPixmap(im.path).scaled(236, 236, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation)
            cell.setPixmap(pix)
            label = "Ảnh đại diện" if i == 0 else f"Ảnh {i + 1}"
            cell.setToolTip(f"{label}: {Path(im.source).name}\n{im.side}x{im.side}px, {im.bytes / 1024:.0f} KB")
