"""Giao diện chung: màu, stylesheet, bộ icon vẽ bằng SVG, ô trạng thái dạng "pill"."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QStyle, QStyledItemDelegate, QStyleOptionViewItem

ASSETS = Path(__file__).resolve().parent.parent / "assets"

# ---------------------------------------------------------------- màu
PRIMARY = "#EE5A2A"
PRIMARY_HOVER = "#D94A1C"
PRIMARY_SOFT = "#FFF1EB"
TEXT = "#1F2430"
MUTED = "#6B7280"
BORDER = "#E3E6EB"
BG = "#F4F5F8"
SURFACE = "#FFFFFF"
SIDEBAR = "#1A1E29"
SIDEBAR_HOVER = "#262B38"
SIDEBAR_TEXT = "#C9CED8"

# loại pill: (chữ, nền)
PILLS = {
    "success": ("#15803D", "#DCFCE7"),
    "danger": ("#B91C1C", "#FEE2E2"),
    "warning": ("#B45309", "#FEF3C7"),
    "info": ("#1D4ED8", "#DBEAFE"),
    "purple": ("#6D28D9", "#EDE9FE"),
    "neutral": ("#4B5563", "#F1F2F5"),
    "brown": ("#7C5A4A", "#F3ECE8"),
    "teal": ("#0F766E", "#CCFBF1"),
}
PILL_ROLE = Qt.ItemDataRole.UserRole + 40

GREEN = QColor(PILLS["success"][0])
RED = QColor(PILLS["danger"][0])
ORANGE = QColor(PILLS["warning"][0])

# ---------------------------------------------------------------- icon (nét 2px, khung 24x24)
_ICONS = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "edit": '<path d="M4 20h4L18.5 9.5a2.1 2.1 0 0 0-3-3L5 17v3z"/><path d="M13.5 7.5l3 3"/>',
    "trash": '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    "play": '<path d="M7 4.5v15l12.5-7.5z" fill="{c}"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="{c}"/>',
    "close_all": '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "import": '<path d="M12 4v11M7 10l5 5 5-5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    "export": '<path d="M12 15V4M7 9l5-5 5 5M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
    "file": '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/>',
    "archive": '<rect x="3" y="4" width="18" height="4" rx="1"/><path d="M5 8v11a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V8M10 12h4"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "settings": '<path d="M4 6h9M17 6h3M15 4v4M4 12h3M11 12h9M9 10v4M4 18h11M19 18h1M17 16v4"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.3-5.7"/><path d="M20 4v4h-4"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/>'
             '<path d="M21 15l-5-5L5 21"/>',
    "send": '<path d="M21 3L10 14"/><path d="M21 3l-7 18-4-7-7-4z"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "ban": '<circle cx="12" cy="12" r="9"/><path d="M5.6 5.6l12.8 12.8"/>',
    "clear": '<path d="M3 6h12M3 12h8M3 18h8M15 14l6 6M21 14l-6 6"/>',
    "store": '<path d="M4 9l1.5-5h13L20 9"/><path d="M4 9h16a2.7 2.7 0 0 1-5.3 0 2.7 2.7 0 0 1-5.4 0A2.7 2.7 0 0 1 4 9z"/>'
             '<path d="M5 12v8h14v-8M10 20v-5h4v5"/>',
    "box": '<path d="M21 8l-9-5-9 5 9 5z"/><path d="M3 8v8l9 5 9-5V8M12 13v8"/>',
    "activity": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10.2A4.3 4.3 0 0 1 12 7a4.3 4.3 0 0 1 7.5 2.8C19.5 15.4 12 20 12 20z"/>'
             '<path d="M7.5 12h2.5l1.2-2 1.8 4 1.2-2h2.3"/>',
    "update": '<path d="M12 12v9M8 17l4 4 4-4"/><path d="M20 16.6A5 5 0 0 0 18 7h-1.3A8 8 0 1 0 4 15.3"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-5M12 8h.01"/>',
    "camera": '<path d="M4 7h3l2-3h6l2 3h3a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z"/>'
              '<circle cx="12" cy="13" r="4"/>',
    "code": '<path d="M8 4H7a2 2 0 0 0-2 2v4l-2 2 2 2v4a2 2 0 0 0 2 2h1M16 4h1a2 2 0 0 1 2 2v4l2 2-2 2v4a2 2 0 0 1-2 2h-1"/>',
    "learn": '<path d="M2 9l10-5 10 5-10 5z"/><path d="M6 11v5c3 2.5 9 2.5 12 0v-5M22 9v5"/>',
    "plug": '<path d="M9 2v5M15 2v5M6 7h12v4a6 6 0 0 1-12 0zM12 17v5"/>',
    "tools": '<circle cx="5" cy="12" r="1.6" fill="{c}"/><circle cx="12" cy="12" r="1.6" fill="{c}"/>'
             '<circle cx="19" cy="12" r="1.6" fill="{c}"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "link": '<path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
    "check": '<path d="M5 12l5 5L20 7"/>',
    "alert": '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>',
    "github": '<path d="M9 19c-4 1.5-4-2-6-2.5M15 21v-3.5a3 3 0 0 0-1-2.5c3 0 6-1.5 6-6.5a5 5 0 0 0-1.3-3.5'
              ' 4.7 4.7 0 0 0-.1-3.5s-1.2-.3-3.6 1.3a12.3 12.3 0 0 0-6.4 0C6.2 2.2 5 2.5 5 2.5a4.7 4.7 0 0 0-.1 3.5'
              'A5 5 0 0 0 3.6 9.5c0 5 3 6.5 6 6.5a3 3 0 0 0-1 2.5V21"/>',
    "tag": '<path d="M3 12V4a1 1 0 0 1 1-1h8l9 9-9 9z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    "truck": '<path d="M2 6h12v10H2zM14 10h4l3 3v3h-7z"/><circle cx="6.5" cy="17.5" r="1.8"/>'
             '<circle cx="17.5" cy="17.5" r="1.8"/>',
    "list": '<path d="M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"/>',
    "chevron_left": '<path d="M15 5l-7 7 7 7"/>',
    "chevron_right": '<path d="M9 5l7 7-7 7"/>',
    "cloud": '<path d="M7 18a4.5 4.5 0 0 1-.6-9A6 6 0 0 1 18 8.6 4.7 4.7 0 0 1 17.5 18z"/><path d="M12 11v5M9.8 13.8L12 16l2.2-2.2"/>',
    "users": '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6.5 6.5 0 0 1 3.5 6"/>',
}
_cache: dict[tuple[str, str, int], QIcon] = {}


def _svg(name: str, color: str) -> bytes:
    body = _ICONS[name].replace("{c}", color)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>').encode()


def _pixmap(name: str, color: str, size: int) -> QPixmap:
    ratio = 2
    pm = QPixmap(size * ratio, size * ratio)
    pm.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(_svg(name, color)))
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p, QRectF(0, 0, size * ratio, size * ratio))
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(name: str, color: str = "#3B4252", size: int = 18) -> QIcon:
    key = (name, color, size)
    if key not in _cache:
        ic = QIcon()
        ic.addPixmap(_pixmap(name, color, size), QIcon.Mode.Normal)
        ic.addPixmap(_pixmap(name, "#B8BDC7", size), QIcon.Mode.Disabled)
        _cache[key] = ic
    return _cache[key]


def app_icon() -> QIcon:
    ic = QIcon()
    for f in ("app.ico", "app.png"):
        p = ASSETS / f
        if p.exists():
            ic.addFile(str(p))
    return ic


def app_pixmap(size: int) -> QPixmap:
    return QPixmap(str(ASSETS / "app.png")).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


# ---------------------------------------------------------------- pill
def set_pill(item, kind: str | None) -> None:
    """Đánh dấu một ô bảng hiển thị dạng pill (chỉ có tác dụng ở cột có PillDelegate)."""
    item.setData(PILL_ROLE, kind)
    if kind in PILLS:
        item.setForeground(QColor(PILLS[kind][0]))


class PillDelegate(QStyledItemDelegate):
    """Vẽ chữ trong ô thành nhãn bo tròn có màu theo trạng thái."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        kind = index.data(PILL_ROLE)
        text = index.data(Qt.ItemDataRole.DisplayRole)
        if kind not in PILLS or not text:
            super().paint(painter, option, index)
            return
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

        fg, bg = PILLS[kind]
        font = QFont(opt.font)
        font.setPointSizeF(max(7.5, font.pointSizeF() - 0.5))
        font.setWeight(QFont.Weight.DemiBold)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(font)
        fm = painter.fontMetrics()
        rect = opt.rect.adjusted(6, 0, -6, 0)
        h = fm.height() + 6
        label = fm.elidedText(str(text), Qt.TextElideMode.ElideRight, rect.width() - 16)
        w = min(rect.width(), fm.horizontalAdvance(label) + 18)
        pill = QRectF(rect.left(), rect.center().y() - h / 2 + 1, w, h)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(pill, h / 2, h / 2)
        painter.setPen(QColor(fg))
        painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, label)
        painter.restore()

    def sizeHint(self, option, index):  # noqa: N802
        s = super().sizeHint(option, index)
        return QSize(s.width() + 18, s.height())


# ---------------------------------------------------------------- stylesheet
CHECK_SVG = (ASSETS / "check.svg").as_posix()
DOWN_SVG = (ASSETS / "chevron-down.svg").as_posix()
UP_SVG = (ASSETS / "chevron-up.svg").as_posix()
QSS = f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {SIDEBAR}; color: white; border: none; padding: 6px 8px; border-radius: 4px; }}

/* ---- thanh điều hướng trái */
#SideBar {{ background: {SIDEBAR}; }}
#SideBar QLabel {{ color: {SIDEBAR_TEXT}; background: transparent; }}
#BrandName {{ color: white; font-size: 15px; font-weight: 700; }}
#BrandSub {{ color: #8B93A5; font-size: 11px; }}
#SideSection {{ color: #8B93A5; font-size: 12px; padding: 12px 4px 4px 14px; }}
#NavButton {{
    color: {SIDEBAR_TEXT}; background: transparent; border: none; border-radius: 8px;
    text-align: left; padding: 9px 12px; font-size: 13px;
}}
#NavButton:hover {{ background: {SIDEBAR_HOVER}; color: white; }}
#NavButton:checked {{ background: {PRIMARY}; color: white; font-weight: 600; }}
#NavBadge {{
    background: {PRIMARY}; color: white; border-radius: 9px; font-size: 10px; font-weight: 700;
    padding: 1px 6px; min-width: 6px;
}}
#NavButton:checked #NavBadge {{ background: white; color: {PRIMARY}; }}
#UpdateDot {{ background: #22C55E; border-radius: 4px; }}
#VersionLabel {{ color: #6E778A; font-size: 11px; padding: 4px 14px 10px 14px; }}

/* ---- tài khoản */
#AccountCard {{ background: {SIDEBAR_HOVER}; border: 1px solid #343A4A; border-radius: 8px; text-align: left;
                padding: 0; min-height: 58px; max-height: 58px; }}
#AccountCard:hover {{ border-color: {PRIMARY}; }}
#SideBar #AccountName {{ color: white; font-weight: 600; }}
#SideBar #AccountInfo {{ color: #9AA2B3; font-size: 11px; }}
#SideBar #AccountInfo[kind="warn"] {{ color: #FBBF24; }}
#PlanBadge {{ border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 700;
             background: #3B4252; color: white; }}
#SideBar #PlanBadge {{ background: #454D60; color: white; }}
#PlanBadge[kind="vip"], #SideBar #PlanBadge[kind="vip"] {{ background: #FBBF24; color: #3B2A00; }}
#LoginSide {{ background: {SIDEBAR}; }}
#LoginSide QLabel {{ color: {SIDEBAR_TEXT}; background: transparent; }}
#LoginSide #LoginBrand {{ color: white; font-size: 22px; font-weight: 700; }}
#LoginForm {{ background: {SURFACE}; }}
#LoginTitle {{ font-size: 22px; font-weight: 700; }}
#LoginForm QLineEdit {{ min-height: 28px; }}
#LoginForm QPushButton[primary="true"] {{ min-height: 28px; }}
#LinkButton {{ background: transparent; border: none; color: {PRIMARY}; padding: 2px; }}
#LinkButton:hover {{ color: {PRIMARY_HOVER}; }}

/* ---- tiêu đề trang */
#PageHeader {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#PageTitle {{ font-size: 19px; font-weight: 700; color: {TEXT}; }}
#PageSubtitle {{ color: {MUTED}; font-size: 12px; }}
#StatChip {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 13px; padding: 3px 10px; color: {MUTED}; }}

/* ---- thẻ nội dung */
#Card {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}

/* ---- thanh công cụ */
QToolBar {{ background: transparent; border: none; spacing: 4px; padding: 0; }}
QToolBar::separator {{ background: {BORDER}; width: 1px; margin: 6px 6px; }}
QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 7px;
    padding: 5px 9px; color: {TEXT};
}}
QToolButton:hover {{ background: #EEF0F4; border-color: {BORDER}; }}
QToolButton:pressed {{ background: #E3E6EB; }}
QToolButton:disabled {{ color: #A9AFBA; }}
QToolButton[primary="true"] {{ background: {PRIMARY}; color: white; font-weight: 600; border-color: {PRIMARY}; }}
QToolButton[primary="true"]:hover {{ background: {PRIMARY_HOVER}; border-color: {PRIMARY_HOVER}; }}
QToolButton[primary="true"]:disabled {{ background: #F5B9A3; border-color: #F5B9A3; color: white; }}
QToolButton::menu-indicator {{ subcontrol-position: right center; right: 4px; }}
QToolButton[popupMode="2"] {{ padding-right: 18px; }}

/* ---- nút bấm */
QPushButton {{
    background: {SURFACE}; border: 1px solid #D5D9E0; border-radius: 7px; padding: 6px 14px; min-height: 18px;
}}
QPushButton:hover {{ border-color: {PRIMARY}; color: {PRIMARY}; }}
QPushButton:pressed {{ background: {PRIMARY_SOFT}; }}
QPushButton:disabled {{ color: #A9AFBA; border-color: {BORDER}; background: #FAFAFB; }}
QPushButton[primary="true"] {{
    background: {PRIMARY}; border-color: {PRIMARY}; color: white; font-weight: 600;
}}
QPushButton[primary="true"]:hover {{ background: {PRIMARY_HOVER}; color: white; }}
QPushButton[primary="true"]:disabled {{ background: #F5B9A3; border-color: #F5B9A3; color: white; }}

/* ---- ô nhập */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit, QTextEdit, QDateTimeEdit {{
    background: {SURFACE}; border: 1px solid #D5D9E0; border-radius: 7px; padding: 5px 8px;
    selection-background-color: {PRIMARY}; selection-color: white;
}}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ min-height: 20px; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateTimeEdit:disabled {{
    background: #F1F2F5; color: #8A92A0;
}}
QCheckBox:disabled {{ color: #8A92A0; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border-color: {PRIMARY};
}}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{DOWN_SVG}"); width: 14px; height: 14px; }}
QSpinBox, QDoubleSpinBox, QDateTimeEdit {{ padding-right: 24px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border; width: 22px; border: none; border-left: 1px solid {BORDER}; background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 6px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: #EEF0F4; }}
QAbstractSpinBox::up-arrow {{ image: url("{UP_SVG}"); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url("{DOWN_SVG}"); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: {PRIMARY_SOFT};
    selection-color: {TEXT}; outline: none; padding: 4px;
}}

/* ---- bảng */
QTableWidget, QTableView, QTreeView, QListWidget {{
    background: {SURFACE}; alternate-background-color: #FAFBFC; border: 1px solid {BORDER}; border-radius: 10px;
    gridline-color: #F0F1F4; selection-background-color: {PRIMARY_SOFT}; selection-color: {TEXT};
    outline: none;
}}
QTableView::item {{ padding: 0 6px; border: none; }}
QTableView::item:selected {{ background: {PRIMARY_SOFT}; color: {TEXT}; }}
QHeaderView {{ background: transparent; }}
QHeaderView::section {{
    background: #F8F9FB; color: {MUTED}; font-weight: 600; border: none;
    border-bottom: 1px solid {BORDER}; border-right: 1px solid #F0F1F4; padding: 7px 8px;
}}
QHeaderView::section:first {{ border-top-left-radius: 10px; }}
QTableCornerButton::section {{ background: #F8F9FB; border: none; }}

/* ---- tab trong hộp thoại */
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {SURFACE}; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 8px 14px; border: none; border-bottom: 2px solid transparent; color: {MUTED}; }}
QTabBar::tab:disabled {{ color: #A9AFBA; }}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom: 2px solid {PRIMARY}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 26px; padding: 10px 8px 8px 8px;
            background: {SURFACE}; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; padding: 3px 4px; color: {TEXT}; }}
QGroupBox::indicator {{ width: 16px; height: 16px; border: 1px solid #BFC5CF; border-radius: 4px; background: white; }}
QGroupBox::indicator:hover {{ border-color: {PRIMARY}; }}
QGroupBox::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; image: url("{CHECK_SVG}"); }}

QCheckBox, QRadioButton {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QTableView::indicator {{ width: 16px; height: 16px; border: 1px solid #BFC5CF; border-radius: 4px; background: white; }}
QCheckBox::indicator:hover, QTableView::indicator:hover {{ border-color: {PRIMARY}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked {{ background: {PRIMARY}; border-color: {PRIMARY}; image: url("{CHECK_SVG}"); }}
QCheckBox::indicator:disabled {{ background: #F1F2F5; border-color: #D5D9E0; }}
QCheckBox::indicator:checked:disabled {{ background: #F5B9A3; border-color: #F5B9A3; }}
QRadioButton::indicator {{ width: 14px; height: 14px; border: 1px solid #BFC5CF; border-radius: 8px; background: white; }}
QRadioButton::indicator:hover {{ border-color: {PRIMARY}; }}
QRadioButton::indicator:checked {{ border: 5px solid {PRIMARY}; width: 6px; height: 6px; background: white; }}
QRadioButton::indicator:disabled {{ background: #F1F2F5; border-color: #D5D9E0; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:vertical {{ height: 8px; }}
QSplitter::handle:horizontal {{ width: 8px; }}

QProgressBar {{ border: none; background: #ECEEF2; border-radius: 4px; height: 8px; text-align: center;
               color: transparent; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 4px; }}

QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 5px; }}
QMenu::item:selected {{ background: {PRIMARY_SOFT}; color: {TEXT}; }}
QMenu::item:disabled {{ color: #A9AFBA; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMenu::icon {{ padding-left: 6px; }}

QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar::item {{ border: none; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CDD1D9; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #A9AFBA; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #CDD1D9; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QTextBrowser {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px; }}
#Muted {{ color: {MUTED}; }}

/* ---- hộp thoại Thêm/Sửa sản phẩm: cột mục bên trái + trang nội dung */
#EditorHeader {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#EditorTitle {{ font-size: 17px; font-weight: 700; }}
#EditorSubtitle {{ color: {MUTED}; font-size: 12px; }}
#EditorFooter {{ background: {SURFACE}; border-top: 1px solid {BORDER}; }}
#SectionNav {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
QPushButton#SectionButton {{
    background: transparent; border: none; border-radius: 8px; padding: 0; text-align: left;
    min-height: 56px; max-height: 56px;
}}
QPushButton#SectionButton:hover {{ background: #F6F7F9; }}
QPushButton#SectionButton:checked {{ background: {PRIMARY_SOFT}; }}
QPushButton#SectionButton:focus {{ outline: none; }}
#SectionTitle {{ font-weight: 600; background: transparent; }}
#SectionTitle[active="true"] {{ color: {PRIMARY}; }}
#SectionSub {{ color: {MUTED}; font-size: 11px; background: transparent; }}
#SectionMark {{ background: {PRIMARY}; border-radius: 2px; }}
#NavStatus {{ border-radius: 9px; padding: 1px 7px; font-size: 10px; font-weight: 700; background: transparent; }}
#NavStatus[kind="todo"] {{ background: #F1F2F5; color: {MUTED}; }}
#NavStatus[kind="error"] {{ background: {PILLS["danger"][1]}; color: {PILLS["danger"][0]}; }}
#NavStatus[kind="warn"] {{ background: {PILLS["warning"][1]}; color: {PILLS["warning"][0]}; }}
#NavStatus[kind="ok"] {{ background: {PILLS["success"][1]}; color: {PILLS["success"][0]}; }}
#PageCard {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 10px; }}
#PageTitle2 {{ font-size: 15px; font-weight: 700; }}
#PageDesc {{ color: {MUTED}; }}
#FieldLabel {{ color: #3B4252; font-weight: 600; }}
#Required {{ color: {PRIMARY}; font-weight: 700; }}
#FieldHint {{ color: {MUTED}; font-size: 11px; }}
#FieldHint[kind="error"] {{ color: {PILLS["danger"][0]}; }}
#FieldHint[kind="warn"] {{ color: {PILLS["warning"][0]}; }}
#FieldHint[kind="ok"] {{ color: {PILLS["success"][0]}; }}
#IssueBox {{ border-radius: 8px; padding: 8px 12px; }}
#IssueBox[kind="error"] {{ background: {PILLS["danger"][1]}; color: {PILLS["danger"][0]}; }}
#IssueBox[kind="warn"] {{ background: {PILLS["warning"][1]}; color: {PILLS["warning"][0]}; }}
#InfoBox {{ background: #F6F7F9; border: 1px solid {BORDER}; border-radius: 8px; padding: 8px 12px; color: #4B5563; }}
#SubCard {{ background: #FBFBFC; border: 1px solid {BORDER}; border-radius: 8px; }}
#SubCardTitle {{ font-weight: 600; }}
#Thumb {{ background: #F1F2F5; border: 1px solid {BORDER}; border-radius: 6px; color: {MUTED}; font-size: 11px; }}
#FooterStatus {{ font-weight: 600; }}
#FooterStatus[kind="error"] {{ color: {PILLS["danger"][0]}; }}
#FooterStatus[kind="warn"] {{ color: {PILLS["warning"][0]}; }}
#FooterStatus[kind="ok"] {{ color: {PILLS["success"][0]}; }}
#EmptyTitle {{ font-size: 16px; font-weight: 700; color: {TEXT}; }}
#EmptyText {{ color: {MUTED}; }}
"""


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")
    font = QFont("Segoe UI" if sys.platform == "win32" else app.font().family())
    font.setPointSizeF(9.5)
    app.setFont(font)
    pal = app.palette()
    pal.setColor(QPalette.ColorRole.Window, QColor(BG))
    pal.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.AlternateBase, QColor("#FAFBFC"))
    pal.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.ColorRole.Button, QColor(SURFACE))
    pal.setColor(QPalette.ColorRole.Highlight, QColor(PRIMARY))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ColorRole.Link, QColor(PRIMARY))
    pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#9AA1AD"))
    app.setPalette(pal)
    app.setStyleSheet(QSS)
    app.setWindowIcon(app_icon())


def mark_primary(widget) -> None:
    widget.setProperty("primary", True)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def set_kind(widget, prop: str, value) -> None:
    """Đổi một thuộc tính dùng trong stylesheet (vd kind="error") và vẽ lại ngay."""
    if widget.property(prop) == value:
        return
    widget.setProperty(prop, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
