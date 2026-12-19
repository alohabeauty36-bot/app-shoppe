"""Sức khỏe shop: đọc số sản phẩm theo thẻ, Sao Quả Tạ, đăng nhập (trang mô phỏng) và đánh giá từng shop."""

import asyncio
import os
from concurrent.futures import Future
from datetime import datetime, timedelta

import pytest

from app_shoppe import health
from app_shoppe.db import (JOB_ERROR, JOB_SAVED, JOB_SCHEDULED, STEP_ERROR, Database, Profile)
from app_shoppe.proxy import parse_proxy

from test_poster_flow import _launch

TABS = health.DEFAULT_HEALTH["tabs"]
NOW = datetime(2026, 12, 19, 12, 0)


def test_parse_tab_counts():
    texts = ["Tất cả (12)", "Đang hoạt động (1.250)", "Vi phạm 3", "Đang được duyệt", "Chưa được đăng (0)",
             "Vi phạm nghiêm trọng", "Thêm 1 sản phẩm mới"]
    assert health.parse_tab_counts(texts, TABS) == {"live": 1250, "violation": 3, "reviewing": None,
                                                    "unpublished": 0}
    # nhãn không số đứng trước, có số đứng sau: lấy số
    assert health.parse_tab_counts(["Vi phạm", "Vi phạm (2)"], TABS) == {"violation": 2}
    assert health.parse_tab_counts(["VI PHAM (4)"], TABS) == {"violation": 4}       # không dấu, viết hoa
    assert health.parse_tab_counts([], TABS) == {}


def test_parse_penalty():
    assert health.parse_penalty("Sức khỏe\nĐiểm Sao Quả Tạ\n2\nQuý này", health.DEFAULT_HEALTH["penalty_labels"]) == 2
    assert health.parse_penalty("Điểm Sao Quả Tạ: 0 điểm", ["Điểm Sao Quả Tạ"]) == 0
    assert health.parse_penalty("không có", ["Điểm Sao Quả Tạ"]) is None


def _profile(**kw):
    base = dict(id=1, name="Shop A", proxy=parse_proxy("1.2.3.4:8000"), check_ok=True, check_ip="5.6.7.8",
                check_at=(NOW - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"))
    base.update(kw)
    return Profile(**base)


def _scan(**kw):
    base = {"at": (NOW - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"), "logged_in": 1, "live": 10,
            "violation": 0, "reviewing": 0, "unpublished": 0, "penalty": 0, "detail": ""}
    base.update(kw)
    return base


def test_evaluate_ok_and_problems():
    act = health.Activity()
    v = health.evaluate(_profile(), _scan(), act, now=NOW)
    assert v.level == health.LEVEL_OK and v.reasons == []
    v = health.evaluate(_profile(), _scan(violation=2), act, now=NOW)
    assert v.level == health.LEVEL_BAD and "2 sản phẩm vi phạm" in v.reasons
    v = health.evaluate(_profile(), _scan(penalty=1), act, now=NOW)
    assert v.level == health.LEVEL_WARN
    v = health.evaluate(_profile(), _scan(penalty=3), act, now=NOW)
    assert v.level == health.LEVEL_BAD
    v = health.evaluate(_profile(check_ok=False, check_error="timeout"), _scan(), act, now=NOW)
    assert v.level == health.LEVEL_BAD and "Proxy lỗi: timeout" in v.reasons
    v = health.evaluate(_profile(proxy=None), _scan(), act, dup_ip=True, now=NOW)
    assert v.level == health.LEVEL_WARN and len(v.reasons) == 2
    v = health.evaluate(_profile(), None, act, now=NOW)
    assert v.level == health.LEVEL_OK and "Chưa kiểm tra trên Shopee" in v.notes
    v = health.evaluate(_profile(), _scan(violation=None), act, now=NOW)        # không đọc được số vi phạm
    assert v.level == health.LEVEL_WARN
    v = health.evaluate(_profile(), _scan(), health.Activity(errors_24h=4, saved_24h=1), now=NOW)
    assert v.level == health.LEVEL_WARN


def test_evaluate_login_uses_latest_signal():
    t = lambda h: (NOW - timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    # kiểm tra Shopee 5 giờ trước: văng; sau đó (1 giờ trước) đăng thành công -> coi là đã đăng nhập lại
    v = health.evaluate(_profile(), _scan(at=t(5), logged_in=0), health.Activity(last_saved=t(1)), now=NOW)
    assert v.level == health.LEVEL_OK
    # đăng thành công hôm qua, lượt đăng 1 giờ trước báo bị chuyển sang trang đăng nhập
    v = health.evaluate(_profile(), _scan(at=t(30)), health.Activity(last_saved=t(20), last_login_error=t(1)),
                        now=NOW)
    assert v.level == health.LEVEL_BAD and "đăng xuất" in v.reasons[0]


def test_db_health_and_activity(tmp_path):
    db = Database(tmp_path / "app.db")
    a = db.add_profile(Profile(name="A"))
    b = db.add_profile(Profile(name="B"))
    db.save_health(a.id, health.HealthScan(logged_in=True, counts={"live": 5, "violation": 1}, penalty=2,
                                           detail="x", at="2026-12-19 10:00:00"))
    row = db.health_rows()[a.id]
    assert (row["logged_in"], row["live"], row["violation"], row["reviewing"], row["penalty"]) == (1, 5, 1, None, 2)
    db.save_health(a.id, health.HealthScan(logged_in=None, detail="lỗi", at="2026-12-19 11:00:00"))
    assert db.health_rows()[a.id]["logged_in"] is None and db.health_rows()[a.id]["live"] is None
    for status in (JOB_SAVED, JOB_SAVED, JOB_ERROR):
        j = db.create_job(1, a.id, "sp", "A")
        db.update_job(j, status)
    j = db.create_job(1, a.id, "sp", "A")
    db.init_steps(j)
    db.set_step(j, "login", STEP_ERROR, "chuyển sang trang đăng nhập")
    db.create_job(1, b.id, "sp", "B", scheduled_at="2030-01-01 08:00:00")
    act = db.shop_activity("2000-01-01")
    assert act[a.id]["saved_24h"] == 2 and act[a.id]["errors_24h"] == 1 and act[a.id]["last_saved"]
    assert act[a.id]["last_login_error"] and act[b.id]["scheduled"] == 1
    assert db.shop_activity("2100-01-01")[a.id]["saved_24h"] == 0
    assert health.Activity(**act[a.id]).saved_24h == 2
    db.close()


# ------------------------------------------------------------------ trang mô phỏng
LIST_HTML = """<!doctype html><meta charset=utf-8><body><div id=tabs></div><script>
const q = new URLSearchParams(location.search);
setTimeout(() => {
  if (q.has('blank')) return;
  const tabs = [['Tất cả', 12], ['Đang hoạt động', 10], ['Vi phạm', +(q.get('viol') || 1)], ['Đang được duyệt', 1],
                ['Chưa được đăng', 0]];
  for (const [t, n] of tabs) { const d = document.createElement('div'); d.className = 'eds-tabs__nav-tab';
    d.innerHTML = '<span>' + t + '</span> <span class="count">(' + n + ')</span>'; tabs_el.appendChild(d); }
}, 400);
const tabs_el = document.getElementById('tabs');
</script>"""
ACCOUNT_HTML = """<!doctype html><meta charset=utf-8><body><h1>Sức khỏe Shop</h1>
<div class=card><div class=title>Điểm Sao Quả Tạ</div><div class=num>2</div><div>Trong quý này</div></div>"""


async def _scan_run(tmp_path, products_url):
    from playwright.async_api import async_playwright
    cfg = {"login_url_markers": ["/account/signin"],
           "health": {"products_url": products_url, "ready_timeout_sec": 3, "account_timeout_sec": 2,
                      "account_url": "https://banhang.shopee.vn/portal/accounthealth/home"}}
    async with async_playwright() as p:
        browser = await _launch(p)
        context = await browser.new_context()

        async def portal(route):
            url = route.request.url
            body = ACCOUNT_HTML if "accounthealth" in url else LIST_HTML
            await route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)

        await context.route("**/portal/**", portal)
        await context.route("**/account/**", lambda r: r.fulfill(status=200, content_type="text/html",
                                                                  body="<p>Đăng nhập</p>"))
        res = await health.scan_shop(context, cfg, tmp_path / "diag", tag="t")
        assert context.pages == []
        await browser.close()
    return res


def test_scan_reads_counts_and_penalty(tmp_path):
    res = asyncio.run(_scan_run(tmp_path, "https://banhang.shopee.vn/portal/product/list/all?viol=3"))
    assert res.logged_in is True
    assert res.counts == {"live": 10, "violation": 3, "reviewing": 1, "unpublished": 0}
    assert res.penalty == 2 and "Vi phạm 3" in res.detail and not res.debug_file


def test_scan_detects_logout(tmp_path):
    res = asyncio.run(_scan_run(tmp_path, "https://banhang.shopee.vn/account/signin?next=list"))
    assert res.logged_in is False and "đăng xuất" in res.detail


def test_scan_unreadable_saves_debug(tmp_path):
    res = asyncio.run(_scan_run(tmp_path, "https://banhang.shopee.vn/portal/product/list/all?blank=1"))
    assert res.counts == {} and res.penalty == 2 and res.logged_in is True
    assert "không đọc được số sản phẩm" in res.detail
    assert res.debug_file and os.path.exists(res.debug_file)


# ------------------------------------------------------------------ kiểm tra hàng loạt
QtCore = pytest.importorskip("PySide6.QtCore")


class _Signals(QtCore.QObject):
    opened = QtCore.Signal(int, str)
    open_aborted = QtCore.Signal(int, str)
    check_done = QtCore.Signal(int, object, bool)


class _Browser:
    def __init__(self):
        self.open, self.closed, self.futures = set(), [], {}

    def is_open(self, pid):
        return pid in self.open

    def run_with_context(self, pid, fn):
        f = Future()
        self.futures[pid] = f
        return f

    def close_profile(self, pid):
        self.closed.append(pid)
        self.open.discard(pid)


class _Main(QtCore.QObject):
    def __init__(self, db):
        super().__init__()
        self.db, self.browser, self.signals = db, _Browser(), _Signals()
        self.profiles, self.opening, self.open_calls = {}, set(), []

    def is_opening(self, pid):
        return pid in self.opening

    def open_ids(self, ids, interactive=True, allow_no_proxy=False):
        self.open_calls.append((list(ids), interactive, allow_no_proxy))
        ok = [i for i in ids if self.profiles[i].proxy is not None or allow_no_proxy]
        self.opening.update(ok)
        return ok


def test_checker_queue_parallel_and_close(tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])  # noqa: F841
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    from app_shoppe.gui import health_tab
    monkeypatch.setattr(health_tab, "load_config", lambda: {})
    db = Database(tmp_path / "app.db")
    main = _Main(db)
    for name, proxy in (("A", "1.1.1.1:80"), ("B", "1.1.1.2:80"), ("C", "1.1.1.3:80"), ("D", None)):
        p = db.add_profile(Profile(name=name, proxy=parse_proxy(proxy) if proxy else None))
        main.profiles[p.id] = p
    a, b, c, d = list(main.profiles)
    main.browser.open.add(a)                       # A đang mở sẵn (người dùng mở): kiểm tra xong không đóng
    chk = health_tab.HealthChecker(main, parallel=2)
    done = []
    chk.finished.connect(lambda: done.append(1))
    assert chk.start([a, b, c, d]) == 4
    assert a in main.browser.futures and chk.waiting_open == {b}   # 2 shop cùng lúc
    assert main.open_calls[0] == ([b], False, False)
    main.browser.open.add(b)
    main.signals.opened.emit(b, "chrome")
    assert b in main.browser.futures
    main.browser.futures[a].set_result(health.HealthScan(logged_in=True, counts={"violation": 0}))
    app.processEvents()
    # A xong -> tới C (đủ 2 shop cùng lúc, D còn chờ)
    assert chk.waiting_open == {c} and chk.queue == [d]
    main.browser.futures[b].set_result(health.HealthScan(logged_in=False, detail="văng"))
    app.processEvents()
    # B xong -> tới D: không có proxy -> bỏ qua, ghi lý do
    assert "chưa có proxy" in db.health_rows()[d]["detail"] and not chk.queue
    main.signals.open_aborted.emit(c, "Proxy lỗi")
    app.processEvents()
    assert main.browser.closed == [b]              # chỉ đóng shop do app tự mở
    rows = db.health_rows()
    assert rows[a]["logged_in"] == 1 and rows[b]["logged_in"] == 0 and "Proxy lỗi" in rows[c]["detail"]
    assert done and not chk.busy(a) and not chk.busy(c)
    db.close()


def test_verdict_logged_in_flag():
    t = lambda h: (NOW - timedelta(hours=h)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    assert health.evaluate(_profile(), None, health.Activity(), now=NOW).logged_in is None
    assert health.evaluate(_profile(), _scan(at=t(5), logged_in=0), health.Activity(last_saved=t(1)),
                           now=NOW).logged_in is True
    assert health.evaluate(_profile(), _scan(at=t(1), logged_in=0), health.Activity(last_saved=t(5)),
                           now=NOW).logged_in is False
