"""Dải thông báo của người bán phần mềm trên cùng cửa sổ chính (remote_config.notices)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .. import remote_config
from . import theme


class NoticeBar(QWidget):
    """Mỗi thông báo một dòng, nút Đã đọc ẩn thông báo đó trên máy này. Không có thông báo thì ẩn hẳn."""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 10, 16, 0)
        self.lay.setSpacing(6)
        self._library: tuple[str, object, object] | None = None
        self.reload()

    def set_library(self, text: str, on_sync=None, on_later=None) -> None:
        """Dải "Kho có sản phẩm mới" kèm nút Đồng bộ ngay, Để sau. text rỗng thì bỏ dải."""
        self._library = (text, on_sync, on_later) if text else None
        self.reload()

    def reload(self) -> None:
        while self.lay.count():
            item = self.lay.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        items = remote_config.notices(self.db)
        for n in items:
            self.lay.addWidget(self._row(n))
        if self._library:
            self.lay.addWidget(self._library_row(*self._library))
        self.setVisible(bool(items) or self._library is not None)

    def _library_row(self, text: str, on_sync, on_later) -> QFrame:
        fg, bg = theme.PILLS["info"]
        box = QFrame()
        box.setObjectName("LibraryRow")
        box.setStyleSheet(f"#LibraryRow {{ background: {bg}; border-radius: 8px; }} #LibraryRow QLabel {{ color: {fg}; }}")
        label = QLabel(text + " Bấm Đồng bộ ngay để lấy về trang Sản phẩm.")
        label.setWordWrap(True)
        sync = QPushButton("Đồng bộ ngay")
        theme.mark_primary(sync)
        sync.clicked.connect(on_sync)
        later = QPushButton("Để sau")
        later.setToolTip("Ẩn tới khi kho thay đổi tiếp")
        later.clicked.connect(on_later)
        row = QHBoxLayout(box)
        row.setContentsMargins(14, 8, 8, 8)
        row.addWidget(label, 1)
        row.addWidget(sync, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(later, 0, Qt.AlignmentFlag.AlignTop)
        return box

    def _row(self, n: dict) -> QFrame:
        fg, bg = theme.PILLS["warning" if n["level"] == "warn" else "info"]
        box = QFrame()
        box.setObjectName("NoticeRow")
        box.setStyleSheet(f"#NoticeRow {{ background: {bg}; border-radius: 8px; }} "
                          f"#NoticeRow QLabel {{ color: {fg}; }}")
        text = QLabel(n["text"])
        text.setWordWrap(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        btn = QPushButton("Đã đọc")
        btn.setToolTip("Ẩn thông báo này trên máy này")
        btn.clicked.connect(lambda: self._read(n["id"]))
        row = QHBoxLayout(box)
        row.setContentsMargins(14, 8, 8, 8)
        row.addWidget(text, 1)
        row.addWidget(btn, 0, Qt.AlignmentFlag.AlignTop)
        return box

    def _read(self, notice_id: int) -> None:
        remote_config.mark_read(self.db, notice_id)
        self.reload()
