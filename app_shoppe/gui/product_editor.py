"""Hộp thoại Thêm/Sửa sản phẩm, chia thành các mục nhỏ (tab dọc bên trái).

Mỗi mục có huy hiệu trạng thái (số lỗi / lưu ý / ✓). Ô nhập được kiểm tra ngay khi gõ:
dòng gợi ý dưới ô cho biết app sẽ hiểu giá trị thế nào (vd "0,5 kg" -> 500 g) hoặc báo lỗi.
Lỗi chỉ hiện đỏ sau khi bạn đã sửa ô đó, đã rời mục đó, hoặc đã bấm Lưu, để form trống
không bị đỏ cả trang ngay khi mở.
"""

from __future__ import annotations

import html
import random
import re
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImageReader, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import variants
from ..products import (
    ATTR_MAX,
    CERT_EXTS,
    CERT_FILES_MAX,
    CERT_NUMBER_MAX,
    DESC_MAX,
    DIM_UNITS,
    GALLERY_NEED,
    NAME_MAX,
    NAME_MIN,
    PRODUCT_LINES,
    Issue,
    NameIndex,
    NameMatch,
    Product,
    compose_description,
    compose_dimensions,
    guess_product_line,
    list_images,
    normalize_folder,
    normalize_category,
    normalize_shelf_life,
    parse_dimensions_cm,
    parse_int,
    parse_positive_number,
    parse_weight_grams,
    scan_videos,
    split_category,
    split_cert_files,
    split_dimensions,
    validate,
)
from ..shop_check import norm_name
from . import theme


@dataclass(frozen=True)
class Section:
    key: str
    title: str
    sub: str
    icon: str


SECTIONS = [
    Section("basic", "Thông tin cơ bản", "Tên, dòng sản phẩm, mô tả", "file"),
    Section("images", "Hình ảnh", "9 ảnh + video", "image"),
    Section("shipping", "Vận chuyển", "Trọng lượng, kích thước", "truck"),
    Section("sales", "Giá & kho hàng", "Giá, kho, SKU", "tag"),
    Section("detail", "Thông tin chi tiết", "Ngành hàng, thương hiệu...", "list"),
    Section("certificate", "Chứng từ sản phẩm", "Số chứng từ, tài liệu", "shield"),
]
SECTION_INDEX = {s.key: i for i, s in enumerate(SECTIONS)}

# ô (Issue.field) -> mục chứa ô đó
FIELD_SECTION = {
    "name": "basic", "description": "basic",
    "cover": "images", "gallery": "images", "video": "images",
    "weight": "shipping", "size": "shipping",
    "price": "sales", "stock": "sales",
    "attributes": "detail", "category": "detail",
    "certificate": "certificate",
}

ORIGIN_SUGGESTIONS = ["Việt Nam", "Trung Quốc", "Hàn Quốc", "Nhật Bản", "Thái Lan", "Đài Loan", "Mỹ",
                      "Pháp", "Đức", "Úc", "Malaysia", "Indonesia", "Singapore", "Ấn Độ"]
THUMB = 66          # cạnh ảnh thu nhỏ (px)
THUMB_COUNT = 8     # số ảnh thu nhỏ hiện mỗi thư mục


def _money(n: int) -> str:
    return f"{n:,}".replace(",", ".")


# ====================================================================== thành phần nhỏ
class _NavButton(QPushButton):
    """Một mục ở cột trái: icon, tên mục, dòng mô tả, huy hiệu trạng thái."""

    def __init__(self, number: int, section: Section):
        super().__init__()
        self.section = section
        self.number = number
        self.setObjectName("SectionButton")
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setToolTip(f"{section.title}  (Alt+{number})")

        self.mark = QFrame()
        self.mark.setObjectName("SectionMark")
        self.mark.setFixedWidth(3)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(20, 20)
        self.title = QLabel(section.title)
        self.title.setObjectName("SectionTitle")
        self.sub = QLabel(section.sub)
        self.sub.setObjectName("SectionSub")
        self.status = QLabel(str(number))
        self.status.setObjectName("NavStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setMinimumWidth(20)
        self.status.setFixedHeight(18)
        for w in (self.mark, self.icon_label, self.title, self.sub, self.status):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        texts = QVBoxLayout()
        texts.setSpacing(1)
        texts.addWidget(self.title)
        texts.addWidget(self.sub)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 8, 10, 8)
        row.setSpacing(10)
        row.addWidget(self.mark)
        row.addWidget(self.icon_label)
        row.addLayout(texts, 1)
        row.addWidget(self.status, 0, Qt.AlignmentFlag.AlignVCenter)
        self.set_active(False)
        self.set_status(0, 0, touched=False)

    def set_active(self, active: bool) -> None:
        self.setChecked(active)
        self.mark.setVisible(active)
        color = theme.PRIMARY if active else "#6B7280"
        self.icon_label.setPixmap(theme.icon(self.section.icon, color, 20).pixmap(20, 20))
        theme.set_kind(self.title, "active", active)

    def set_status(self, errors: int, warns: int, touched: bool) -> None:
        if not touched:
            text, kind, tip = str(self.number), "todo", "Chưa xem mục này"
        elif errors:
            text, kind, tip = f"{errors} lỗi", "error", "Cần sửa trước khi đăng"
        elif warns:
            text, kind, tip = f"{warns} lưu ý", "warn", "Đăng được, nhưng nên xem lại"
        else:
            text, kind, tip = "✓", "ok", "Đã đủ thông tin"
        self.status.setText(text)
        self.status.setToolTip(tip)
        theme.set_kind(self.status, "kind", kind)


class _Hint(QLabel):
    """Dòng chữ nhỏ dưới ô nhập: gợi ý, kết quả đọc giá trị, hoặc lỗi."""

    def __init__(self, text: str = ""):
        super().__init__(text)
        self.setObjectName("FieldHint")
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def show_text(self, text: str, kind: str = "") -> None:
        prefix = {"error": "✖ ", "warn": "⚠ ", "ok": "✓ "}.get(kind, "")
        self.setText(prefix + text)
        theme.set_kind(self, "kind", kind)


class _SpinPreview(QLabel):
    """Dòng báo mẫu {a|b}: số cách viết, độ dài, một ví dụ (bấm "Ví dụ khác" để xem cách viết khác)."""

    TIP_NAME = ("Mẹo: viết <b>{Trà|Trà thảo mộc}</b> để mỗi shop đăng một cách viết khác "
                "(Shopee dễ coi tên y hệt ở nhiều shop là đăng trùng).")
    TIP_DESC = "Mẹo: dùng <b>{a|b}</b> trong mô tả, thành phần, quy cách để mỗi shop một cách viết."

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        self.setObjectName("FieldHint")
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.linkActivated.connect(self._reroll)
        self._text = ""
        self._seed = 0

    def update_from(self, text: str) -> None:
        self._text = text
        self._render()

    def _reroll(self, _link: str = "") -> None:
        self._seed += 1
        if self.kind == "desc":
            sample = variants.render(self._text, random.Random(self._seed))
            QMessageBox.information(self.window(), "Ví dụ mô tả một shop sẽ đăng", sample[:3000])
            return
        self._render()

    def _render(self) -> None:
        si = variants.info(self._text)
        if si.error or si.count <= 1:
            self.setText(self.TIP_NAME if self.kind == "name" else self.TIP_DESC)
            return
        count = f"{si.count:,}".replace(",", ".") if si.count < 10 ** 9 else "rất nhiều"
        head = f"🔀 {count} cách viết, dài {si.min_len}–{si.max_len} ký tự."
        if self.kind == "name":
            sample = html.escape(variants.render(self._text, random.Random(self._seed)))
            self.setText(f"{head} Ví dụ: <i>{sample}</i> · <a href='more'>Ví dụ khác</a>")
        else:
            self.setText(f"{head} <a href='more'>Xem ví dụ</a>")


class _ThumbStrip(QWidget):
    """Hàng ảnh thu nhỏ của một thư mục (đọc ảnh đã thu nhỏ sẵn nên nhanh cả với ảnh lớn)."""

    def __init__(self):
        super().__init__()
        self.cells: list[QLabel] = []
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        for _ in range(THUMB_COUNT):
            cell = QLabel()
            cell.setObjectName("Thumb")
            cell.setFixedSize(THUMB, THUMB)
            cell.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(cell)
            self.cells.append(cell)
        row.addStretch(1)
        self.folder = None

    def show_folder(self, folder: str) -> None:
        folder = folder if folder and Path(folder).is_dir() else ""
        if folder == self.folder:
            return
        self.folder = folder
        files = list_images(folder) if folder else []
        for i, cell in enumerate(self.cells):
            cell.clear()
            cell.setToolTip("")
            if i >= len(files):
                continue
            more = len(files) - THUMB_COUNT
            if i == THUMB_COUNT - 1 and more > 0:
                cell.setText(f"+{more + 1}\nảnh")
                cell.setToolTip(f"Còn {more + 1} ảnh nữa trong thư mục")
                continue
            pix = _square_thumb(files[i], THUMB - 2, self.devicePixelRatioF())
            if pix is None:
                cell.setText("lỗi")
                cell.setToolTip(f"Không đọc được ảnh: {files[i].name}")
            else:
                cell.setPixmap(pix)
                cell.setToolTip(files[i].name)


def _square_thumb(path: Path, side: int, ratio: float) -> QPixmap | None:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    px = max(1, round(side * ratio))
    if size.isValid() and size.width() > 0 and size.height() > 0:
        scale = px / min(size.width(), size.height())
        reader.setScaledSize(QSize(max(px, round(size.width() * scale)), max(px, round(size.height() * scale))))
    img = reader.read()
    if img.isNull():
        return None
    x = max(0, (img.width() - px) // 2)
    y = max(0, (img.height() - px) // 2)
    pix = QPixmap.fromImage(img.copy(x, y, px, px))
    pix.setDevicePixelRatio(ratio)
    return pix


def _label(text: str, required: bool = False) -> QLabel:
    lab = QLabel(text + (f" <span style='color:{theme.PRIMARY}'>*</span>" if required else ""))
    lab.setObjectName("FieldLabel")
    lab.setContentsMargins(0, 7, 0, 0)
    return lab


def _stack(*items) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(4)
    for it in items:
        if isinstance(it, QWidget):
            lay.addWidget(it)
        else:
            lay.addLayout(it)
    return w


def _hint_row(hint: QLabel, counter: QLabel) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(8)
    row.addWidget(hint, 1)
    row.addWidget(counter, 0, Qt.AlignmentFlag.AlignTop)
    return row


def _info(text: str) -> QLabel:
    box = QLabel(text)
    box.setObjectName("InfoBox")
    box.setWordWrap(True)
    return box


def _form() -> QFormLayout:
    form = QFormLayout()
    form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(14)
    return form


# ====================================================================== hộp thoại
class ProductDialog(QDialog):
    """Thêm (product=None) hoặc sửa một sản phẩm.

    profiles: danh sách shop, nếu có thì mục Hình ảnh có nút xem thử 9 ảnh gắn khung.
    existing: các sản phẩm đã có trong danh sách, để cảnh báo khi trùng tên.
    """

    def __init__(self, parent, product: Product | None = None, profiles: list | None = None,
                 categories: list[str] | None = None, existing: list[Product] | None = None):
        super().__init__(parent)
        self.original = product
        self._names = NameIndex(existing or [])
        self.profiles = profiles
        self.categories = sorted({normalize_category(c) for c in (categories or []) if c and c.strip()})
        self.result_product: Product | None = None
        self.setWindowTitle("Sửa sản phẩm" if product else "Thêm sản phẩm")
        self.resize(960, 680)
        self.setMinimumSize(820, 560)

        self._current = 0
        self._touched: set[str] = set()       # mục đã rời đi (lỗi trong mục được tô đỏ)
        self._dirty: set[str] = set()          # ô người dùng đã sửa
        self._issues: list[Issue] = []
        self._loading = True
        self._timer = QTimer(self, singleShot=True, interval=250)
        self._timer.timeout.connect(self._revalidate)

        self.nav_buttons: list[_NavButton] = []
        self.pages = QStackedWidget()
        builders = {
            "basic": self._build_basic, "images": self._build_images, "shipping": self._build_shipping,
            "sales": self._build_sales, "detail": self._build_detail, "certificate": self._build_certificate,
        }
        for s in SECTIONS:
            self.pages.addWidget(self._page(s, builders[s.key]()))

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        body = QHBoxLayout()
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(16)
        body.addWidget(self._build_nav())
        body.addWidget(self.pages, 1)
        root.addLayout(body, 1)
        root.addWidget(self._build_footer())

        self._fill(product or Product())
        self._loading = False
        if product:
            # Sửa sản phẩm có sẵn: hiện lỗi ngay và mở tới mục có lỗi đầu tiên.
            self._touched = {s.key for s in SECTIONS}
        self._revalidate()
        start = 0
        if product:
            first = self._first_error_section()
            start = first if first is not None else 0
        self._go(start, focus=False)

        QShortcut(QKeySequence("Ctrl+PgDown"), self, activated=lambda: self._go(self._current + 1))
        QShortcut(QKeySequence("Ctrl+PgUp"), self, activated=lambda: self._go(self._current - 1))
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._save)
        for i in range(len(SECTIONS)):
            QShortcut(QKeySequence(f"Alt+{i + 1}"), self, activated=lambda i=i: self._go(i))

    # -------------------------------------------------------------- khung
    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("EditorHeader")
        ic = QLabel()
        ic.setPixmap(theme.icon("box", theme.PRIMARY, 26).pixmap(26, 26))
        ic.setFixedSize(40, 40)
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ic.setStyleSheet(f"background:{theme.PRIMARY_SOFT}; border-radius:10px;")
        title = QLabel(self.windowTitle())
        title.setObjectName("EditorTitle")
        self.subtitle = QLabel("Điền lần lượt từng mục bên trái. Ô có dấu * là bắt buộc để đăng được.")
        self.subtitle.setObjectName("EditorSubtitle")
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(title)
        texts.addWidget(self.subtitle)
        row = QHBoxLayout(header)
        row.setContentsMargins(20, 14, 20, 14)
        row.setSpacing(12)
        row.addWidget(ic)
        row.addLayout(texts, 1)
        return header

    def _build_nav(self) -> QWidget:
        nav = QFrame()
        nav.setObjectName("SectionNav")
        nav.setFixedWidth(244)
        lay = QVBoxLayout(nav)
        lay.setContentsMargins(6, 8, 6, 8)
        lay.setSpacing(2)
        for i, s in enumerate(SECTIONS):
            btn = _NavButton(i + 1, s)
            btn.clicked.connect(lambda _=False, i=i: self._go(i))
            lay.addWidget(btn)
            self.nav_buttons.append(btn)
        lay.addStretch(1)
        tip = QLabel(f"Alt+1…{len(SECTIONS)} chuyển mục · Ctrl+S lưu")
        tip.setObjectName("SectionSub")
        tip.setContentsMargins(10, 0, 0, 2)
        lay.addWidget(tip)
        return nav

    def _build_footer(self) -> QWidget:
        footer = QFrame()
        footer.setObjectName("EditorFooter")
        self.footer_icon = QLabel()
        self.footer_icon.setFixedSize(18, 18)
        self.footer_status = QLabel()
        self.footer_status.setObjectName("FooterStatus")
        cancel = QPushButton("Hủy")
        cancel.clicked.connect(self.reject)
        self.back_btn = QPushButton(theme.icon("chevron_left"), "Quay lại")
        self.back_btn.clicked.connect(lambda: self._go(self._current - 1))
        self.next_btn = QPushButton("Tiếp theo")
        self.next_btn.setIcon(theme.icon("chevron_right"))
        self.next_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.next_btn.clicked.connect(lambda: self._go(self._current + 1))
        self.save_btn = QPushButton(theme.icon("check", "#FFFFFF"), "Lưu sản phẩm")
        theme.mark_primary(self.save_btn)
        self.save_btn.clicked.connect(self._save)
        for b in (cancel, self.back_btn, self.next_btn):
            b.setAutoDefault(False)
        self.save_btn.setDefault(True)
        row = QHBoxLayout(footer)
        row.setContentsMargins(20, 12, 20, 12)
        row.setSpacing(8)
        row.addWidget(self.footer_icon)
        row.addWidget(self.footer_status, 1)
        row.addWidget(cancel)
        row.addSpacing(8)
        row.addWidget(self.back_btn)
        row.addWidget(self.next_btn)
        row.addWidget(self.save_btn)
        return footer

    def _page(self, section: Section, content: QWidget) -> QScrollArea:
        card = QFrame()
        card.setObjectName("PageCard")
        title = QLabel(section.title)
        title.setObjectName("PageTitle2")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 18, 22, 22)
        lay.setSpacing(4)
        lay.addWidget(title)
        desc = QLabel(self._page_desc(section.key))
        desc.setObjectName("PageDesc")
        desc.setWordWrap(True)
        lay.addWidget(desc)
        lay.addSpacing(14)
        lay.addWidget(content)
        lay.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(card)
        return scroll

    @staticmethod
    def _page_desc(key: str) -> str:
        return {
            "basic": "Nội dung hiển thị cho người mua. Mô tả đăng lên Shopee gồm Mô tả + Thành phần + Quy cách.",
            "images": "Mỗi lần đăng lên mỗi shop dùng đủ 9 ảnh, chọn ngẫu nhiên lại cho từng shop, "
                      "cắt vuông 1:1, gắn khung của shop và nén ≤ 2 MB.",
            "shipping": "Shopee dùng để tính phí vận chuyển. Trọng lượng là bắt buộc.",
            "sales": "Không bắt buộc. Để trống thì dùng giá/kho mặc định trong cửa sổ Đăng, hoặc tự nhập trên Shopee.",
            "detail": "App tự chọn đúng giá trị trong danh sách của Shopee; chưa có thì tự bấm "
                      "\"+ Thêm thuộc tính mới\" và gõ giá trị vào (tối đa 80 ký tự).",
            "certificate": "Không bắt buộc. Khi đăng, app bấm \"Thêm Chứng từ\" trên Shopee, điền Số chứng từ, "
                           "tải tài liệu, chọn \"Có hiệu lực vĩnh viễn\" rồi bấm Xác nhận - chỉ khi có đủ "
                           "cả số chứng từ và tài liệu.",
        }[key]

    # -------------------------------------------------------------- các mục
    def _edit(self, field: str, placeholder: str = "", max_len: int | None = None) -> QLineEdit:
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        if max_len:
            e.setMaxLength(max_len)
        e.textChanged.connect(lambda _=None, f=field: self._changed(f))
        return e

    def _text(self, field: str, height: int | None = None, min_height: int | None = None) -> QPlainTextEdit:
        t = QPlainTextEdit()
        t.setTabChangesFocus(True)
        if height:
            t.setFixedHeight(height)
        if min_height:
            t.setMinimumHeight(min_height)
        t.textChanged.connect(lambda f=field: self._changed(f))
        return t

    def _build_basic(self) -> QWidget:
        self.name = self._edit("name", "vd Trà thảo mộc ABC hộp 30 gói x 3g")
        self.name_hint = _Hint()
        self.name_count = _Hint()
        self.name_spin = _SpinPreview("name")
        self.desc = self._text("description", min_height=170)
        self.desc.setPlaceholderText("Công dụng, cách dùng, bảo quản...")
        self.desc_hint = _Hint()
        self.desc_count = _Hint()
        self.desc_spin = _SpinPreview("desc")
        self.ingredients = self._text("description", height=70)
        self.ingredients.setPlaceholderText("vd Hoa cúc, cỏ ngọt, cam thảo")
        self.pack = self._edit("description", "vd 30 gói x 3 gam")

        # Dòng sản phẩm: chọn đúng 1 (Trà / Cà phê / Ngũ cốc / Khác)
        self.line_group = QButtonGroup(self)
        self.line_group.setExclusive(True)
        self.line_buttons: dict[str, QRadioButton] = {}
        line_row = QHBoxLayout()
        line_row.setContentsMargins(0, 6, 0, 0)
        line_row.setSpacing(22)
        for line in PRODUCT_LINES:
            rb = QRadioButton(line)
            rb.setCursor(Qt.CursorShape.PointingHandCursor)
            self.line_group.addButton(rb)
            self.line_buttons[line] = rb
            line_row.addWidget(rb)
        line_row.addStretch(1)
        self.line_group.buttonClicked.connect(self._line_clicked)
        self._line_auto = False    # True: chưa tự chọn, app chọn theo tên đang gõ
        self.line_hint = _Hint()
        self.name.textChanged.connect(self._follow_name)

        form = _form()
        form.addRow(_label("Tên sản phẩm", True), _stack(self.name, _hint_row(self.name_hint, self.name_count),
                                                         self.name_spin))
        form.addRow(_label("Dòng sản phẩm", True), _stack(line_row, self.line_hint))
        form.addRow(_label("Mô tả", True), _stack(self.desc, _hint_row(self.desc_hint, self.desc_count),
                                                  self.desc_spin))
        form.addRow(_label("Thành phần"), _stack(self.ingredients, _Hint("Thêm vào cuối mô tả: \"Thành phần: ...\"")))
        form.addRow(_label("Quy cách hộp"), _stack(self.pack, _Hint("Thêm vào cuối mô tả: \"Quy cách: ...\"")))
        w = QWidget()
        w.setLayout(form)
        return w

    def _folder_card(self, title: str, sub: str, field: str, dialog_title: str, required: bool = True,
                     placeholder: str = r"vd D:\Anh san pham\Tra ABC"):
        card = QFrame()
        card.setObjectName("SubCard")
        star = f" <span style='color:{theme.PRIMARY}'>*</span>" if required else \
            " <span style='color:gray;font-weight:normal'>(không bắt buộc)</span>"
        head = QLabel(f"{title}{star}")
        head.setObjectName("SubCardTitle")
        sub_label = QLabel(sub)
        sub_label.setObjectName("FieldHint")
        edit = self._edit(field, placeholder)
        edit.setClearButtonEnabled(True)
        pick = QPushButton(theme.icon("folder"), "Chọn...")
        pick.setAutoDefault(False)
        pick.clicked.connect(lambda: self._browse(edit, dialog_title))
        open_btn = QPushButton(theme.icon("eye"), "")
        open_btn.setToolTip("Mở thư mục trong Windows Explorer")
        open_btn.setAutoDefault(False)
        open_btn.clicked.connect(lambda: self._open_folder(edit.text()))
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(edit, 1)
        row.addWidget(pick)
        row.addWidget(open_btn)
        hint = _Hint()
        strip = _ThumbStrip()
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(6)
        lay.addWidget(head)
        lay.addWidget(sub_label)
        lay.addSpacing(2)
        lay.addLayout(row)
        lay.addWidget(hint)
        lay.addWidget(strip)
        return card, edit, hint, strip, open_btn

    def _build_images(self) -> QWidget:
        cover_card, self.cover_folder, self.cover_hint, self.cover_strip, self.cover_open = self._folder_card(
            "Thư mục ảnh đại diện", "Ảnh 1 (ảnh bìa): lấy ngẫu nhiên 1 ảnh trong thư mục này.",
            "cover", "Chọn thư mục ảnh đại diện")
        gallery_card, self.folder, self.gallery_hint, self.gallery_strip, self.gallery_open = self._folder_card(
            "Thư mục ảnh sản phẩm", f"Ảnh 2–9: lấy ngẫu nhiên {GALLERY_NEED} ảnh không trùng nhau "
                                    f"(cần ít nhất {GALLERY_NEED} ảnh .jpg/.png).",
            "gallery", "Chọn thư mục ảnh sản phẩm (8 ảnh)")
        video_card, self.video_folder, self.video_hint, self.video_strip, self.video_open = self._folder_card(
            "Thư mục video", "Mỗi lần đăng lên mỗi shop lấy ngẫu nhiên 1 video trong thư mục này. "
                             "Shopee nhận video MP4, tối đa 30MB, dài 10–60 giây.",
            "video", "Chọn thư mục video", required=False, placeholder=r"vd D:\Video san pham\Tra ABC")
        self.video_strip.hide()
        self._video_cache: dict = {}
        self.preview_btn = QPushButton(theme.icon("image"), "Xem thử 9 ảnh với khung của shop...")
        self.preview_btn.setAutoDefault(False)
        self.preview_btn.clicked.connect(self._preview_images)
        self.preview_btn.setVisible(self.profiles is not None)
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.preview_btn)
        btn_row.addStretch(1)
        return _stack(cover_card, gallery_card, video_card, _info(
            "Có thể dùng chung một thư mục cho cả hai, khi đó thư mục cần ít nhất 9 ảnh. "
            "Khung ảnh đặt riêng cho từng shop ở trang Profile / Shop → Sửa."), btn_row)

    def _build_shipping(self) -> QWidget:
        self.weight = self._edit("weight", "vd 100 gam, 100g, 0,5 kg")
        self.weight_hint = _Hint()
        self.size_rong = self._dim_edit("vd 10")
        self.size_dai = self._dim_edit("vd 15")
        self.size_cao = self._dim_edit("vd 5")
        self.size_unit = QComboBox()
        self.size_unit.addItems(list(DIM_UNITS))
        self.size_unit.setFixedWidth(72)
        self.size_unit.currentIndexChanged.connect(lambda _=None: self._changed("size"))
        self.size_hint = _Hint()
        size_row = QHBoxLayout()
        size_row.setSpacing(6)
        for i, (caption, w) in enumerate((("Rộng", self.size_rong), ("Dài", self.size_dai),
                                          ("Cao", self.size_cao), ("Đơn vị", self.size_unit))):
            if i:
                sep = QLabel("×" if i < 3 else "")
                sep.setObjectName("FieldLabel")
                sep.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter)
                sep.setContentsMargins(0, 0, 0, 7)
                sep.setFixedWidth(12)
                size_row.addWidget(sep)
            cap = QLabel(caption)
            cap.setObjectName("SectionSub")
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(cap)
            col.addWidget(w)
            size_row.addLayout(col, 0 if w is self.size_unit else 1)
        form = _form()
        form.addRow(_label("Trọng lượng 1 hộp", True), _stack(self.weight, self.weight_hint))
        size_label = _label("Kích thước hộp")
        cap_h = QLabel("Rộng").sizeHint().height() + size_row.spacing() - 4
        size_label.setContentsMargins(0, 7 + cap_h, 0, 0)     # thẳng hàng với ô nhập (dưới chữ Rộng/Dài/Cao)
        form.addRow(size_label, _stack(size_row, self.size_hint))
        return _stack(form, _info("Nhập riêng từng ô <b>Rộng</b>, <b>Dài</b>, <b>Cao</b>, mặc định là cm. "
                                  "Đo bằng mm thì chọn đơn vị <b>mm</b>, app tự đổi sang cm khi đăng. "
                                  "Dán cả chuỗi \"10 x 15 x 5\" vào một ô thì app tự tách ra 3 ô."))

    def _dim_edit(self, placeholder: str) -> QLineEdit:
        e = self._edit("size", placeholder)
        e.textEdited.connect(lambda text, e=e: self._split_pasted_size(e, text))
        return e

    def _size_edits(self) -> tuple[QLineEdit, QLineEdit, QLineEdit]:
        return self.size_rong, self.size_dai, self.size_cao

    def _set_size(self, size_text: str) -> None:
        rong, dai, cao, unit = split_dimensions(size_text)
        for edit, val in zip(self._size_edits(), (rong, dai, cao)):
            edit.setText(val)
        self.size_unit.setCurrentText(unit)

    def _size_text(self) -> str:
        return compose_dimensions(*(e.text() for e in self._size_edits()), self.size_unit.currentText())

    def _split_pasted_size(self, edit: QLineEdit, text: str) -> None:
        """Gõ/dán '10 x 15 x 5' (có thể kèm cm/mm) vào một ô: tách ra đủ 3 ô."""
        if not re.search(r"\d\s*[xX×*]\s*\d", text):
            return
        rong, dai, cao, unit = split_dimensions(text)
        if not (rong and dai and cao):
            return
        if not re.search(r"\d\s*(cm|mm|m)\b", text, re.I):
            unit = self.size_unit.currentText()      # không ghi đơn vị: giữ đơn vị đang chọn
        self._set_size(compose_dimensions(rong, dai, cao, unit))
        self.size_cao.setFocus()
        self.size_cao.end(False)

    def _build_sales(self) -> QWidget:
        self.price = self._edit("price", "vd 125000")
        self.price_hint = _Hint()
        self.stock = self._edit("stock", "vd 50")
        self.stock_hint = _Hint()
        self.sku = self._edit("sku", "vd TRA-ABC")
        form = _form()
        form.addRow(_label("Giá (đ)"), _stack(self.price, self.price_hint))
        form.addRow(_label("Kho hàng"), _stack(self.stock, self.stock_hint))
        form.addRow(_label("SKU"), _stack(self.sku, _Hint("Mã quản lý nội bộ, không bắt buộc.")))
        w = QWidget()
        w.setLayout(form)
        return w

    def _build_category(self, form: QFormLayout) -> None:
        self.category = self._edit("category", "vd Thực phẩm và đồ uống > Đồ uống > Trà")
        self.category.setClearButtonEnabled(True)
        if self.categories:
            completer = QCompleter(self.categories, self)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            self.category.setCompleter(completer)
        self.category_hint = _Hint()
        lab = _label("Ngành hàng trên Shopee")
        lab.setContentsMargins(0, 8, 0, 0)
        form.addRow(lab, _stack(self.category, self.category_hint))

    def _show_category_hint(self) -> None:
        levels = split_category(self.category.text())
        if not levels:
            self.category_hint.show_text("Để trống: Shopee gợi ý theo tên (hoặc bạn chọn trong tab). Lưu xong lần đầu, "
                                         "app tự nhớ ngành hàng cho các lần đăng sau.")
        elif len(levels) == 1:
            self.category_hint.show_text(f"Chỉ có tên cấp cuối: app gõ \"{levels[0]}\" vào ô tìm kiếm ngành hàng và chọn "
                                         "kết quả khớp. Ghi đủ các cấp (cách nhau bằng >) để chọn chắc chắn hơn.", "warn")
        else:
            self.category_hint.show_text("App sẽ chọn: " + " › ".join(levels), "ok")

    def _build_detail(self) -> QWidget:
        specs = [
            ("brand", "Thương hiệu", "vd Trà Mộc Tâm",
             "Phải có sẵn trong danh sách Thương hiệu của Shopee. Để trống = dùng \"Thương hiệu chung\" "
             "trong cửa sổ Đăng sản phẩm."),
            ("origin", "Xuất xứ", "vd Việt Nam", "Gõ vài chữ để chọn nhanh."),
            ("shelf_life", "Hạn sử dụng", "vd 12 tháng (gõ 12 hoặc 1 năm cũng được)", ""),
            ("maker_name", "Tên tổ chức chịu trách nhiệm sản xuất", "vd Công ty TNHH ...",
             "Chưa có trên Shopee thì app tự thêm giá trị mới."),
            ("maker_address", "Địa chỉ tổ chức chịu trách nhiệm sản xuất", "vd 12 Nguyễn Trãi, Q.1, TP.HCM",
             "Chưa có trên Shopee thì app tự thêm giá trị mới."),
        ]
        form = _form()
        # nhãn dài (vd "Tên tổ chức chịu trách nhiệm sản xuất") nên đặt trên ô nhập
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setVerticalSpacing(6)
        self._build_category(form)
        self.attr_edits: dict[str, QLineEdit] = {}
        self.attr_hints: dict[str, _Hint] = {}
        self.attr_counts: dict[str, _Hint] = {}
        self.attr_defaults: dict[str, str] = {}
        for key, label, placeholder, hint in specs:
            edit = self._edit("attributes", placeholder)
            # không cắt cứng ở 80 ký tự để dữ liệu nhập từ Excel không bị mất; chỉ báo vượt quá
            self.attr_edits[key] = edit
            self.attr_hints[key] = _Hint(hint)
            self.attr_counts[key] = _Hint()
            self.attr_defaults[key] = hint
            lab = _label(label)
            lab.setContentsMargins(0, 8, 0, 0)
            form.addRow(lab, _stack(edit, _hint_row(self.attr_hints[key], self.attr_counts[key])))
        completer = QCompleter(ORIGIN_SUGGESTIONS, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.attr_edits["origin"].setCompleter(completer)
        self.brand = self.attr_edits["brand"]
        self.origin = self.attr_edits["origin"]
        self.shelf_life = self.attr_edits["shelf_life"]
        self.maker_name = self.attr_edits["maker_name"]
        self.maker_address = self.attr_edits["maker_address"]
        w = QWidget()
        w.setLayout(form)
        return w

    def _build_certificate(self) -> QWidget:
        self.cert_number = self._edit("certificate", "vd số hóa đơn VAT / hợp đồng / giấy phép", CERT_NUMBER_MAX)
        self.cert_number_hint = _Hint()
        self.cert_files = self._edit("certificate", r"vd D:\Chung tu\hoa_don.pdf; D:\Chung tu\giay_phep.jpg")
        self.cert_files.setClearButtonEnabled(True)
        pick = QPushButton(theme.icon("file"), "Chọn tệp...")
        pick.setAutoDefault(False)
        pick.clicked.connect(self._pick_cert_files)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.cert_files, 1)
        row.addWidget(pick)
        self.cert_files_hint = _Hint()
        form = _form()
        form.addRow(_label("Số chứng từ"), _stack(self.cert_number, self.cert_number_hint))
        form.addRow(_label("Tài liệu chứng từ"), _stack(row, self.cert_files_hint))
        return _stack(form, _info(
            f"Tối đa {CERT_FILES_MAX} tệp .jpg/.png/.pdf (hoặc chọn 1 thư mục chứa các tệp). "
            "Ngày hết hạn luôn chọn <b>Có hiệu lực vĩnh viễn</b>. Thiếu số chứng từ hoặc tài liệu thì app "
            "không mở popup Chứng từ và báo trong Theo dõi đăng."))

    def _pick_cert_files(self) -> None:
        current = split_cert_files(self.cert_files.text())
        start = str(current[0].parent) if current else ""
        files, _ = QFileDialog.getOpenFileNames(self, f"Chọn tài liệu chứng từ (tối đa {CERT_FILES_MAX} tệp)", start,
                                                "Chứng từ (*.jpg *.jpeg *.png *.pdf)")
        if files:
            self.cert_files.setText("; ".join(str(Path(f)) for f in files[:CERT_FILES_MAX]))
            if len(files) > CERT_FILES_MAX:
                QMessageBox.information(self, f"Tối đa {CERT_FILES_MAX} tệp",
                                        f"Shopee chỉ nhận {CERT_FILES_MAX} tệp, app giữ {CERT_FILES_MAX} tệp đầu.")

    # -------------------------------------------------------------- dòng sản phẩm
    def product_line(self) -> str:
        btn = self.line_group.checkedButton()
        return btn.text() if btn else ""

    def set_product_line(self, line: str) -> None:
        btn = self.line_buttons.get(line)
        if btn:
            btn.setChecked(True)
        self._show_line_hint()

    def _line_clicked(self, _btn=None) -> None:
        self._line_auto = False
        self._show_line_hint()
        self._changed("line")

    def _follow_name(self, text: str) -> None:
        if self._line_auto:
            self.set_product_line(guess_product_line(text))

    def _show_line_hint(self) -> None:
        if self._line_auto:
            self.line_hint.show_text(f"App chọn theo tên: {self.product_line()}. Bấm để chọn lại.")
        else:
            self.line_hint.show_text(f"Đã chọn: {self.product_line()}" if self.product_line()
                                     else "Chọn 1 trong 4 dòng.", "ok" if self.product_line() else "")

    # -------------------------------------------------------------- dữ liệu
    def _fill(self, p: Product) -> None:
        if self.original:
            self.subtitle.setText(p.name or "(chưa có tên)")
        self.name.setText(p.name)
        self.desc.setPlainText(p.description)
        self.ingredients.setPlainText(p.ingredients)
        self.pack.setText(p.pack_spec)
        self.cover_folder.setText(p.cover_folder)
        self.video_folder.setText(p.video_folder)
        self.folder.setText(p.image_folder)
        self.weight.setText(p.weight_text)
        self._set_size(p.size_text)
        self.price.setText("" if p.price is None else str(p.price))
        self.stock.setText("" if p.stock is None else str(p.stock))
        self.sku.setText(p.sku)
        self.brand.setText(p.brand)
        self.origin.setText(p.origin)
        self.shelf_life.setText(p.shelf_life)
        self.maker_name.setText(p.maker_name)
        self.maker_address.setText(p.maker_address)
        self.category.setText(p.category)
        self.cert_number.setText(p.cert_number)
        self.cert_files.setText(p.cert_files)
        # Chưa có dòng sản phẩm (sản phẩm mới): tự chọn theo tên cho tới khi bạn bấm chọn
        self._line_auto = p.product_line not in PRODUCT_LINES
        self.set_product_line(p.product_line if not self._line_auto else guess_product_line(p.name))

    def _collect(self) -> Product:
        """Sản phẩm theo nội dung đang nhập (bản sao, chưa đụng tới sản phẩm gốc)."""
        p = replace(self.original) if self.original else Product()
        p.name = self.name.text().strip()
        p.description = self.desc.toPlainText().strip()
        p.ingredients = self.ingredients.toPlainText().strip()
        p.pack_spec = self.pack.text().strip()
        p.image_folder = normalize_folder(self.folder.text())
        p.cover_folder = normalize_folder(self.cover_folder.text())
        p.video_folder = normalize_folder(self.video_folder.text())
        p.weight_text = self.weight.text().strip()
        p.size_text = self._size_text()
        p.price = parse_int(self.price.text())
        p.stock = parse_int(self.stock.text())
        p.sku = self.sku.text().strip()
        p.brand = self.brand.text().strip()
        p.origin = self.origin.text().strip()
        p.shelf_life = self.shelf_life.text().strip()
        p.maker_name = self.maker_name.text().strip()
        p.maker_address = self.maker_address.text().strip()
        p.category = normalize_category(self.category.text())
        p.cert_number = self.cert_number.text().strip()
        p.cert_files = "; ".join(normalize_folder(x) for x in self.cert_files.text().split(";") if x.strip())
        p.product_line = self.product_line() or guess_product_line(p.name)
        return p

    def same_name_products(self) -> list[NameMatch]:
        """Sản phẩm khác trong danh sách trùng tên đang nhập (không tính chính sản phẩm đang sửa)."""
        return self._names.find(self.name.text(), self.original.id if self.original else None)

    def issues(self) -> list[Issue]:
        """Lỗi/lưu ý của nội dung đang nhập (gồm cả kiểm tra riêng của hộp thoại)."""
        p = self._collect()
        issues = validate(p)
        for field, edit, label in (("price", self.price, "Giá"), ("stock", self.stock, "Kho hàng")):
            text = edit.text().strip()
            if text and parse_int(text) is None:
                issues = [i for i in issues if i.field != field]
                issues.append(Issue("error", f"{label} phải là số: {text!r}", field=field))
        size_vals = [(name, e.text().strip()) for name, e in zip(("Rộng", "Dài", "Cao"), self._size_edits())]
        if any(v for _, v in size_vals):
            bad = [f"{name} {v!r}" for name, v in size_vals if v and parse_positive_number(v) is None]
            empty = [name for name, v in size_vals if not v]
            msgs = []
            if bad:
                msgs.append("Phải là số lớn hơn 0: " + ", ".join(bad))
            if empty:
                msgs.append("Chưa nhập " + ", ".join(empty))
            if msgs:
                issues = [i for i in issues if i.field != "size"]
                issues.append(Issue("warn", " · ".join(msgs) + " (kích thước sẽ bỏ trống)", field="size"))
        same = self.same_name_products()
        if same:
            m = same[0]
            more = f" và {len(same) - 1} sản phẩm khác" if len(same) > 1 else ""
            text = (f"Có thể trùng tên khi đăng: \"{m.wording}\" cũng là cách viết của sản phẩm ID {m.product.id}{more}"
                    if m.wording else f"Tên này đã có trong danh sách: sản phẩm ID {m.product.id}{more}")
            issues.append(Issue("warn", text, field="name"))
        if not p.weight_text:
            issues = [i for i in issues if i.field != "weight"]
            issues.append(Issue("error", "Chưa nhập trọng lượng 1 hộp (bắt buộc)", field="weight"))
        return issues

    # -------------------------------------------------------------- kiểm tra trực tiếp
    def _changed(self, field: str) -> None:
        if self._loading:
            return
        self._dirty.add(field)
        self._timer.start()

    def _shown(self, field: str) -> bool:
        """Có tô lỗi cho ô này chưa (đã sửa ô, đã rời mục, hoặc đã bấm Lưu)."""
        return field in self._dirty or FIELD_SECTION.get(field) in self._touched

    def _revalidate(self) -> None:
        self._issues = self.issues()
        by_field: dict[str, list[Issue]] = {}
        for i in self._issues:
            by_field.setdefault(i.field, []).append(i)

        def apply(field: str, hint: _Hint, ok_text: str, neutral: str, ok: bool) -> None:
            found = by_field.get(field, [])
            errs = [i for i in found if i.level == "error"]
            warns = [i for i in found if i.level == "warn"]
            if found and self._shown(field):
                pick = errs or warns
                hint.show_text(" · ".join(i.message for i in pick), "error" if errs else "warn")
            elif ok:
                hint.show_text(ok_text, "ok")
            else:
                hint.show_text(neutral)

        p = self._collect()
        # Thông tin cơ bản
        ni = variants.info(p.name)
        lo, n = ni.min_len, ni.max_len
        apply("name", self.name_hint, "Tên hợp lệ", f"Nên gồm tên + công dụng + quy cách, {NAME_MIN}–{NAME_MAX} ký tự.",
              NAME_MIN <= lo and n <= NAME_MAX and not ni.error)
        self.name_count.show_text((f"{lo}–{n}" if lo != n else f"{n}") + f"/{NAME_MAX}",
                                  "error" if n > NAME_MAX else "")
        self.name_spin.update_from(p.name)
        composed = compose_description(p.description, p.ingredients, p.pack_spec)
        di = variants.info(composed)
        full = di.max_len
        apply("description", self.desc_hint, "Mô tả hợp lệ (đã gồm Thành phần, Quy cách)",
              "Mô tả đăng lên Shopee = Mô tả + Thành phần + Quy cách.",
              bool(p.description) and full <= DESC_MAX and not di.error)
        self.desc_count.show_text(f"{_money(full)}/{_money(DESC_MAX)}", "error" if full > DESC_MAX else "")
        self.desc_spin.update_from(composed)

        # Hình ảnh
        for field, hint, folder, what, strip, open_btn in (
                ("cover", self.cover_hint, p.cover_folder, "mỗi lần đăng chọn ngẫu nhiên 1 ảnh", self.cover_strip,
                 self.cover_open),
                ("gallery", self.gallery_hint, p.image_folder, f"mỗi lần đăng chọn ngẫu nhiên {GALLERY_NEED} ảnh",
                 self.gallery_strip, self.gallery_open)):
            is_dir = bool(folder) and Path(folder).is_dir()
            count = len(list_images(folder)) if is_dir else 0
            apply(field, hint, f"{count} ảnh .jpg/.png - {what}", "Chọn thư mục chứa ảnh .jpg/.png.",
                  is_dir and count > 0)
            open_btn.setEnabled(is_dir)
            if self.pages.currentIndex() == SECTION_INDEX["images"]:
                strip.show_folder(folder)
        self.preview_btn.setEnabled(not any(i.field in ("cover", "gallery") and i.level == "error"
                                            for i in self._issues))
        # Video (không bắt buộc)
        vfolder = p.video_folder
        v_is_dir = bool(vfolder) and Path(vfolder).is_dir()
        self.video_open.setEnabled(v_is_dir)
        if not vfolder:
            self.video_hint.show_text("Để trống nếu không đăng video.")
        elif not v_is_dir:
            self.video_hint.show_text("Không thấy thư mục này - sẽ đăng không có video.", "warn")
        else:
            try:
                key = (vfolder, Path(vfolder).stat().st_mtime_ns)
            except OSError:
                key = (vfolder, 0)
            if key not in self._video_cache:
                self._video_cache = {key: scan_videos(vfolder)}
            good, bad = self._video_cache[key]
            skipped = ("; bỏ qua " + ", ".join(f"{f.name} ({why})" for f, why in bad[:2])
                       + (" ..." if len(bad) > 2 else "")) if bad else ""
            if good:
                self.video_hint.show_text(f"{len(good)} video hợp lệ - mỗi lần đăng chọn ngẫu nhiên 1{skipped}",
                                          "warn" if bad else "ok")
            else:
                self.video_hint.show_text("Không có video MP4 hợp lệ (≤30MB, 10–60 giây) - sẽ đăng không có video"
                                          + skipped, "warn")

        # Vận chuyển
        g = parse_weight_grams(p.weight_text)
        apply("weight", self.weight_hint, f"Shopee sẽ nhận: {_money(g)} g" if g else "",
              "Bắt buộc. Mặc định là gam nếu không ghi đơn vị.", g is not None)
        dims = parse_dimensions_cm(p.size_text) if p.size_text else None
        apply("size", self.size_hint,
              f"Shopee sẽ nhận: Rộng {dims[0]} × Dài {dims[1]} × Cao {dims[2]} cm" if dims else "",
              "Nhập đủ 3 ô Rộng, Dài, Cao. Để trống cả 3 thì bạn tự nhập trên Shopee.", dims is not None)

        # Giá & kho
        apply("price", self.price_hint, f"{_money(p.price)} đ" if p.price is not None else "",
              "Để trống: dùng giá mặc định khi đăng, hoặc tự nhập trên Shopee.", p.price is not None)
        apply("stock", self.stock_hint, f"{_money(p.stock)} sản phẩm" if p.stock is not None else "",
              "Để trống: dùng kho mặc định khi đăng, hoặc tự nhập trên Shopee.", p.stock is not None)

        # Thông tin chi tiết: báo theo từng ô
        self._show_category_hint()
        for key, edit in self.attr_edits.items():
            length = len(edit.text().strip())
            over = length > ATTR_MAX
            self.attr_counts[key].show_text(f"{length}/{ATTR_MAX}", "error" if over else "")
            hint = self.attr_hints[key]
            if over:
                hint.show_text(f"Dài quá: Shopee chỉ cho nhập tối đa {ATTR_MAX} ký tự", "warn")
            elif key == "shelf_life" and edit.text().strip():
                hint.show_text(f"Shopee sẽ nhận: {normalize_shelf_life(edit.text())}", "ok")
            elif key == "shelf_life":
                hint.show_text("Gõ \"12\" hoặc \"1 năm\", app tự đổi thành \"12 tháng\".")
            else:
                hint.show_text(self.attr_defaults[key])

        # Chứng từ sản phẩm
        files = p.certificate_files()
        good = [f for f in files if f.is_file() and f.suffix.lower() in CERT_EXTS]
        number_len = len(p.cert_number)
        if p.cert_number and not files:
            self.cert_number_hint.show_text(f"{number_len}/{CERT_NUMBER_MAX} · Thêm tài liệu thì app mới điền chứng từ",
                                            "warn")
        elif p.cert_number:
            self.cert_number_hint.show_text(f"{number_len}/{CERT_NUMBER_MAX}", "ok")
        else:
            self.cert_number_hint.show_text("Để trống nếu sản phẩm không cần chứng từ.")
        cert_errs = [i.message for i in by_field.get("certificate", []) if "tệp" in i.message]
        if cert_errs:
            self.cert_files_hint.show_text(" · ".join(cert_errs), "warn")
        elif good:
            self.cert_files_hint.show_text(f"{len(good)} tệp sẽ được tải lên: " + ", ".join(f.name for f in good[:3]),
                                           "ok" if p.cert_number else "warn")
        else:
            self.cert_files_hint.show_text(f"Tối đa {CERT_FILES_MAX} tệp .jpg/.png/.pdf, cách nhau bằng dấu ;")

        # Huy hiệu từng mục + chân trang
        for btn in self.nav_buttons:
            key = btn.section.key
            mine = [i for i in self._issues if FIELD_SECTION.get(i.field) == key]
            errs = sum(1 for i in mine if i.level == "error")
            btn.set_status(errs, len(mine) - errs, touched=key in self._touched or any(
                f in self._dirty for f, s in FIELD_SECTION.items() if s == key))
        errors = [i for i in self._issues if i.level == "error"]
        warns = [i for i in self._issues if i.level == "warn"]
        if errors:
            text = f"Còn {len(errors)} mục cần hoàn thành thì mới đăng được"
            kind, ic = ("error" if self._touched >= {s.key for s in SECTIONS} else "warn"), "alert"
        elif warns:
            text, kind, ic = f"Sẵn sàng đăng · {len(warns)} lưu ý nên xem lại", "ok", "check"
        else:
            text, kind, ic = "Sẵn sàng đăng", "ok", "check"
        color = {"error": theme.PILLS["danger"][0], "warn": theme.PILLS["warning"][0],
                 "ok": theme.PILLS["success"][0]}[kind]
        self.footer_icon.setPixmap(theme.icon(ic, color, 18).pixmap(18, 18))
        self.footer_status.setText(text)
        self.footer_status.setToolTip("\n".join(f"• {i.message}" for i in errors + warns))
        theme.set_kind(self.footer_status, "kind", kind)

    def _first_error_section(self) -> int | None:
        for i, s in enumerate(SECTIONS):
            if any(FIELD_SECTION.get(x.field) == s.key and x.level == "error" for x in self._issues):
                return i
        return None

    # -------------------------------------------------------------- điều hướng
    def current_section(self) -> str:
        return SECTIONS[self._current].key

    def _go(self, index: int, focus: bool = True) -> None:
        if not 0 <= index < len(SECTIONS):
            return
        if index != self._current:
            self._touched.add(SECTIONS[self._current].key)
        self._current = index
        self.pages.setCurrentIndex(index)
        for i, btn in enumerate(self.nav_buttons):
            btn.set_active(i == index)
        self.back_btn.setEnabled(index > 0)
        self.next_btn.setEnabled(index < len(SECTIONS) - 1)
        if SECTIONS[index].key == "images":
            self.cover_strip.show_folder(normalize_folder(self.cover_folder.text()))
            self.gallery_strip.show_folder(normalize_folder(self.folder.text()))
        self._revalidate()
        if focus:
            first = {"basic": self.name, "images": self.cover_folder, "shipping": self.weight,
                     "sales": self.price, "detail": self.brand,
                     "certificate": self.cert_number}[SECTIONS[index].key]
            first.setFocus()

    # -------------------------------------------------------------- hành động
    def _browse(self, edit: QLineEdit, title: str) -> None:
        d = QFileDialog.getExistingDirectory(self, title, normalize_folder(edit.text()))
        if d:
            edit.setText(str(Path(d)))

    def _open_folder(self, text: str) -> None:
        folder = normalize_folder(text)
        if folder and Path(folder).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _preview_images(self) -> None:
        from .image_widgets import ImagePreviewDialog

        p = self._collect()
        ImagePreviewDialog(self, p, self.profiles or []).exec()

    def _confirm_same_name(self, name: str) -> bool:
        """Tên mới nhập trùng sản phẩm đã có: hỏi trước khi lưu. True = lưu tiếp."""
        if self.original and norm_name(name) == norm_name(self.original.name):
            return True            # sửa sản phẩm cũ mà không đổi tên: đã có lưu ý dưới ô Tên, không hỏi lại
        same = self.same_name_products()
        if not same:
            return True
        lines = []
        for m in same[:5]:
            p = m.product
            extra = [x for x in (p.product_line, p.pack_spec, f"SKU {p.sku}" if p.sku else "") if x]
            lines.append(f"• ID {p.id}: {p.name}" + (f" ({', '.join(extra)})" if extra else "")
                         + (f"\n   Cách viết trùng: {m.wording}" if m.wording else ""))
        if len(same) > 5:
            lines.append(f"• ... và {len(same) - 5} sản phẩm khác")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Trùng tên sản phẩm")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("Danh sách đã có sản phẩm trùng tên này:")
        box.setInformativeText("\n".join(lines))
        keep = box.addButton("Vẫn lưu" if self.original else "Vẫn thêm", QMessageBox.ButtonRole.AcceptRole)
        fix = box.addButton("Sửa tên", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(fix)
        box.setEscapeButton(fix)
        box.exec()
        return box.clickedButton() is keep

    def _save(self) -> None:
        self._timer.stop()
        p = self._collect()
        if not p.name:
            self._go(SECTION_INDEX["basic"])
            self._dirty.add("name")
            self._revalidate()
            QMessageBox.warning(self, "Thiếu thông tin", "Hãy nhập tên sản phẩm.")
            self.name.setFocus()
            return
        if not self._confirm_same_name(p.name):
            self._dirty.add("name")
            self._go(SECTION_INDEX["basic"])
            self.name.selectAll()
            return
        self._touched = {s.key for s in SECTIONS}
        self._revalidate()
        errors = [i.message for i in self._issues if i.level == "error"]
        if errors:
            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Warning)
            box.setWindowTitle("Sản phẩm còn lỗi")
            box.setText("Sản phẩm sẽ chưa đăng được cho đến khi sửa:")
            box.setInformativeText("• " + "\n• ".join(errors))
            keep = box.addButton("Vẫn lưu", QMessageBox.ButtonRole.AcceptRole)
            fix = box.addButton("Sửa tiếp", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(fix)
            box.exec()
            if box.clickedButton() is not keep:
                first = self._first_error_section()
                if first is not None:
                    self._go(first)
                return
        self.result_product = p
        self.accept()

