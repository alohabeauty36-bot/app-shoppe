"""Màn hình Theo dõi đăng: mọi lượt đăng và từng bước của mỗi lượt.

Bước lỗi / cần kiểm tra / chờ bạn được tô màu, có ghi chú cách xử lý và ảnh chụp
tab Shopee (ô app đã điền viền đỏ, các ô khác cũng khớp viền cam).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..db import (
    JOB_ACTIVE,
    JOB_CLOSED,
    JOB_ERROR,
    JOB_EXISTS,
    JOB_FILLED,
    JOB_NEED_CATEGORY,
    JOB_SAVED,
    JOB_SCHEDULED,
    STEP_ERROR,
    STEP_OK,
    STEP_PENDING,
    STEP_PROBLEMS,
    STEP_RUNNING,
    STEP_SKIP,
    STEP_WAIT,
    STEP_WARN,
)
from . import theme
from .dialogs import ask_yes_no
from .widgets import ActionBar, StatsBar

JOB_COLUMNS = ["ID", "Cập nhật", "Shop", "Sản phẩm", "Trạng thái", "Cần xử lý", "Ghi chú"]
J_ID, J_TIME, J_SHOP, J_PRODUCT, J_STATUS, J_PROBLEMS, J_MSG = range(len(JOB_COLUMNS))
STEP_COLUMNS = ["", "Bước", "Trạng thái", "Chi tiết", "Cách xử lý", "Ảnh"]
S_ICON, S_TITLE, S_STATUS, S_DETAIL, S_HINT, S_SHOT = range(len(STEP_COLUMNS))

JOB_COLORS = {
    JOB_SAVED: QColor("#2e7d32"),
    JOB_EXISTS: QColor("#00838f"),
    JOB_ERROR: QColor("#c62828"),
    JOB_CLOSED: QColor("#8d6e63"),
    JOB_NEED_CATEGORY: QColor("#e65100"),
    JOB_FILLED: QColor("#1565c0"),
}
STEP_STYLE = {  # biểu tượng, màu chữ, màu nền
    STEP_PENDING: ("○", QColor("#9e9e9e"), None),
    STEP_RUNNING: ("⏳", QColor("#1565c0"), None),
    STEP_OK: ("✔", QColor("#2e7d32"), None),
    STEP_WARN: ("⚠", QColor("#e65100"), QColor("#fff3e0")),
    STEP_ERROR: ("✖", QColor("#c62828"), QColor("#ffebee")),
    STEP_WAIT: ("👉", QColor("#6a1b9a"), QColor("#f3e5f5")),
    STEP_SKIP: ("–", QColor("#9e9e9e"), None),
}
ATTENTION_JOBS = (JOB_NEED_CATEGORY, JOB_FILLED)
JOB_PILLS = {JOB_SAVED: "success", JOB_EXISTS: "teal", JOB_ERROR: "danger", JOB_CLOSED: "brown",
             JOB_NEED_CATEGORY: "warning",
             JOB_FILLED: "info", JOB_SCHEDULED: "purple"}
STEP_PILLS = {STEP_PENDING: "neutral", STEP_RUNNING: "info", STEP_OK: "success", STEP_WARN: "warning",
              STEP_ERROR: "danger", STEP_WAIT: "purple", STEP_SKIP: "neutral"}


def _style_table(table) -> None:
    table.verticalHeader().setDefaultSectionSize(34)
    table.setShowGrid(False)
    h = table.horizontalHeader()
    h.setHighlightSections(False)
    h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)


def _open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class HistoryTab(QWidget):
    TAB_TITLE = "Theo dõi đăng"

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.db = main.db
        self._shown_job: int | None = None
        self._shot_path: str = ""

        # ---------------- thanh công cụ
        tb = ActionBar(self)
        tb.add("Xem tab", self.show_tab, "eye", "Chuyển tới tab Shopee của lượt đang chọn")
        tb.add("Đăng lại", self.retry, "refresh", "Tạo lượt đăng mới cho các lượt đang chọn (sau khi đã xử lý lỗi)",
               primary=True)
        tb.add("Chạy ngay", self.run_now, "play",
               "Lượt \"Chờ đến giờ\" đang chọn: chạy luôn, bỏ qua nhịp (khung giờ, hạn mức, thời gian nghỉ)")
        tb.add("Hủy lượt đăng", self.cancel, "ban", "Hủy lượt đang chạy hoặc đang chờ đến giờ")
        tb.addSeparator()
        tb.add("Xóa lịch sử đã xong", self.clear, "clear")
        tb.add("Làm mới", self.refresh, "refresh")
        self.only_problems = QCheckBox("Chỉ hiện lượt có lỗi / cần xử lý")
        self.only_problems.toggled.connect(self.refresh)

        top_bar = QHBoxLayout()
        top_bar.addWidget(tb)
        top_bar.addStretch(1)
        top_bar.addWidget(self.only_problems)

        self.summary = StatsBar()

        # ---------------- bảng lượt đăng
        self.jobs = QTableWidget(0, len(JOB_COLUMNS))
        self.jobs.setHorizontalHeaderLabels(JOB_COLUMNS)
        self.jobs.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.jobs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs.verticalHeader().setVisible(False)
        self.jobs.setAlternatingRowColors(True)
        h = self.jobs.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setStretchLastSection(True)
        for col, w in ((J_ID, 50), (J_TIME, 152), (J_SHOP, 150), (J_PRODUCT, 260), (J_STATUS, 170),
                       (J_PROBLEMS, 80)):
            self.jobs.setColumnWidth(col, w)
        _style_table(self.jobs)
        self.jobs.setWordWrap(False)
        pills = theme.PillDelegate(self.jobs)
        self.jobs.setItemDelegateForColumn(J_STATUS, pills)
        self.jobs.setItemDelegateForColumn(J_PROBLEMS, pills)
        self.jobs.itemSelectionChanged.connect(self._on_job_selected)
        self.jobs.doubleClicked.connect(lambda _: self.show_tab())

        # ---------------- bảng các bước
        self.steps_title = QLabel("Chọn một lượt đăng ở bảng trên để xem từng bước.")
        self.steps_title.setStyleSheet("font-weight: 600; font-size: 13px; padding-top: 4px")
        self.steps = QTableWidget(0, len(STEP_COLUMNS))
        self.steps.setHorizontalHeaderLabels(STEP_COLUMNS)
        self.steps.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.steps.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.steps.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.steps.verticalHeader().setVisible(False)
        self.steps.setWordWrap(True)
        sh = self.steps.horizontalHeader()
        sh.setSectionResizeMode(S_ICON, QHeaderView.ResizeMode.Fixed)
        sh.setSectionResizeMode(S_DETAIL, QHeaderView.ResizeMode.Stretch)
        sh.setSectionResizeMode(S_HINT, QHeaderView.ResizeMode.Stretch)
        self.steps.setColumnWidth(S_ICON, 30)
        self.steps.setColumnWidth(S_TITLE, 190)
        self.steps.setColumnWidth(S_STATUS, 130)
        self.steps.setColumnWidth(S_SHOT, 45)
        _style_table(self.steps)
        self.steps.setItemDelegateForColumn(S_STATUS, theme.PillDelegate(self.steps))
        self.steps.itemSelectionChanged.connect(self._on_step_selected)

        # ---------------- khung xem chi tiết bước + ảnh
        self.step_detail = QTextBrowser()
        self.step_detail.setOpenExternalLinks(False)
        self.step_detail.setMinimumWidth(280)
        self.shot_label = QLabel("Chưa có ảnh chụp")
        self.shot_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shot_label.setMinimumHeight(180)
        self.shot_label.setStyleSheet(f"background:{theme.SURFACE};border:1px dashed #CBD0D8;"
                                      f"border-radius:8px;color:{theme.MUTED}")
        self.open_shot_btn = QPushButton(theme.icon("image"), " Mở ảnh lớn")
        self.open_shot_btn.setEnabled(False)
        self.open_shot_btn.clicked.connect(lambda: self._shot_path and _open_path(Path(self._shot_path)))
        detail_page, shot_page = QWidget(), QWidget()
        QVBoxLayout(detail_page).addWidget(self.step_detail)
        shot_l = QVBoxLayout(shot_page)
        shot_l.addWidget(self.shot_label, 1)
        shot_l.addWidget(self.open_shot_btn)
        self.side = QTabWidget()
        self.side.addTab(detail_page, "Chi tiết bước")
        self.side.addTab(shot_page, "Ảnh chụp")
        self.side.currentChanged.connect(lambda _: QTimer.singleShot(0, self._fit_shot))

        steps_box = QWidget()
        steps_l = QVBoxLayout(steps_box)
        steps_l.setContentsMargins(0, 0, 0, 0)
        steps_l.addWidget(self.steps_title)
        steps_l.addWidget(self.steps)

        bottom = QSplitter(Qt.Orientation.Horizontal)
        bottom.addWidget(steps_box)
        bottom.addWidget(self.side)
        bottom.setStretchFactor(0, 3)
        bottom.setStretchFactor(1, 2)

        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.jobs)
        split.addWidget(bottom)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 300])

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addLayout(top_bar)
        layout.addWidget(self.summary, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(split, 1)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(300)
        self._timer.timeout.connect(self.refresh)
        main.posting.job_changed.connect(lambda _: self._timer.start())
        main.posting.step_changed.connect(self._on_step_changed)
        self.refresh()

    # ------------------------------------------------------------------ lượt đăng
    def selected_ids(self) -> list[int]:
        rows = sorted({i.row() for i in self.jobs.selectionModel().selectedRows()})
        return [int(self.jobs.item(r, J_ID).text()) for r in rows]

    def _on_step_changed(self, job_id: int, _key: str, status: str) -> None:
        self._timer.start()
        if status in STEP_PROBLEMS or status == STEP_WAIT:
            self.main.status("Lượt đăng #%d có bước cần bạn xem - mở tab \"%s\"" % (job_id, self.TAB_TITLE), 10000)

    def refresh(self) -> None:
        selected = set(self.selected_ids())
        problems = self.db.problem_counts()
        jobs = self.db.list_jobs()
        if self.only_problems.isChecked():
            jobs = [j for j in jobs if problems.get(j["id"]) or j["status"] in ATTENTION_JOBS + (JOB_ERROR, JOB_CLOSED)]
        self.jobs.blockSignals(True)
        self.jobs.setRowCount(len(jobs))
        for row, j in enumerate(jobs):
            n_prob = problems.get(j["id"], 0)
            values = [str(j["id"]), j["updated_at"], j["profile_name"], j["product_name"], j["status"],
                      f"⚠ {n_prob}" if n_prob else "", j["message"]]
            for col, v in enumerate(values):
                item = QTableWidgetItem(v)
                if col == J_STATUS:
                    theme.set_pill(item, JOB_PILLS.get(j["status"], "neutral"))
                if col == J_PROBLEMS and n_prob:
                    theme.set_pill(item, "danger")
                if col == J_MSG:
                    item.setToolTip(v)
                self.jobs.setItem(row, col, item)
            if j["id"] in selected:
                self.jobs.selectRow(row)
        self.jobs.blockSignals(False)

        all_jobs = self.db.list_jobs()
        counts: dict[str, int] = {}
        for j in all_jobs:
            counts[j["status"]] = counts.get(j["status"], 0) + 1
        active = sum(n for st, n in counts.items() if st in JOB_ACTIVE)
        waiting_user = sum(n for st, n in counts.items() if st in ATTENTION_JOBS)
        with_problems = sum(1 for j in all_jobs if problems.get(j["id"]))
        need = sum(1 for j in all_jobs if problems.get(j["id"]) or j["status"] in ATTENTION_JOBS)
        self.summary.set_stats([
            ("đang chạy", active, "info" if active else None),
            ("chờ bạn thao tác", waiting_user, "purple" if waiting_user else None),
            ("có lỗi / cần kiểm tra", with_problems, "danger" if with_problems else None),
            ("đã lưu", counts.get(JOB_SAVED, 0), "success"),
        ] + ([("đã có sẵn, không đăng", counts[JOB_EXISTS], "teal")] if counts.get(JOB_EXISTS) else [])
          + ([("chờ đến giờ", counts[JOB_SCHEDULED], "purple")] if counts.get(JOB_SCHEDULED) else []))
        tabs = getattr(self.main, "tabs", None)
        if tabs is not None:
            idx = tabs.indexOf(self)
            if hasattr(tabs, "setTabBadge"):
                tabs.setTabBadge(idx, need)
            else:
                tabs.setTabText(idx, f"{self.TAB_TITLE} ({need} cần xem)" if need else self.TAB_TITLE)

        # Chưa chọn lượt nào: tự chọn lượt mới nhất để bảng bước không trống.
        if not self.selected_ids() and self.jobs.rowCount():
            self.jobs.selectRow(0)
        else:
            self._show_steps(self._current_job())

    def _current_job(self) -> int | None:
        ids = self.selected_ids()
        return ids[0] if ids else None

    def _on_job_selected(self) -> None:
        self._show_steps(self._current_job())

    # ------------------------------------------------------------------ các bước
    def _show_steps(self, job_id: int | None) -> None:
        if job_id is None:
            self.steps.setRowCount(0)
            self.steps_title.setText("Chọn một lượt đăng ở bảng trên để xem từng bước.")
            self._show_step_detail(None)
            return
        job = self.db.get_job(job_id)
        if job is None:
            return
        keep_key = None
        if self._shown_job == job_id:
            rows = self.steps.selectionModel().selectedRows()
            if rows:
                keep_key = self.steps.item(rows[0].row(), S_TITLE).data(Qt.ItemDataRole.UserRole)
        self._shown_job = job_id
        self.steps_title.setText(f"Các bước của lượt #{job_id}: {job['product_name']}  →  {job['profile_name']}"
                                 f"   ({job['status']})")
        rows = self.db.list_steps(job_id)
        self.steps.blockSignals(True)
        self.steps.setRowCount(len(rows))
        first_problem = None
        bold = QFont()
        bold.setBold(True)
        for r, st in enumerate(rows):
            icon, fg, bg = STEP_STYLE.get(st["status"], ("", None, None))
            cells = [icon, st["title"], st["status"], st["detail"], st["hint"], "📷" if st["screenshot"] else ""]
            for c, v in enumerate(cells):
                item = QTableWidgetItem(v)
                if c in (S_DETAIL, S_HINT):
                    item.setToolTip(v)
                if fg is not None and c in (S_ICON, S_STATUS):
                    item.setForeground(QBrush(fg))
                if c == S_STATUS:
                    theme.set_pill(item, STEP_PILLS.get(st["status"]))
                if bg is not None:
                    item.setBackground(QBrush(bg))
                if st["status"] in STEP_PROBLEMS + (STEP_WAIT,) and c == S_STATUS:
                    item.setFont(bold)
                self.steps.setItem(r, c, item)
            self.steps.item(r, S_TITLE).setData(Qt.ItemDataRole.UserRole, st["key"])
            if first_problem is None and st["status"] in STEP_PROBLEMS + (STEP_WAIT,):
                first_problem = r
        self.steps.resizeRowsToContents()
        self.steps.blockSignals(False)
        target = None
        if keep_key is not None:
            target = next((r for r, st in enumerate(rows) if st["key"] == keep_key), None)
        if target is None:
            target = first_problem
        if target is not None:
            self.steps.selectRow(target)
        self._on_step_selected()

    def _on_step_selected(self) -> None:
        sel = self.steps.selectionModel().selectedRows() if self.steps.rowCount() else []
        if not sel or self._shown_job is None:
            self._show_step_detail(None)
            return
        key = self.steps.item(sel[0].row(), S_TITLE).data(Qt.ItemDataRole.UserRole)
        row = next((s for s in self.db.list_steps(self._shown_job) if s["key"] == key), None)
        self._show_step_detail(row)

    def _show_step_detail(self, st) -> None:
        if st is None:
            self.step_detail.setHtml("<i>Chọn một bước để xem chi tiết.</i>")
            self._set_shot("")
            return
        icon, fg, _ = STEP_STYLE.get(st["status"], ("", QColor("#000"), None))
        color = fg.name() if fg is not None else "#000"
        html = (f"<h3 style='margin:0'>{icon} {st['title']}</h3>"
                f"<p><b style='color:{color}'>{st['status']}</b> &nbsp; <span style='color:#888'>{st['updated_at']}</span></p>")
        if st["detail"]:
            html += f"<p>{_esc(st['detail'])}</p>"
        if st["hint"]:
            html += f"<p style='background:#fff8e1;padding:6px'><b>Cách xử lý:</b><br>{_esc(st['hint'])}</p>"
        self.step_detail.setHtml(html)
        self._set_shot(st["screenshot"])

    def _set_shot(self, path: str) -> None:
        self._shot_path = path if path and Path(path).exists() else ""
        self.open_shot_btn.setEnabled(bool(self._shot_path))
        self.side.setTabEnabled(1, bool(self._shot_path))
        if not self._shot_path:
            self.shot_label.setPixmap(QPixmap())
            self.shot_label.setText("Chưa có ảnh chụp cho bước này")
            return
        self._fit_shot()

    def _fit_shot(self) -> None:
        """Thu ảnh cho vừa khung; gọi lại khi mở tab vì lúc ẩn chưa biết kích thước khung."""
        if not self._shot_path:
            return
        pix = QPixmap(self._shot_path)
        w = max(200, self.shot_label.width() - 4)
        h = max(150, self.shot_label.height() - 4)
        self.shot_label.setPixmap(pix.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                                             Qt.TransformationMode.SmoothTransformation))

    # ------------------------------------------------------------------ thao tác
    def show_tab(self) -> None:
        job = self._current_job()
        if job is None:
            return
        fut = self.main.posting.show_tab(job)
        try:
            shown = fut.result(timeout=5)
        except Exception:  # noqa: BLE001
            shown = False
        if not shown:
            self.main.status("Tab của lượt này không còn mở.")

    def retry(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        created, skipped = self.main.posting.retry(ids)
        msg = f"Đã tạo {created} lượt đăng mới"
        if skipped:
            msg += "\nBỏ qua: " + "; ".join(skipped)
        if skipped:
            QMessageBox.information(self, "Đăng lại", msg)
        self.main.status(msg.replace("\n", " "), 10000)

    def run_now(self) -> None:
        ids = self.selected_ids()
        n = self.main.posting.run_now(ids)
        self.main.status(f"Chạy ngay {n} lượt" if n else "Hãy chọn lượt đang \"Chờ đến giờ\"", 8000)

    def cancel(self) -> None:
        ids = [i for i in self.selected_ids() if self.main.posting.can_cancel(i)]
        if not ids:
            return
        ok, _ = ask_yes_no(self, "Hủy lượt đăng", f"Hủy {len(ids)} lượt đăng? Tab đã mở sẽ giữ nguyên.")
        if ok:
            self.main.posting.cancel(ids)

    def clear(self) -> None:
        ok, _ = ask_yes_no(self, "Xóa lịch sử", "Xóa các lượt đăng đã xong/lỗi khỏi danh sách (kèm ảnh chụp)?\n"
                                                "(App sẽ không còn nhớ sản phẩm nào đã đăng lên shop nào.)")
        if ok:
            for path in self.db.clear_finished_jobs():
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass
            # Ảnh đã chuẩn bị (cắt 1:1, gắn khung) của các lượt vừa xóa.
            import shutil

            from .. import paths

            keep = {f"luot{j['id']}" for j in self.db.list_jobs(100000)}
            root = paths.data_dir() / "post_images"
            if root.is_dir():
                for d in root.iterdir():
                    if d.is_dir() and d.name not in keep:
                        shutil.rmtree(d, ignore_errors=True)
            self.refresh()
            self.main.products_tab.refresh_posted()


def _esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br>")
