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
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

from .. import pacing, variants
from ..db import Database, Profile
from ..products import Product, has_errors, parse_int, validate
from ..remote_config import LOCKED_TIP
from ..shopee_poster import PostOptions
from . import theme
from .posting import variation_from_settings
from .product_editor import ProductDialog  # noqa: F401  (Thêm/Sửa sản phẩm, chia mục)
from .widgets import lock_managed, managed_note


def _buttons(dialog, ok_text="Lưu") -> QDialogButtonBox:
    b = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    b.button(QDialogButtonBox.StandardButton.Ok).setText(ok_text)
    theme.mark_primary(b.button(QDialogButtonBox.StandardButton.Ok))
    b.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
    b.rejected.connect(dialog.reject)
    return b


class PostDialog(QDialog):
    """Chọn shop (profile) để đăng các sản phẩm đã chọn."""

    def __init__(self, parent, db: Database, products: list[Product], profiles: list[Profile],
                 is_open, saved_pairs: set[tuple[int, int]], preselect: list[int] | None = None,
                 preview=None, multi_content: bool = True):
        super().__init__(parent)
        self.db = db
        self.multi_content = multi_content      # False: gói không có nhiều tên / mô tả
        self.products = products
        self.profiles = profiles
        self._preview = preview   # (product_ids, profile_ids, PaceConfig, skip_saved) -> list[datetime]
        self.setWindowTitle("Đăng sản phẩm lên shop")
        self.resize(820, 600)

        info = QLabel(f"Đăng {len(products)} sản phẩm")
        info.setObjectName("PageTitle")

        self.table = QTableWidget(len(profiles), 5)
        self.table.setHorizontalHeaderLabels(["", "Tên shop", "Nhóm", "Trình duyệt", "Đã có trên shop"])
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.table.setShowGrid(False)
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

        pace_box = self._build_pace()

        note = QLabel(
            "Cách chạy: app mở trang thêm sản phẩm trong trình duyệt của từng shop, tải ảnh, điền tên, mô tả, "
            "chọn <b>Ngành hàng</b> đã lưu trong sản phẩm (chưa có thì Shopee gợi ý / bạn chọn; lưu xong app nhớ), "
            "tự điền giá, kho, cân nặng, kích thước. "
            "App chọn Thương hiệu theo ô trên. Bạn kiểm tra thuộc tính bắt buộc còn lại (xuất xứ, hạn sử dụng...) "
            "rồi bấm Lưu."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #555")

        var_box = self._build_variation()

        buttons = _buttons(self, "Bắt đầu đăng")
        buttons.accepted.connect(self._ok)

        opt_page = QWidget()
        opt_lay = QVBoxLayout(opt_page)
        opt_lay.addLayout(form)
        opt_lay.addWidget(note)
        opt_lay.addStretch(1)
        shop_page = QWidget()
        shop_lay = QVBoxLayout(shop_page)
        shop_lay.addLayout(quick)
        shop_lay.addWidget(self.table, 1)
        self.option_tabs = QTabWidget()
        self.option_tabs.addTab(shop_page, "Chọn shop")
        self.option_tabs.addTab(opt_page, "Tùy chọn")
        self.option_tabs.addTab(pace_box, "Nhịp đăng")
        self.option_tabs.addTab(var_box, "Nội dung theo shop")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        layout.addWidget(info)
        layout.addWidget(self.option_tabs, 1)
        layout.addWidget(self._lock_managed())
        layout.addWidget(self.estimate)
        layout.addWidget(buttons)

        self.selected_profile_ids: list[int] = []
        self.options: PostOptions | None = None
        self.price_value: int | None = None
        self.stock_value: int | None = None
        self.pace: pacing.PaceConfig | None = None
        self.allow_no_proxy = False
        self.variation_value: variants.Variation | None = None

        self._estimate_timer = QTimer(self, singleShot=True, interval=250)
        self._estimate_timer.timeout.connect(self._update_estimate)
        self.table.itemChanged.connect(lambda _: self._estimate_timer.start())
        self.skip_saved.toggled.connect(lambda _: self._estimate_timer.start())
        self._update_estimate()

    def _lock_managed(self) -> QLabel:
        """Khóa các ô người bán phần mềm đặt bắt buộc."""
        managed = (("post_default_price", self.default_price), ("post_default_stock", self.default_stock),
                   ("post_brand", self.brand), ("post_tabs_per_profile", self.tabs_spin),
                   ("post_check_existing", self.check_existing), ("post_auto_save", self.auto_save),
                   ("post_save_mode", self.save_mode), ("post_pace_per_day", self.per_day),
                   ("post_pace_gap_min", self.gap_min, self.gap_max), ("post_pace_start", self.win_start, self.win_end),
                   ("post_var_spin", self.var_spin), ("post_var_shuffle", self.var_shuffle),
                   ("post_var_price_pct", self.var_pct), ("post_var_price_round", self.var_round))
        lock_managed(self.db, *managed)
        if "post_pace" in self.db.locked_settings:
            # Khóa riêng ô tích, không khóa cả khung vì các ô bên trong có thể vẫn được đổi
            on = self.pace_box.isChecked()
            self.pace_box.toggled.connect(lambda now: now != on and self.pace_box.setChecked(on))
            self.pace_box.setToolTip(LOCKED_TIP)
        return managed_note(self.db, "post_pace", *(m[0] for m in managed))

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
        hint = QLabel("Lượt chưa tới giờ hiện \"Chờ đến giờ\" trong Theo dõi đăng. Mỗi shop đăng các sản phẩm theo "
                      "thứ tự ngẫu nhiên. App cần đang mở thì lượt mới chạy (tắt rồi mở lại app vẫn chạy tiếp).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #555")
        form.addRow(hint)
        box.setToolTip("Lượt chưa tới giờ hiện \"Chờ đến giờ\" trong Theo dõi đăng. Mỗi shop một thứ tự sản phẩm "
                       "ngẫu nhiên. App cần đang mở thì lượt mới chạy (tắt app rồi mở lại vẫn chạy tiếp).")
        for w in (self.per_day, self.gap_min, self.gap_max):
            w.valueChanged.connect(lambda _: self._estimate_timer.start())
        for w in (self.win_start, self.win_end):
            w.timeChanged.connect(lambda _: self._estimate_timer.start())
        box.toggled.connect(lambda _: self._estimate_timer.start())
        return box

    # -------------------------------------------------------------- nội dung theo shop
    def _build_variation(self) -> QWidget:
        page = QWidget()
        cur = variation_from_settings(self.db)
        self.var_spin = QCheckBox("Mỗi shop một tên, mô tả khác nhau (các bộ nội dung của kho, mẫu {a|b})"
                                  + ("" if self.multi_content else " - cần gói VIP"))
        self.var_spin.setChecked(cur.spin and self.multi_content)
        self.var_spin.setEnabled(self.multi_content)
        self.var_spin.setToolTip("Vd tên \"{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|30 túi lọc}\": shop này đăng "
                                 "\"Trà Mộc Tâm 30 túi lọc\", shop kia \"Trà thảo mộc Mộc Tâm hộp 30 gói\"...\n"
                                 "Cùng sản phẩm, cùng shop thì luôn ra cùng một cách viết.\n"
                                 "Tắt: dùng cách viết đầu tiên của mỗi {a|b}.")
        self.var_shuffle = QCheckBox("Đảo thứ tự các dòng gạch đầu dòng trong mô tả (cụm từ 3 dòng trở lên)")
        self.var_shuffle.setChecked(cur.shuffle_bullets)
        self.var_shuffle.setToolTip("Dòng bắt đầu bằng -, +, •, ✓, ✔, 🌿... đứng liền nhau. Danh sách đánh số "
                                    "1. 2. 3. thì giữ nguyên thứ tự.")
        self.var_pct = QDoubleSpinBox()
        self.var_pct.setRange(0, 20)
        self.var_pct.setSingleStep(0.5)
        self.var_pct.setDecimals(1)
        self.var_pct.setSuffix(" %")
        self.var_pct.setSpecialValueText("giữ nguyên giá")
        self.var_pct.setValue(cur.price_pct)
        self.var_round = QComboBox()
        for v in (100, 500, 1000, 5000):
            self.var_round.addItem(f"{v:,}đ".replace(",", "."), v)
        self.var_round.setCurrentIndex(max(0, self.var_round.findData(cur.price_round)))
        price_row = QHBoxLayout()
        for w in (QLabel("Giá chênh ngẫu nhiên ±"), self.var_pct, QLabel("làm tròn tới"), self.var_round):
            price_row.addWidget(w)
        price_row.addStretch(1)
        self.var_stats = QLabel()
        self.var_stats.setWordWrap(True)
        self.var_stats.setStyleSheet("color: #555")
        preview_btn = QPushButton("Xem trước nội dung từng shop...")
        preview_btn.clicked.connect(self._preview_content)
        lay = QVBoxLayout(page)
        lay.addWidget(self.var_spin)
        lay.addWidget(self.var_shuffle)
        lay.addLayout(price_row)
        lay.addWidget(self.var_stats)
        btn_row = QHBoxLayout()
        btn_row.addWidget(preview_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        lay.addStretch(1)
        many = sum(1 for p in self.products if len(p.contents()) > 1)
        spun = sum(1 for p in self.products if variants.has_spin(p.name))
        spun_desc = sum(1 for p in self.products if variants.has_spin(p.full_description()))
        if not self.multi_content:
            self.var_stats.setText("Gói hiện tại dùng một tên, một mô tả cho mọi shop.")
        elif many:
            self.var_stats.setText(f"{many}/{len(self.products)} sản phẩm có nhiều bộ tên, mô tả từ kho: các shop lần "
                                   "lượt dùng từng bộ. Bấm Xem trước để xem shop nào dùng tên nào.")
        elif spun or spun_desc:
            self.var_stats.setText(f"{spun}/{len(self.products)} sản phẩm có mẫu {{a|b}} trong tên, "
                                   f"{spun_desc}/{len(self.products)} trong mô tả. Viết mẫu trong cửa sổ Sửa sản phẩm.")
        else:
            self.var_stats.setText("⚠ Các sản phẩm này chưa có mẫu {a|b}: mọi shop sẽ đăng cùng một tên. Đăng y hệt lên "
                                   "nhiều shop dễ bị Shopee coi là đăng trùng. Viết mẫu trong cửa sổ Sửa sản phẩm, vd "
                                   "\"{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|30 túi lọc}\".")
        return page

    def variation(self) -> variants.Variation:
        return variants.Variation(spin=self.var_spin.isChecked(), shuffle_bullets=self.var_shuffle.isChecked(),
                                  price_pct=self.var_pct.value(), price_round=int(self.var_round.currentData()))

    def _preview_content(self) -> None:
        ids = self.checked_ids()
        if not ids:
            QMessageBox.information(self, "Xem trước", "Hãy tích chọn shop cần đăng.")
            return
        names = {p.id: p.name for p in self.profiles}
        price = parse_int(self.default_price.text())
        ContentPreviewDialog(self, self.products, [(i, names.get(i, f"#{i}")) for i in ids], self.variation(),
                             price).exec()

    def pace_config(self) -> pacing.PaceConfig:
        return pacing.PaceConfig(per_day=self.per_day.value(), gap_min=self.gap_min.value(),
                                 gap_max=self.gap_max.value(), start=self.win_start.time().toString("HH:mm"),
                                 end=self.win_end.time().toString("HH:mm"))

    def checked_ids(self) -> list[int]:
        return [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in range(self.table.rowCount())
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _show_tab(self, title: str) -> None:
        """Mở tab có chỗ cần sửa."""
        for i in range(self.option_tabs.count()):
            if self.option_tabs.tabText(i).startswith(title):
                self.option_tabs.setCurrentIndex(i)

    def _update_estimate(self) -> None:
        chosen = len(self.checked_ids())
        self.option_tabs.setTabText(0, f"Chọn shop ({chosen})" if chosen else "Chọn shop")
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
            self._show_tab("Chọn shop")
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
            self._show_tab("Nhịp đăng")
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
        var = self.variation()
        if self.multi_content:      # ô bị khóa theo gói thì giữ nguyên lựa chọn cũ của người dùng
            self.db.set_setting("post_var_spin", "1" if var.spin else "0")
        for key, value in (("post_var_shuffle", "1" if var.shuffle_bullets else "0"),
                           ("post_var_price_pct", f"{var.price_pct:g}"), ("post_var_price_round", str(var.price_round))):
            self.db.set_setting(key, value)
        self.variation_value = var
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


class ContentPreviewDialog(QDialog):
    """Xem trước tên / giá / mô tả mà từng shop sẽ đăng (theo mẫu {a|b} và các tùy chọn nội dung)."""

    MAX_ROWS = 500

    def __init__(self, parent, products: list[Product], shops: list[tuple[int, str]], var: variants.Variation,
                 default_price: int | None = None):
        super().__init__(parent)
        self.setWindowTitle("Xem trước nội dung từng shop")
        self.resize(980, 620)
        self.rows: list[tuple[str, str, str, str]] = []
        for product in products:
            base = product.price if product.price else default_price
            for pid, shop in shops:
                if len(self.rows) >= self.MAX_ROWS:
                    break
                price = variants.price_for(base, product.id, pid, var)
                name, desc = variants.product_content(product, pid, var)
                self.rows.append((shop, name,
                                  f"{price:,}".replace(",", ".") if price else "",
                                  desc))
        names = [r[1] for r in self.rows]
        dup = len(names) - len(set(names))
        head = QLabel(f"{len(self.rows)} lượt, {len(set(names))} tên khác nhau"
                      + (f" ({dup} lượt trùng tên với lượt khác - thêm cách viết {{a|b}} để khác nhau hơn)"
                         if dup else "") + ". Chọn một dòng để xem mô tả.")
        head.setWordWrap(True)
        self.table = QTableWidget(len(self.rows), 3)
        self.table.setHorizontalHeaderLabels(["Shop", "Tên đăng lên Shopee", "Giá"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        for r, (shop, name, price, _) in enumerate(self.rows):
            for c, v in enumerate((shop, name, price)):
                self.table.setItem(r, c, QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.desc = QPlainTextEdit()
        self.desc.setReadOnly(True)
        self.table.currentCellChanged.connect(lambda r, *_: self.desc.setPlainText(
            self.rows[r][3] if 0 <= r < len(self.rows) else ""))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.table)
        split.addWidget(self.desc)
        split.setSizes([600, 380])
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.button(QDialogButtonBox.StandardButton.Close).setText("Đóng")
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(head)
        lay.addWidget(split, 1)
        lay.addWidget(box)
        if self.rows:
            self.table.selectRow(0)
