"""Tab Sản phẩm: nhập Excel, kiểm tra, đăng lên shop."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import learn, library
from ..account import UNLIMITED
from .. import products as prod
from ..shopee_poster import config_path, load_config
from .dialogs import ask_yes_no
from .posting import PostRequest
from . import theme
from .library_dialogs import LibraryProductDialog, media_text
from .product_dialogs import PostDialog, ProductDialog
from .widgets import ActionBar, EmptyState, StatsBar

COLUMNS = ["ID", "Tên sản phẩm", "Dòng SP", "Quy cách", "Ảnh ĐD/khác", "Cân nặng", "Kích thước (cm)", "Giá", "Kho", "SKU",
           "Kiểm tra", "Đã đăng"]
(C_ID, C_NAME, C_LINE, C_PACK, C_IMG, C_WEIGHT, C_SIZE, C_PRICE, C_STOCK, C_SKU, C_CHECK,
 C_POSTED) = range(len(COLUMNS))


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

        tb = ActionBar(self)
        tb.add("Nhập Excel", self.import_excel, "import", "Thêm sản phẩm từ file .xlsx", primary=True)
        tb.addSeparator()
        tb.add("Thêm", self.add_product, "plus", "Thêm một sản phẩm bằng tay")
        self.act_edit = tb.add("Sửa", self.edit_product, "edit")
        self.act_delete = tb.add("Xóa", self.delete_products, "trash")
        tb.add("Kiểm tra lại", self.refresh, "refresh", "Đọc lại thư mục ảnh và kiểm tra dữ liệu")
        tb.addSeparator()
        self.act_folder = tb.add("Thư mục ảnh", self.open_image_folder, "folder")
        self.act_preview = tb.add("Xem thử ảnh", self.preview_images, "image",
                                  "Xem 9 ảnh sẽ đăng: cắt 1:1, gắn khung của shop, chọn ngẫu nhiên")
        tb.addSeparator()
        self.act_post = tb.add("Đăng lên shop...", self.post_selected, "send", "Đăng các sản phẩm đang chọn",
                               primary=True)
        tb.add("Theo shop", self.show_shop_status, "store",
               "Sản phẩm nào đã đăng / chưa đăng lên shop nào, nhật ký đăng, xuất Excel")
        tb.addSeparator()
        tools = [
            tb.make("Lưu file Excel mẫu...", self.save_template, "file", "Lưu file Excel mẫu để điền sản phẩm"),
            None,
            tb.make("Chụp cấu trúc trang", self.diagnose, "camera",
                    "Lưu ảnh chụp và cấu trúc trang Shopee đang mở, để chỉnh lại cách điền khi Shopee đổi giao diện"),
            tb.make("File cấu hình form", self.open_config, "code"),
            None,
            tb.make("Học từ extension", self.learn_from_extension, "learn",
                    "Nhập file ghi thao tác từ extension Chrome để app điền form giống cách bạn làm"),
            tb.make("Thư mục extension", self.open_extension_folder, "plug",
                    "Mở thư mục extension để cài vào Chrome (chrome://extensions → Tải tiện ích đã giải nén)"),
        ]
        tb.add_menu("Công cụ", "tools", tools, "Công cụ khi Shopee đổi giao diện, extension học thao tác")

        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm theo tên, SKU, quy cách...")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(theme.icon("search", theme.MUTED), QLineEdit.ActionPosition.LeadingPosition)
        self.search.textChanged.connect(self.apply_filter)
        self.summary = StatsBar()
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.summary)
        # Đặt cạnh ô tìm kiếm: thanh công cụ đã đầy, thêm nút sẽ đẩy "Đăng lên shop" vào menu ẩn
        self.act_sync = None
        if getattr(main, "account", None) is not None:
            self.act_sync = QPushButton(theme.icon("cloud"), " Đồng bộ kho")
            self.act_sync.setToolTip("Lấy sản phẩm trong kho được chia sẻ cho tài khoản này")
            self.act_sync.clicked.connect(self.sync_library)
            top.addWidget(self.act_sync)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(36)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(True)
        self.table.setItemDelegateForColumn(C_CHECK, theme.PillDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        header.setSortIndicator(C_ID, Qt.SortOrder.AscendingOrder)
        for col, w in ((C_ID, 50), (C_NAME, 300), (C_LINE, 80), (C_PACK, 120), (C_IMG, 100), (C_WEIGHT, 84),
                       (C_SIZE, 120),
                       (C_PRICE, 90), (C_STOCK, 60), (C_SKU, 100), (C_CHECK, 200)):
            self.table.setColumnWidth(col, w)
        self.table.doubleClicked.connect(lambda _: self.edit_product())
        self.table.itemSelectionChanged.connect(self._update_actions)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)

        self.empty = EmptyState(self.table, "box", "Chưa có sản phẩm",
                                "Bấm Nhập Excel để thêm nhiều sản phẩm cùng lúc. Chưa có file? "
                                "Vào Công cụ → Lưu file Excel mẫu để lấy mẫu có sẵn các cột.",
                                "Nhập Excel", self.import_excel)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(tb)
        layout.addLayout(top)
        layout.addWidget(self.table)

        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(500)
        self._refresh_timer.timeout.connect(self.refresh_posted)
        main.posting.job_changed.connect(lambda _: self._refresh_timer.start())
        main.posting.product_learned.connect(lambda _: self.refresh())
        self.refresh()

    # ------------------------------------------------------------------ bảng
    def _menu(self, pos) -> None:
        menu = QMenu(self)
        if not self.selected_ids():
            return
        for a in (self.act_post, self.act_preview, None, self.act_edit, self.act_folder, None, self.act_delete):
            if a is None:
                menu.addSeparator()
            else:
                menu.addAction(a)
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
                C_LINE: it(p.product_line),
                C_PACK: it(p.pack_spec),
                C_IMG: it("Kho" if p.remote_id else f"{n_cover}/{n_img}"),
                C_WEIGHT: it(f"{weight} g" if weight else p.weight_text),
                C_SIZE: it("x".join(map(str, dims)) if dims else p.size_text),
                C_PRICE: it(f"{p.price:,}".replace(",", ".") if p.price else ""),
                C_STOCK: it("" if p.stock is None else p.stock),
                C_SKU: it(p.sku),
                C_POSTED: it(sort=posted.get(p.id, 0)),
            }
            if errors:
                check = it("✖ " + errors[0] + (f" (+{len(errors) - 1})" if len(errors) > 1 else ""))
                theme.set_pill(check, "danger")
            elif warns:
                check = it(f"⚠ {len(warns)} lưu ý")
                theme.set_pill(check, "warning")
            else:
                check = it("✔ Sẵn sàng")
                theme.set_pill(check, "success")
            tip = []
            if errors:
                tip += ["Lỗi:"] + [f"- {e}" for e in errors]
            if warns:
                tip += ["Lưu ý:"] + [f"- {w}" for w in warns]
            check.setToolTip("\n".join(tip))
            cells[C_CHECK] = check
            cells[C_NAME].setToolTip(p.full_description()[:800])
            if p.remote_id:
                n = len(p.contents())
                cells[C_IMG].setToolTip(f"Từ kho: {media_text(p)}" + (f"; {n} bộ tên, mô tả" if n > 1 else "")
                                        + ". App tự tải khi đăng.")
            cells[C_LINE].setToolTip("Ngành hàng Shopee: " + (p.category or "chưa có (lưu xong lần đầu app tự nhớ)"))
            for col, item in cells.items():
                self.table.setItem(row, col, item)
        self.table.setSortingEnabled(True)
        self.refresh_posted()
        self.apply_filter()
        self.summary.set_stats([("sản phẩm", len(self.products), None)]
                               + ([("đang lỗi", n_err, "danger")] if n_err else []))
        self.empty.set_shown(not self.products)
        self._update_actions()

    def refresh_posted(self) -> None:
        posts = self.db.shop_posts()
        shops: dict[int, list[str]] = {}
        for (product_id, _pid), rec in posts.items():
            mark = "✔" if rec["status"] == "posted" else "●"
            shops.setdefault(product_id, []).append(f"{mark} {rec['profile_name']}")
        n_shops = len(self.main.profiles)
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            item = self.table.item(r, C_POSTED)
            have = sorted(shops.get(pid, []))
            item.setData(Qt.ItemDataRole.DisplayRole, len(have))
            missing = n_shops - len(have)
            item.setToolTip(("Đã có trên " + str(len(have)) + " shop:\n" + "\n".join(have[:30]) if have
                             else "Chưa có trên shop nào")
                            + (f"\nCòn {missing} shop chưa đăng" if have and missing > 0 else "")
                            + "\n(✔ app đã đăng, ● có sẵn trên shop) - xem chi tiết: nút Theo shop")

    def apply_filter(self) -> None:
        text = self.search.text().strip().lower()
        for r in range(self.table.rowCount()):
            pid = int(self.table.item(r, C_ID).data(Qt.ItemDataRole.UserRole))
            p = self.products.get(pid)
            hay = f"{p.name} {p.sku} {p.pack_spec} {p.product_line} {p.category}".lower() if p else ""
            self.table.setRowHidden(r, bool(text) and text not in hay)

    def _update_actions(self) -> None:
        n = len(self.selected_ids())
        self.act_edit.setEnabled(n == 1)
        self.act_folder.setEnabled(n == 1 and not self.products[self.selected_ids()[0]].remote_id)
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
        # Trùng tên với danh sách, hoặc với dòng phía trên trong cùng file
        names = prod.NameIndex(self.db.list_products())
        dup: list[tuple[prod.Product, prod.NameMatch]] = []
        for p in result.products:
            found = names.find(p.name)
            if found:
                dup.append((p, found[0]))
            names.add(p)
        msg = f"Đọc được {len(result.products)} sản phẩm."
        n_bad = sum(1 for p in result.products if prod.has_errors(prod.validate(p)))
        if n_bad:
            msg += f"\n{n_bad} sản phẩm còn lỗi (vd thiếu ảnh) - vẫn nhập, sửa sau được."
        if result.errors:
            msg += "\n\nBỏ qua:\n" + "\n".join(result.errors[:8])
        skip_dup = False
        if dup:
            msg += f"\n\n⚠ {len(dup)} sản phẩm trùng tên:\n" + "\n".join(
                f"• {p.name} (" + (f"đã có, ID {m.product.id}" if m.product.id else "trùng dòng khác trong file") + ")"
                for p, m in dup[:8])
            if len(dup) > 8:
                msg += f"\n• ... và {len(dup) - 8} sản phẩm khác"
            ok, skip_dup = ask_yes_no(self, "Nhập Excel", msg + "\n\nNhập vào danh sách?",
                                      "Bỏ qua các sản phẩm trùng tên")
        else:
            ok, _ = ask_yes_no(self, "Nhập Excel", msg + "\n\nNhập vào danh sách?")
        if not ok:
            return
        added = 0
        skip = {id(p) for p, _ in dup} if skip_dup else set()
        for p in result.products:
            if id(p) in skip:
                continue
            self.db.add_product(p)
            added += 1
        self.refresh()
        self.main.status(f"Đã nhập {added} sản phẩm từ Excel"
                         + (f", bỏ qua {len(skip)} sản phẩm trùng tên" if skip else ""))

    def save_template(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Lưu file Excel mẫu", "mau_san_pham.xlsx", "Excel (*.xlsx)")
        if path:
            prod.write_template(path)
            self.main.status(f"Đã lưu file mẫu: {path}")

    def _profiles_for_preview(self) -> list:
        """Danh sách shop cho nút "Xem thử 9 ảnh" trong hộp thoại sản phẩm."""
        return sorted(self.main.profiles.values(), key=lambda p: (p.group_name, p.name))

    def _categories(self) -> list[str]:
        """Ngành hàng đã dùng ở các sản phẩm khác (gợi ý khi gõ trong cửa sổ sản phẩm)."""
        return sorted({p.category for p in self.db.list_products() if p.category})

    def add_product(self) -> None:
        dlg = ProductDialog(self, profiles=self._profiles_for_preview(), categories=self._categories(),
                            existing=self.db.list_products())
        if dlg.exec() and dlg.result_product:
            self.db.add_product(dlg.result_product)
            self.refresh()

    # ------------------------------------------------------------------ kho dùng chung
    def sync_library(self) -> None:
        ctl = self.main.account
        if self.act_sync is None or not self.act_sync.isEnabled() or not ctl.logged_in:
            return
        self.act_sync.setEnabled(False)
        self.main.status("Đang đồng bộ kho sản phẩm...", 0)

        def done(items, error):
            self.act_sync.setEnabled(True)
            if error is not None:
                self.main.status("")
                if error.blocking:
                    ctl.lock(str(error))
                else:
                    QMessageBox.warning(self, "Đồng bộ kho", str(error))
                return
            if not ctl.logged_in:
                return
            result = library.sync(self.db, items, ctl.limits)
            self.refresh()
            self.main.status(result.text(), 15000)
            synced = getattr(self.main, "library_synced", None)
            if synced:
                synced()

        ctl.run(lambda: library.fetch_products(ctl.client), done)

    def _edit_library_product(self, product) -> None:
        dlg = LibraryProductDialog(self, product)
        if dlg.exec() and dlg.result_product:
            self.db.update_product(dlg.result_product)
            self.refresh()

    def edit_product(self) -> None:
        ids = self.selected_ids()
        if len(ids) != 1:
            return
        product = self.db.get_product(ids[0])
        if product.remote_id:
            self._edit_library_product(product)
            return
        dlg = ProductDialog(self, self.db.get_product(ids[0]), self._profiles_for_preview(),
                            categories=self._categories(), existing=self.db.list_products())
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

    def show_shop_status(self, shop_id: int | None = None) -> None:
        from .shop_status import ShopStatusDialog

        profiles = sorted(self.main.profiles.values(), key=lambda p: (p.group_name, p.name))
        if not profiles:
            QMessageBox.information(self, "Theo shop", "Chưa có profile/shop nào. Hãy thêm ở tab Profile.")
            return
        products = list(self.db.list_products())
        ShopStatusDialog(self, self.db, products, profiles, on_post=self.post_products,
                         shop_id=shop_id if isinstance(shop_id, int) else None).exec()
        self.refresh_posted()

    def post_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            QMessageBox.information(self, "Đăng sản phẩm", "Hãy chọn sản phẩm cần đăng trong bảng.")
            return
        self.post_products(ids)

    def post_products(self, ids: list[int], profile_id: int | None = None) -> None:
        """Mở cửa sổ Đăng cho các sản phẩm; profile_id: tích sẵn shop đó."""
        items = [p for p in (self.db.get_product(i) for i in ids) if p is not None]
        profiles = sorted(self.main.profiles.values(), key=lambda p: (p.group_name, p.name))
        if not profiles:
            QMessageBox.information(self, "Đăng sản phẩm", "Chưa có profile/shop nào. Hãy thêm ở tab Profile.")
            return
        if hasattr(self.main, "allowed_profile_ids"):
            allowed = self.main.allowed_profile_ids()
            profiles = [p for p in profiles if p.id in allowed]
        limits = getattr(self.main, "limits", UNLIMITED)
        dlg = PostDialog(self, self.db, items, profiles, self.main.browser.is_open, self.db.saved_pairs(),
                         preselect=[profile_id] if profile_id is not None else None,
                         preview=self.main.posting.preview, multi_content=limits.multi_content)
        if not dlg.exec():
            return
        req = PostRequest(items, dlg.selected_profile_ids, dlg.price_value, dlg.stock_value,
                          dlg.options, dlg.skip_saved.isChecked(), pace=dlg.pace, allow_no_proxy=dlg.allow_no_proxy,
                          variation=dlg.variation_value)
        created, skipped = self.main.posting.start(req)
        if req.pace is not None:
            from datetime import datetime

            from .. import pacing

            msg = f"Đã xếp lịch {created} lượt đăng"
            if created:
                msg += f" ({pacing.summarize(self.main.posting.last_plan, datetime.now())})"
        else:
            msg = f"Đã tạo {created} lượt đăng"
        if skipped:
            msg += f", bỏ qua {skipped} lượt đã đăng / đã có trong lịch chờ"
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
        product = self.db.get_product(ids[0])
        load = None
        if product.remote_id:
            ctl = getattr(self.main, "account", None)
            if ctl is None or not ctl.logged_in:
                QMessageBox.information(self, "Xem thử ảnh", "Cần đăng nhập tài khoản để tải ảnh từ kho.")
                return
            client, limits = ctl.client, ctl.limits

            shop = self.db.any_allowed_shop()     # máy chủ chỉ đưa ảnh kho cho shop đã khai

            def load(cancelled):
                return library.prepare(client, product, limits, cancelled=cancelled, with_video=False, shop=shop).plan

        ImagePreviewDialog(self, product, profiles, load).exec()
