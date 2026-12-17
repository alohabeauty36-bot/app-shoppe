"""Cửa sổ "Tình trạng theo shop": sản phẩm nào đã có trên shop nào, sản phẩm nào chưa đăng.

Dữ liệu lấy từ nhật ký theo shop (bảng shop_posts): "Đã đăng" = app đăng và Shopee đã nhận;
"Có sẵn" = khi kiểm tra trùng tên thấy shop đã có sản phẩm cùng tên nên không đăng.
Nhật ký giữ lại cả khi xóa lịch sử ở tab Theo dõi đăng; mỗi lần ghi cũng được thêm vào
file data/nhat_ky_dang.csv (mở được bằng Excel).
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ..db import SHOP_EXISTS, SHOP_POSTED, Database, Profile
from ..products import Product
from . import theme
from .widgets import StatsBar

CELL_TEXT = {SHOP_POSTED: "✔ Đã đăng", SHOP_EXISTS: "● Có sẵn", "": "Chưa đăng"}
CELL_PILL = {SHOP_POSTED: "success", SHOP_EXISTS: "teal", "": None}
FIXED_COLS = ["ID", "Sản phẩm", "Dòng SP"]
C_PID, C_NAME, C_LINE = range(len(FIXED_COLS))


def status_matrix(products: list[Product], profiles: list[Profile], posts: dict) -> dict[tuple[int, int], str]:
    """(sản phẩm, shop) -> posted | exists | "" (chưa đăng)."""
    return {(p.id, s.id): (posts[(p.id, s.id)]["status"] if (p.id, s.id) in posts else "")
            for p in products for s in profiles}


def export_xlsx(path: Path | str, products: list[Product], profiles: list[Profile], posts: dict) -> None:
    """File Excel 2 trang: bảng sản phẩm x shop, và nhật ký chi tiết."""
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Theo shop"
    ws.append(["ID", "Sản phẩm", "Dòng SP"] + [s.name for s in profiles] + ["Số shop chưa đăng"])
    fills = {SHOP_POSTED: PatternFill("solid", fgColor="DCFCE7"), SHOP_EXISTS: PatternFill("solid", fgColor="CCFBF1")}
    for p in products:
        states = [posts[(p.id, s.id)]["status"] if (p.id, s.id) in posts else "" for s in profiles]
        ws.append([p.id, p.name, p.product_line] + [CELL_TEXT[x] for x in states] + [states.count("")])
        for i, st in enumerate(states):
            if st in fills:
                ws.cell(ws.max_row, 4 + i).fill = fills[st]
    ws.append([])
    ws.append(["", "Đã có trên shop"] + [""] + [sum(1 for p in products if (p.id, s.id) in posts) for s in profiles])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    ws.column_dimensions["B"].width = 50
    ws.freeze_panes = "D2"

    log = wb.create_sheet("Nhật ký")
    log.append(["Thời gian", "Shop", "Sản phẩm", "Trạng thái", "Mã lượt", "Ghi chú"])
    for r in sorted(posts.values(), key=lambda r: r["at"]):
        log.append([r["at"], r["profile_name"], r["product_name"], CELL_TEXT[r["status"]].lstrip("✔● "),
                    r["job_id"] or "", r["note"]])
    for cell in log[1]:
        cell.font = Font(bold=True)
    for col, w in zip("ABCDEF", (20, 28, 50, 16, 10, 50)):
        log.column_dimensions[col].width = w
    wb.save(str(path))


class ShopStatusDialog(QDialog):
    """Bảng sản phẩm x shop. on_post(product_ids, profile_id) mở cửa sổ Đăng cho các sản phẩm chưa đăng."""

    def __init__(self, parent, db: Database, products: list[Product], profiles: list[Profile],
                 on_post=None, shop_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.products = products
        self.profiles = profiles
        self.on_post = on_post
        self.posts: dict = {}
        self.setWindowTitle("Tình trạng đăng theo shop")
        self.resize(1100, 680)

        self.shop = QComboBox()
        self.shop.addItem("Tất cả shop", None)
        for s in profiles:
            self.shop.addItem(s.name + (f"  ({s.group_name})" if s.group_name else ""), s.id)
        if shop_id is not None:
            self.shop.setCurrentIndex(max(0, self.shop.findData(shop_id)))
        self.only_missing = QCheckBox("Chỉ hiện sản phẩm chưa đăng")
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm sản phẩm...")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(theme.icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
        top = QHBoxLayout()
        top.addWidget(QLabel("Shop:"))
        top.addWidget(self.shop, 1)
        top.addWidget(self.only_missing)
        top.addWidget(self.search, 1)

        self.summary = StatsBar()
        self.table = QTableWidget()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(32)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setItemDelegate(theme.PillDelegate(self.table))
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.itemSelectionChanged.connect(self._update_buttons)

        note = QLabel("<b>✔ Đã đăng</b>: app đăng và Shopee đã nhận. <b>● Có sẵn</b>: kiểm tra thấy shop đã có "
                      "sản phẩm cùng tên nên không đăng. Nhật ký vẫn giữ khi xóa lịch sử ở Theo dõi đăng.")
        note.setObjectName("FieldHint")
        note.setWordWrap(True)

        self.btn_post = QPushButton(theme.icon("send", "#FFFFFF"), "Đăng sản phẩm chưa đăng lên shop này...")
        theme.mark_primary(self.btn_post)
        self.btn_post.clicked.connect(self._post_missing)
        self.btn_post.setVisible(on_post is not None)
        self.btn_unmark = QPushButton(theme.icon("clear"), "Bỏ đánh dấu (coi như chưa đăng)")
        self.btn_unmark.setToolTip("Dùng khi đã xóa sản phẩm trên Shopee và muốn đăng lại. Chọn ô trong bảng trước.")
        self.btn_unmark.clicked.connect(self._unmark)
        export = QPushButton(theme.icon("export"), "Xuất Excel...")
        export.clicked.connect(self._export)
        open_log = QPushButton(theme.icon("file"), "Mở file nhật ký")
        open_log.setToolTip("data/nhat_ky_dang.csv - mỗi lần đăng xong / thấy có sẵn / bỏ đánh dấu ghi 1 dòng")
        open_log.clicked.connect(self._open_log)
        close = QPushButton("Đóng")
        close.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.btn_unmark)
        buttons.addWidget(export)
        buttons.addWidget(open_log)
        buttons.addStretch(1)
        buttons.addWidget(self.btn_post)
        buttons.addWidget(close)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.summary)
        lay.addWidget(self.table, 1)
        lay.addWidget(note)
        lay.addLayout(buttons)

        self.shop.currentIndexChanged.connect(self.refresh)
        self.only_missing.toggled.connect(self.apply_filter)
        self.search.textChanged.connect(self.apply_filter)
        self.refresh()

    # ------------------------------------------------------------------ dữ liệu
    def shown_profiles(self) -> list[Profile]:
        sid = self.shop.currentData()
        return [s for s in self.profiles if sid is None or s.id == sid]

    def missing_ids(self, profile_id: int) -> list[int]:
        return [p.id for p in self.products if (p.id, profile_id) not in self.posts]

    def refresh(self) -> None:
        self.posts = self.db.shop_posts()
        shops = self.shown_profiles()
        cols = FIXED_COLS + [s.name for s in shops] + (["Chưa đăng"] if len(shops) > 1 else [])
        self.table.clear()
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setRowCount(len(self.products))
        for row, p in enumerate(self.products):
            idi = QTableWidgetItem()
            idi.setData(Qt.ItemDataRole.DisplayRole, p.id)
            idi.setData(Qt.ItemDataRole.UserRole, p.id)
            self.table.setItem(row, C_PID, idi)
            self.table.setItem(row, C_NAME, QTableWidgetItem(p.name))
            self.table.setItem(row, C_LINE, QTableWidgetItem(p.product_line))
            missing = 0
            for i, s in enumerate(shops):
                rec = self.posts.get((p.id, s.id))
                st = rec["status"] if rec else ""
                missing += st == ""
                item = QTableWidgetItem(CELL_TEXT[st])
                item.setData(Qt.ItemDataRole.UserRole, (p.id, s.id))
                theme.set_pill(item, CELL_PILL[st])
                if rec:
                    tip = f"{CELL_TEXT[st]} lúc {rec['at']}"
                    if rec["job_id"]:
                        tip += f" (lượt #{rec['job_id']})"
                    if rec["note"]:
                        tip += "\n" + rec["note"]
                    item.setToolTip(tip)
                else:
                    item.setForeground(QColor(theme.MUTED))
                self.table.setItem(row, len(FIXED_COLS) + i, item)
            if len(shops) > 1:
                m = QTableWidgetItem()
                m.setData(Qt.ItemDataRole.DisplayRole, missing)
                self.table.setItem(row, len(cols) - 1, m)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(C_NAME, min(380, max(200, self.table.columnWidth(C_NAME))))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)

        total = len(self.products)
        if len(shops) == 1:
            sid = shops[0].id
            states = [self.posts[(p.id, sid)]["status"] if (p.id, sid) in self.posts else "" for p in self.products]
            missing = states.count("")
            self.summary.set_stats([("sản phẩm", total, None), ("đã đăng", states.count(SHOP_POSTED), "success"),
                                    ("có sẵn", states.count(SHOP_EXISTS), "teal"),
                                    ("chưa đăng", missing, "warning" if missing else None)])
        else:
            full = sum(1 for s in shops if not self.missing_ids(s.id))
            pairs = sum(len(self.missing_ids(s.id)) for s in shops)
            self.summary.set_stats([("sản phẩm", total, None), ("shop", len(shops), None),
                                    ("shop đã đủ", full, "success"),
                                    ("ô sản phẩm-shop chưa đăng", pairs, "warning" if pairs else None)])
        self.apply_filter()

    def apply_filter(self) -> None:
        text = self.search.text().strip().lower()
        n_shops = len(self.shown_profiles())
        for r in range(self.table.rowCount()):
            name = self.table.item(r, C_NAME).text().lower()
            hide = bool(text) and text not in name
            if self.only_missing.isChecked() and not hide:
                states = [self.table.item(r, len(FIXED_COLS) + i).text() for i in range(n_shops)]
                hide = CELL_TEXT[""] not in states
            self.table.setRowHidden(r, hide)
        self._update_buttons()

    def _selected_cells(self) -> list[tuple[int, int]]:
        out = []
        for item in self.table.selectedItems():
            key = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(key, tuple) and key in self.posts:
                out.append(key)
        return out

    def _update_buttons(self) -> None:
        sid = self.shop.currentData()
        self.btn_post.setEnabled(sid is not None and bool(self.missing_ids(sid)))
        self.btn_post.setToolTip("" if sid is not None else "Chọn 1 shop ở ô Shop trước")
        self.btn_unmark.setEnabled(bool(self._selected_cells()))

    # ------------------------------------------------------------------ thao tác
    def _post_missing(self) -> None:
        sid = self.shop.currentData()
        if sid is None or self.on_post is None:
            return
        ids = self.missing_ids(sid)
        if ids:
            self.accept()
            self.on_post(ids, sid)

    def _unmark(self) -> None:
        cells = self._selected_cells()
        if not cells:
            return
        names = {s.id: s.name for s in self.profiles}
        prods = {p.id: p.name for p in self.products}
        lines = [f"{prods.get(a, a)} - {names.get(b, b)}" for a, b in cells[:10]]
        ok = QMessageBox.question(
            self, "Bỏ đánh dấu",
            f"Coi {len(cells)} ô đã chọn là CHƯA ĐĂNG? Lần đăng sau app sẽ không bỏ qua chúng "
            "(vẫn kiểm tra trùng tên trên shop nếu bật).\n\n" + "\n".join(lines)
            + ("\n..." if len(cells) > 10 else ""))
        if ok != QMessageBox.StandardButton.Yes:
            return
        for a, b in cells:
            self.db.remove_shop_post(a, b)
        self.refresh()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Xuất tình trạng theo shop", "tinh_trang_theo_shop.xlsx",
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            export_xlsx(path, self.products, self.shown_profiles(), self.db.shop_posts())
        except OSError as exc:
            QMessageBox.warning(self, "Không lưu được", f"{exc}\n(File đang mở trong Excel?)")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _open_log(self) -> None:
        path = self.db.log_path()
        if path is None or not path.exists():
            QMessageBox.information(self, "Nhật ký", "Chưa có nhật ký: chưa có sản phẩm nào đăng xong / được ghi nhận.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
