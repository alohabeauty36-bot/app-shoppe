"""Hộp thoại sửa sản phẩm và chọn shop để đăng."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTime, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimeEdit,
    QVBoxLayout,
)

from .. import pacing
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
                 is_open, saved_pairs: set[tuple[int, int]], preselect: list[int] | None = None,
                 preview=None):
        super().__init__(parent)
        self.db = db
        self.products = products
        self.profiles = profiles
        self._preview = preview   # (product_ids, profile_ids, PaceConfig, skip_saved) -> list[datetime]
        self.setWindowTitle("Đăng sản phẩm lên shop")
        self.resize(800, 840)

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
        self.table.setMinimumHeight(150)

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

        pace_box = self._build_pace()

        note = QLabel(
            "Cách chạy: app mở trang thêm sản phẩm trong trình duyệt của từng shop, tải ảnh, điền tên, mô tả, "
            "chọn <b>Ngành hàng</b> đã lưu trong sản phẩm (chưa có thì Shopee gợi ý / bạn chọn; lưu xong app nhớ), "
            "tự điền giá, kho, cân nặng, kích thước. "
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
        layout.addWidget(pace_box)
        layout.addWidget(note)
        layout.addWidget(buttons)

        self.selected_profile_ids: list[int] = []
        self.options: PostOptions | None = None
        self.price_value: int | None = None
        self.stock_value: int | None = None
        self.pace: pacing.PaceConfig | None = None
        self.allow_no_proxy = False

        self._estimate_timer = QTimer(self, singleShot=True, interval=250)
        self._estimate_timer.timeout.connect(self._update_estimate)
        self.table.itemChanged.connect(lambda _: self._estimate_timer.start())
        self.skip_saved.toggled.connect(lambda _: self._estimate_timer.start())
        self._update_estimate()

    # -------------------------------------------------------------- đăng theo nhịp
    def _build_pace(self) -> QGroupBox:
        box = QGroupBox("Đăng theo nhịp (giống người thật, tránh đăng dồn dập)")
        box.setCheckable(True)
        box.setChecked(self.db.get_setting("post_pace") == "1")
        self.pace_box = box
        self.per_day = QSpinBox()
        self.per_day.setRange(0, 500)
        self.per_day.setValue(self.db.get_int_setting("post_pace_per_day"))
        self.per_day.setSpecialValueText("không giới hạn")
        self.gap_min = QSpinBox()
        self.gap_max = QSpinBox()
        for sp, key in ((self.gap_min, "post_pace_gap_min"), (self.gap_max, "post_pace_gap_max")):
            sp.setRange(0, 240)
            sp.setSuffix(" phút")
            sp.setValue(self.db.get_int_setting(key))
        self.win_start = QTimeEdit()
        self.win_end = QTimeEdit()
        for te, key in ((self.win_start, "post_pace_start"), (self.win_end, "post_pace_end")):
            te.setDisplayFormat("HH:mm")
            t = pacing.parse_hhmm(self.db.get_setting(key), pacing.parse_hhmm("08:00", None))
            te.setTime(QTime(t.hour, t.minute))

        def row(*items):
            h = QHBoxLayout()
            for it in items:
                h.addWidget(QLabel(it) if isinstance(it, str) else it)
            h.addStretch(1)
            return h

        self.estimate = QLabel()
        self.estimate.setWordWrap(True)
        self.estimate.setStyleSheet("color: #6D28D9")
        form = QFormLayout(box)
        form.addRow("Mỗi shop tối đa", row(self.per_day, "lượt / ngày"))
        form.addRow("Nghỉ giữa 2 lượt (cùng shop)", row("từ", self.gap_min, "đến", self.gap_max,
                                                        "(ngẫu nhiên)"))
        form.addRow("Chỉ chạy trong khung giờ", row(self.win_start, "đến", self.win_end))
        form.addRow("", self.estimate)
        box.setToolTip("Lượt chưa tới giờ hiện \"Chờ đến giờ\" trong Theo dõi đăng. Mỗi shop một thứ tự sản phẩm "
                       "ngẫu nhiên. App cần đang mở thì lượt mới chạy (tắt app rồi mở lại vẫn chạy tiếp).")
        for w in (self.per_day, self.gap_min, self.gap_max):
            w.valueChanged.connect(lambda _: self._estimate_timer.start())
        for w in (self.win_start, self.win_end):
            w.timeChanged.connect(lambda _: self._estimate_timer.start())
        box.toggled.connect(lambda _: self._estimate_timer.start())
        return box

    def pace_config(self) -> pacing.PaceConfig:
        return pacing.PaceConfig(per_day=self.per_day.value(), gap_min=self.gap_min.value(),
                                 gap_max=self.gap_max.value(), start=self.win_start.time().toString("HH:mm"),
                                 end=self.win_end.time().toString("HH:mm"))

    def checked_ids(self) -> list[int]:
        return [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.table.rowCount())
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _update_estimate(self) -> None:
        if not self.pace_box.isChecked():
            self.estimate.setText("Tắt: các lượt chạy ngay cùng lúc (mỗi shop tối đa số tab ở trên).")
            return
        cfg = self.pace_config()
        problem = cfg.problem()
        ids = self.checked_ids()
        if problem:
            self.estimate.setText("⚠ " + problem)
        elif not ids:
            self.estimate.setText("Tích chọn shop để xem lịch dự kiến.")
        elif self._preview is not None:
            times = self._preview([p.id for p in self.products], ids, cfg, self.skip_saved.isChecked())
            now = datetime.now()
            if times:
                self.estimate.setText(f"Dự kiến {len(times)} lượt: {pacing.summarize(times, now)}. "
                                      f"Lượt cuối khoảng {pacing.when_text(max(times), now)}.")
            else:
                self.estimate.setText("Không có lượt nào cần đăng (đã đăng hết / đã có trong lịch chờ).")
        else:
            self.estimate.setText("")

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
        ids = self.checked_ids()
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
        pace = self.pace_config() if self.pace_box.isChecked() else None
        if pace is not None and pace.problem():
            QMessageBox.warning(self, "Đăng theo nhịp", pace.problem())
            return
        self.db.set_setting("post_pace", "1" if pace else "0")
        if pace is not None:
            for key, value in (("post_pace_per_day", pace.per_day), ("post_pace_gap_min", int(pace.gap_min)),
                               ("post_pace_gap_max", int(pace.gap_max)), ("post_pace_start", pace.start),
                               ("post_pace_end", pace.end)):
                self.db.set_setting(key, str(value))
        bad = [p.name for p in self.products if has_errors(validate(p, price, stock))]
        if bad:
            QMessageBox.warning(self, "Sản phẩm lỗi", "Các sản phẩm sau đang lỗi, hãy sửa trước:\n" + "\n".join(bad[:10]))
            return
        self.allow_no_proxy = False
        no_proxy = [p.name for p in self.profiles if p.id in ids and p.proxy is None]
        if pace is not None and no_proxy:
            ans = QMessageBox.question(
                self, "Shop chưa có proxy",
                f"{len(no_proxy)} shop chưa có proxy ({', '.join(no_proxy[:5])}).\n\n"
                "Khi tới giờ, app có được tự mở các shop này bằng IP thật của máy không?\n"
                "Chọn No: app chỉ đăng lên các shop này nếu lúc đó bạn đã tự mở profile.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No)
            if ans == QMessageBox.StandardButton.Cancel:
                return
            self.allow_no_proxy = ans == QMessageBox.StandardButton.Yes
        self.pace = pace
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
