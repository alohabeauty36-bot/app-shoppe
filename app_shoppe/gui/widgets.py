"""Thành phần giao diện dùng chung: thanh điều hướng trái, tiêu đề trang, thanh công cụ, màn hình trống."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..remote_config import LOCKED_TIP
from . import theme


def lock_managed(db, *pairs) -> None:
    """Khóa các ô mà người bán phần mềm đặt bắt buộc. pairs: (khóa cài đặt, các ô của nó...)."""
    for key, *widgets in pairs:
        if key in db.locked_settings:
            for w in widgets:
                w.setEnabled(False)
                w.setToolTip(LOCKED_TIP)


def managed_note(db, *keys: str) -> QLabel:
    """Dòng giải thích vì sao có ô bị mờ; ẩn khi không có mục nào bị khóa."""
    note = QLabel("Ô bị mờ là mục do người bán phần mềm đặt.")
    note.setObjectName("PageSubtitle")
    if not any(k in db.locked_settings for k in keys):
        note.hide()
    return note


# ====================================================================== thanh công cụ
class ActionBar(QToolBar):
    """Thanh công cụ có icon + chữ. ``add(..., primary=True)`` cho nút chính màu cam."""

    def __init__(self, owner: QWidget):
        super().__init__()
        self.owner = owner
        self.setMovable(False)
        self.setIconSize(QSize(17, 17))
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def make(self, text: str, slot, icon_name: str | None = None, tip: str | None = None,
             shortcut: str | None = None, color: str | None = None) -> QAction:
        a = QAction(text, self.owner)
        if icon_name:
            a.setIcon(theme.icon(icon_name, color or "#3B4252"))
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        tip_text = tip or text
        if shortcut:
            tip_text += f"  ({shortcut})"
        a.setToolTip(tip_text)
        return a

    def add(self, text: str, slot, icon_name: str | None = None, tip: str | None = None,
            shortcut: str | None = None, primary: bool = False) -> QAction:
        a = self.make(text, slot, icon_name, tip, shortcut, "#FFFFFF" if primary else None)
        self.addAction(a)
        self.owner.addAction(a)  # để phím tắt hoạt động trong trang
        if primary:
            theme.mark_primary(self.widgetForAction(a))
        return a

    def add_menu(self, text: str, icon_name: str, items: list[QAction | None], tip: str | None = None) -> QToolButton:
        menu = QMenu(self.owner)
        for a in items:
            if a is None:
                menu.addSeparator()
            else:
                menu.addAction(a)
        btn = QToolButton()
        btn.setText(text)
        btn.setIcon(theme.icon(icon_name))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        btn.setMenu(menu)
        if tip:
            btn.setToolTip(tip)
        self.addWidget(btn)
        return btn


# ====================================================================== màn hình trống
class EmptyState(QWidget):
    """Lớp phủ giữa bảng khi chưa có dữ liệu."""

    def __init__(self, table, icon_name: str, title: str, text: str,
                 button_text: str | None = None, slot=None):
        super().__init__(table.viewport())
        self.table = table
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, button_text is None)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(8)
        ic = QLabel()
        ic.setPixmap(theme.icon(icon_name, "#C3C8D2", 44).pixmap(44, 44))
        ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel(title)
        self.title.setObjectName("EmptyTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = QLabel(text)
        self.text.setObjectName("EmptyText")
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text.setWordWrap(True)
        self.text.setFixedWidth(440)
        self.text.setMinimumHeight(self.text.heightForWidth(440))
        lay.addWidget(ic)
        lay.addWidget(self.title)
        lay.addWidget(self.text, 0, Qt.AlignmentFlag.AlignHCenter)
        if button_text:
            btn = QPushButton(button_text)
            theme.mark_primary(btn)
            btn.clicked.connect(slot)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(btn)
            row.addStretch(1)
            lay.addSpacing(6)
            lay.addLayout(row)
        table.viewport().installEventFilter(self)
        self.hide()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Resize:
            self.setGeometry(self.table.viewport().rect())
        return False

    def set_shown(self, shown: bool, title: str | None = None, text: str | None = None) -> None:
        if title is not None:
            self.title.setText(title)
        if text is not None:
            self.text.setText(text)
        self.setGeometry(self.table.viewport().rect())
        self.setVisible(shown)


# ====================================================================== chip thống kê
class StatsBar(QWidget):
    def __init__(self):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self._chips: list[QLabel] = []

    def set_stats(self, stats: list[tuple[str, int | str, str | None]]) -> None:
        """stats: (nhãn, giá trị, loại pill hoặc None)."""
        while len(self._chips) < len(stats):
            chip = QLabel()
            chip.setObjectName("StatChip")
            chip.setTextFormat(Qt.TextFormat.RichText)
            self.lay.addWidget(chip)
            self._chips.append(chip)
        for i, chip in enumerate(self._chips):
            if i >= len(stats):
                chip.hide()
                continue
            label, value, kind = stats[i]
            color = theme.PILLS[kind][0] if kind in theme.PILLS else theme.TEXT
            chip.setText(f'<span style="color:{color};font-weight:700">{value}</span>&nbsp;{label}')
            chip.show()


# ====================================================================== điều hướng trái
class NavButton(QPushButton):
    def __init__(self, text: str, icon_name: str, checkable: bool = True):
        super().__init__(text)
        self.setObjectName("NavButton")
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        ic = QIcon()
        ic.addPixmap(theme.icon(icon_name, theme.SIDEBAR_TEXT, 18).pixmap(18, 18), QIcon.Mode.Normal, QIcon.State.Off)
        ic.addPixmap(theme.icon(icon_name, "#FFFFFF", 18).pixmap(18, 18), QIcon.Mode.Normal, QIcon.State.On)
        ic.addPixmap(theme.icon(icon_name, "#FFFFFF", 18).pixmap(18, 18), QIcon.Mode.Active, QIcon.State.Off)
        self.setIcon(ic)
        self.setIconSize(QSize(18, 18))
        self.badge = QLabel(self)
        self.badge.setObjectName("NavBadge")
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.badge.hide()
        self.dot = QFrame(self)
        self.dot.setObjectName("UpdateDot")
        self.dot.setFixedSize(8, 8)
        self.dot.hide()
        self.toggled.connect(lambda _: self._place())

    def set_badge(self, text: str) -> None:
        self.badge.setText(text)
        self.badge.setVisible(bool(text))
        self._place()

    def set_dot(self, shown: bool) -> None:
        self.dot.setVisible(shown)
        self._place()

    def _place(self) -> None:
        if self.isChecked():
            self.badge.setStyleSheet(f"background: white; color: {theme.PRIMARY};")
        else:
            self.badge.setStyleSheet("")
        self.badge.adjustSize()
        bw = max(18, self.badge.width())
        self.badge.setGeometry(self.width() - bw - 10, (self.height() - 18) // 2, bw, 18)
        self.dot.move(self.width() - 18, (self.height() - 8) // 2)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()


class AccountCard(QPushButton):
    """Tên tài khoản, gói và hạn dùng ở thanh bên; bấm để mở hộp thoại Tài khoản."""

    def __init__(self):
        super().__init__()
        self.setObjectName("AccountCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoDefault(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.name = QLabel()
        self.name.setObjectName("AccountName")
        self.plan = QLabel()
        self.plan.setObjectName("PlanBadge")
        top.addWidget(self.name, 1)
        top.addWidget(self.plan)
        self.info = QLabel()
        self.info.setObjectName("AccountInfo")
        lay.addLayout(top)
        lay.addWidget(self.info)
        for w in (self.name, self.plan, self.info):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_account(self, name: str, plan: str, info: str, vip: bool, warn: bool) -> None:
        self.setToolTip(f"{name} - gói {plan}\n{info}\nBấm để xem tài khoản")
        self.name.setText(self.name.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, 112))
        self.plan.setText(plan)
        self.info.setText(info)
        theme.set_kind(self.plan, "kind", "vip" if vip else "normal")
        theme.set_kind(self.info, "kind", "warn" if warn else "normal")


class SideNav(QWidget):
    """Thanh điều hướng bên trái + vùng trang. Giữ các hàm giống QTabWidget mà code cũ dùng."""

    currentChanged = Signal(int)  # noqa: N815

    def __init__(self, app_name: str, tagline: str):
        super().__init__()
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("SideBar")
        self.sidebar.setFixedWidth(224)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 16, 12, 6)
        side.setSpacing(3)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(theme.app_pixmap(38))
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel(app_name)
        name.setObjectName("BrandName")
        sub = QLabel(tagline)
        sub.setObjectName("BrandSub")
        names.addWidget(name)
        names.addWidget(sub)
        brand.addWidget(logo)
        brand.addLayout(names, 1)
        side.addLayout(brand)
        side.addSpacing(14)
        self._brand_end = side.count()
        self._side = side

        sec = QLabel("Chức năng")
        sec.setObjectName("SideSection")
        side.addWidget(sec)
        self._nav = QVBoxLayout()
        self._nav.setSpacing(3)
        side.addLayout(self._nav)
        side.addStretch(1)

        sec2 = QLabel("Hệ thống")
        sec2.setObjectName("SideSection")
        side.addWidget(sec2)
        self._sys = QVBoxLayout()
        self._sys.setSpacing(3)
        side.addLayout(self._sys)
        self.version_label = QLabel()
        self.version_label.setObjectName("VersionLabel")
        self.version_label.setWordWrap(True)
        side.addWidget(self.version_label)

        self.stack = QStackedWidget()
        right = QWidget()
        self._right = QVBoxLayout(right)
        self._right.setContentsMargins(0, 0, 0, 0)
        self._right.setSpacing(0)
        self._right.addWidget(self.stack, 1)
        root.addWidget(self.sidebar)
        root.addWidget(right, 1)

        self._pages: list[QWidget] = []      # widget trang gốc (code cũ dùng)
        self._buttons: list[NavButton] = []
        self._titles: list[QLabel] = []

    def add_top_widget(self, widget: QWidget) -> None:
        """Dải nằm trên mọi trang, cạnh thanh bên (vd thông báo của người bán)."""
        self._right.insertWidget(0, widget)

    # ---------------------------------------------------------------- trang
    def addTab(self, page: QWidget, title: str, icon_name: str = "box", subtitle: str = "",  # noqa: N802
               header_right: QWidget | None = None) -> int:
        container = QWidget()
        v = QVBoxLayout(container)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        header = QFrame()
        header.setObjectName("PageHeader")
        h = QHBoxLayout(header)
        h.setContentsMargins(24, 14, 24, 12)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("PageTitle")
        texts.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("PageSubtitle")
            texts.addWidget(s)
        h.addLayout(texts, 1)
        if header_right is not None:
            h.addWidget(header_right, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addWidget(header)

        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(18, 12, 18, 14)
        if page.layout() is not None:
            page.layout().setContentsMargins(0, 0, 0, 0)
        b.addWidget(page)
        v.addWidget(body, 1)

        index = len(self._pages)
        self.stack.addWidget(container)
        self._pages.append(page)
        self._titles.append(t)
        btn = NavButton(title, icon_name)
        btn.clicked.connect(lambda _=False, i=index: self.setCurrentIndex(i))
        self._nav.addWidget(btn)
        self._buttons.append(btn)
        if index == 0:
            self.setCurrentIndex(0)
        return index

    def add_account_card(self, slot) -> AccountCard:
        """Ô tài khoản dưới logo (bản có đăng nhập)."""
        card = AccountCard()
        card.clicked.connect(slot)
        self._side.insertWidget(self._brand_end, card)
        return card

    def add_system_button(self, text: str, icon_name: str, slot) -> NavButton:
        btn = NavButton(text, icon_name, checkable=False)
        btn.clicked.connect(slot)
        self._sys.addWidget(btn)
        return btn

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if not 0 <= index < len(self._pages):
            return
        self.stack.setCurrentIndex(index)
        for i, b in enumerate(self._buttons):
            b.setChecked(i == index)
        self.currentChanged.emit(index)

    def currentIndex(self) -> int:  # noqa: N802
        return self.stack.currentIndex()

    def currentWidget(self) -> QWidget | None:  # noqa: N802
        i = self.currentIndex()
        return self._pages[i] if 0 <= i < len(self._pages) else None

    def setCurrentWidget(self, page: QWidget) -> None:  # noqa: N802
        self.setCurrentIndex(self.indexOf(page))

    def indexOf(self, page: QWidget) -> int:  # noqa: N802
        try:
            return self._pages.index(page)
        except ValueError:
            return -1

    def setTabText(self, index: int, text: str) -> None:  # noqa: N802
        if 0 <= index < len(self._buttons):
            self._buttons[index].setText(text)

    def setTabBadge(self, index: int, count: int) -> None:  # noqa: N802
        if 0 <= index < len(self._buttons):
            self._buttons[index].set_badge(str(count) if count else "")
            self._buttons[index].setToolTip(f"{count} lượt cần bạn xem" if count else "")
