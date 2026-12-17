"""Tab Lịch sử đăng: theo dõi các lượt đăng sản phẩm."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..db import (
    JOB_ACTIVE,
    JOB_CLOSED,
    JOB_ERROR,
    JOB_FILLED,
    JOB_NEED_CATEGORY,
    JOB_SAVED,
)
from .dialogs import ask_yes_no

COLUMNS = ["ID", "Cập nhật", "Shop", "Sản phẩm", "Trạng thái", "Ghi chú"]
C_ID, C_TIME, C_SHOP, C_PRODUCT, C_STATUS, C_MSG = range(len(COLUMNS))
STATUS_COLORS = {
    JOB_SAVED: QColor("#2e7d32"),
    JOB_ERROR: QColor("#c62828"),
    JOB_CLOSED: QColor("#8d6e63"),
    JOB_NEED_CATEGORY: QColor("#e65100"),
    JOB_FILLED: QColor("#1565c0"),
}
ATTENTION = (JOB_NEED_CATEGORY, JOB_FILLED)


class HistoryTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.db = main.db

        tb = QToolBar()
        tb.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        a_show = QAction("👁 Xem tab", self)
        a_show.setToolTip("Đưa tab Shopee của lượt đăng này lên trước")
        a_show.triggered.connect(self.show_tab)
        a_cancel = QAction("⏹ Hủy lượt đăng", self)
        a_cancel.triggered.connect(self.cancel)
        a_clear = QAction("Xóa lịch sử đã xong", self)
        a_clear.triggered.connect(self.clear)
        a_reload = QAction("🔄 Làm mới", self)
        a_reload.triggered.connect(self.refresh)
        for a in (a_show, a_cancel, a_clear, a_reload):
            tb.addAction(a)

        self.summary = QLabel()
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for col, w in ((C_ID, 50), (C_TIME, 140), (C_SHOP, 160), (C_PRODUCT, 280), (C_STATUS, 170)):
            self.table.setColumnWidth(col, w)
        self.table.doubleClicked.connect(lambda _: self.show_tab())

        hint = QLabel("Dòng màu cam/xanh dương đang chờ bạn thao tác trong trình duyệt "
                      "(chọn ngành hàng, kiểm tra rồi bấm Lưu). Nhấp đúp để chuyển tới tab đó.")
        hint.setStyleSheet("color: #555")
        hint.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(tb)
        layout.addWidget(hint)
        layout.addWidget(self.summary)
        layout.addWidget(self.table)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self.refresh)
        main.posting.job_changed.connect(lambda _: self._timer.start())
        self.refresh()

    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [int(self.table.item(r, C_ID).text()) for r in rows]

    def refresh(self) -> None:
        selected = set(self.selected_ids())
        jobs = self.db.list_jobs()
        self.table.setRowCount(len(jobs))
        counts: dict[str, int] = {}
        for row, j in enumerate(jobs):
            counts[j["status"]] = counts.get(j["status"], 0) + 1
            values = [str(j["id"]), j["updated_at"], j["profile_name"], j["product_name"], j["status"], j["message"]]
            color = STATUS_COLORS.get(j["status"])
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                if col == C_STATUS and color is not None:
                    item.setForeground(QBrush(color))
                if col == C_MSG:
                    item.setToolTip(v)
                self.table.setItem(row, col, item)
            if j["id"] in selected:
                self.table.selectRow(row)
        active = sum(n for s, n in counts.items() if s in JOB_ACTIVE)
        waiting_user = sum(n for s, n in counts.items() if s in ATTENTION)
        self.summary.setText(
            f"Đang chạy: {active}  |  Chờ bạn thao tác: {waiting_user}  |  Đã lưu: {counts.get(JOB_SAVED, 0)}"
            f"  |  Lỗi: {counts.get(JOB_ERROR, 0)}"
        )
        idx = self.main.tabs.indexOf(self) if hasattr(self.main, "tabs") else -1
        if idx >= 0:
            self.main.tabs.setTabText(idx, f"Lịch sử đăng ({waiting_user})" if waiting_user else "Lịch sử đăng")

    def show_tab(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        self.main.posting.show_tab(ids[0])

    def cancel(self) -> None:
        ids = [i for i in self.selected_ids() if i in self.main.posting.active]
        if not ids:
            return
        ok, _ = ask_yes_no(self, "Hủy lượt đăng", f"Hủy {len(ids)} lượt đăng? Tab đã mở sẽ giữ nguyên.")
        if ok:
            self.main.posting.cancel(ids)

    def clear(self) -> None:
        ok, _ = ask_yes_no(self, "Xóa lịch sử", "Xóa các lượt đăng đã xong/lỗi khỏi danh sách?\n"
                                                "(App sẽ không còn nhớ sản phẩm nào đã đăng lên shop nào.)")
        if ok:
            self.db.clear_finished_jobs()
            self.refresh()
            self.main.products_tab.refresh_posted()
