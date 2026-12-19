"""Điều phối lượt đăng: đăng theo nhịp (Chờ đến giờ), dời giờ, hạn mức, hủy, chạy ngay, nhớ ngành hàng."""

import json
import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from app_shoppe import pacing  # noqa: E402
from app_shoppe.db import (  # noqa: E402
    JOB_CANCELLED, JOB_EXISTS, JOB_SAVED, JOB_SCHEDULED, JOB_WAITING, STEP_OK, STEP_WARN, Database, Profile,
)
from app_shoppe.gui import posting  # noqa: E402
from app_shoppe.products import Product  # noqa: E402
from app_shoppe.shopee_poster import PostOptions, PostPayload  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class FakeSignals(QtCore.QObject):
    opened = QtCore.Signal(int, str)
    open_aborted = QtCore.Signal(int, str)


class FakeBrowser:
    def __init__(self):
        self.open = set()
        self.dispatched = []

    def is_open(self, pid):
        return pid in self.open

    def run_with_context(self, pid, fn):
        self.dispatched.append(pid)
        from concurrent.futures import Future
        f = Future()
        f.set_result(None)
        return f

    def submit(self, coro):
        coro.close()
        from concurrent.futures import Future
        f = Future()
        f.set_result(None)
        return f


class FakeMain(QtCore.QObject):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.browser = FakeBrowser()
        self.signals = FakeSignals()
        self.profiles = {}
        self.open_calls = []

    def open_ids(self, ids, interactive=True, allow_no_proxy=False):
        self.open_calls.append((list(ids), interactive, allow_no_proxy))
        return list(ids)


@pytest.fixture
def env(app, tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(posting, "build_payload",
                        lambda job_id, product, price, stock, frame="": PostPayload(job_id, product.name, "", []))
    monkeypatch.setattr(posting, "load_config", lambda: {})
    db = Database(tmp_path / "app.db")
    main = FakeMain(db)
    for name in ("Shop A", "Shop B"):
        prof = db.add_profile(Profile(name=name))
        main.profiles[prof.id] = prof
        main.browser.open.add(prof.id)
    products = [db.add_product(Product(name=f"Trà số {i} hộp 30 gói", weight_text="100 g")) for i in range(3)]
    ctl = posting.PostingController(main)
    ctl.timer.stop()
    yield db, main, ctl, products
    db.close()


ALL_DAY = pacing.PaceConfig(per_day=10, gap_min=5, gap_max=10, start="00:00", end="23:59")


def _closed_window() -> pacing.PaceConfig:
    """Khung giờ không chứa giờ hiện tại (lượt phải chờ)."""
    start, end = ("13:00", "14:00") if datetime.now().hour < 12 else ("01:00", "02:00")
    return pacing.PaceConfig(per_day=10, gap_min=0, gap_max=0, start=start, end=end)


def _req(products, pids, pace=ALL_DAY, **kw):
    return posting.PostRequest(products, pids, None, None, PostOptions(), True, pace=pace, **kw)


def test_schedule_then_tick_runs_one_per_shop(env):
    db, main, ctl, products = env
    pids = list(main.profiles)
    created, skipped = ctl.start(_req(products, pids))
    assert (created, skipped) == (6, 0)
    rows = db.scheduled_jobs()
    assert len(rows) == 6 and all(r["status"] == JOB_SCHEDULED for r in rows)
    for pid in pids:
        times = [pacing.parse_time(r["scheduled_at"]) for r in db.scheduled_jobs(pid)]
        assert all(b - a >= timedelta(minutes=5) for a, b in zip(times, times[1:]))
    assert json.loads(rows[0]["options"])["pace"]["gap_min"] == 5
    ctl.tick()
    assert sorted(main.browser.dispatched) == sorted(pids)          # mỗi shop chạy 1 lượt
    assert len(db.scheduled_jobs()) == 4
    started = [r for r in db.list_jobs() if r["status"] == JOB_WAITING]
    assert len(started) == 2 and all(r["started_at"] for r in started)
    # tạo lại cùng sản phẩm, cùng shop: bỏ qua cặp đã có trong lịch chờ
    created, skipped = ctl.start(_req(products, pids))
    assert created == 2 and skipped == 4      # 2 lượt đã chạy (chưa lưu) được tạo lại, 4 lượt đang chờ bị bỏ qua


def test_overdue_jobs_are_spread_out_again(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    ctl.start(_req(products, [pid]))
    past = pacing.fmt_time(datetime.now() - timedelta(hours=1))
    for r in db.scheduled_jobs(pid):           # giả lập app tắt: cả 3 lượt đều quá hạn
        db.reschedule_job(r["id"], past, "")
    ctl.tick()
    assert main.browser.dispatched == [pid]    # chỉ 1 lượt chạy
    ctl.tick()                                 # lượt còn lại: phải nghỉ sau lượt vừa chạy -> dời
    rows = db.scheduled_jobs(pid)
    assert len(rows) == 2 and main.browser.dispatched == [pid]
    times = [pacing.parse_time(r["scheduled_at"]) for r in rows]
    assert times[0] >= datetime.now() + timedelta(minutes=4) and times[1] - times[0] >= timedelta(minutes=5)
    assert all("Dời tới" in r["message"] and "nghỉ" in r["message"] for r in rows)


def test_quota_per_day_moves_rest_to_next_days(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    pace = pacing.PaceConfig(per_day=1, gap_min=0, gap_max=0, start="00:00", end="23:59")
    ctl.start(_req(products, [pid], pace=pace))
    days = sorted(pacing.parse_time(r["scheduled_at"]).date() for r in db.scheduled_jobs(pid))
    today = datetime.now().date()
    assert days == [today, today + timedelta(days=1), today + timedelta(days=2)]


def test_preview_counts_existing_history(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    pace = pacing.PaceConfig(per_day=2, gap_min=0, gap_max=0, start="00:00", end="23:59")
    db.create_job(products[0].id, pid, "x", "Shop A")         # đã chạy 1 lượt hôm nay
    times = ctl.preview([p.id for p in products], [pid], pace)
    today = datetime.now().date()
    assert [t.date() for t in times] == [today, today + timedelta(days=1), today + timedelta(days=1)]


def test_cancel_and_run_now(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    ctl.start(_req(products[:2], [pid], pace=_closed_window()))
    a, b = [r["id"] for r in db.scheduled_jobs(pid)]
    assert ctl.can_cancel(a)
    ctl.cancel([a])
    assert db.get_job(a)["status"] == JOB_CANCELLED and not ctl.can_cancel(a)
    ctl.tick()
    assert main.browser.dispatched == []
    assert ctl.run_now([b]) == 1
    ctl.tick()                                   # chạy ngay dù ngoài khung giờ
    assert main.browser.dispatched == [pid] and db.get_job(b)["status"] == JOB_WAITING


def test_scheduled_job_opens_closed_profile_without_dialogs(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    main.browser.open.discard(pid)
    ctl.start(_req(products[:1], [pid], allow_no_proxy=True))
    ctl.tick()
    assert main.open_calls == [([pid], False, True)]
    assert ctl.waiting[pid]


def test_scheduled_job_skipped_when_already_on_shop(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    ctl.start(_req(products[:1], [pid]))
    db.record_shop_post(products[0].id, pid, products[0].name, "Shop A", "posted")
    ctl.tick()
    row = db.list_jobs()[0]
    assert row["status"] == JOB_CANCELLED and "đã ghi nhận có trên shop" in row["message"]
    assert main.browser.dispatched == []


def test_db_keeps_scheduled_jobs_and_start_log(env, tmp_path):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    ctl.start(_req(products[:2], [pid], pace=_closed_window()))
    done = db.create_job(products[2].id, pid, "x", "Shop A")
    db.update_job(done, JOB_SAVED)
    exists = db.create_job(products[2].id, pid, "x", "Shop A")
    db.update_job(exists, JOB_EXISTS)
    assert len(db.started_times(pid)) == 1          # lượt "có sẵn trên shop" không tính hạn mức
    db.interrupt_active_jobs()
    db.clear_finished_jobs()
    assert [r["status"] for r in db.list_jobs()] == [JOB_SCHEDULED, JOB_SCHEDULED]
    assert len(db.started_times(pid)) == 1          # xóa lịch sử vẫn nhớ giờ đã chạy
    db.close()
    db2 = Database(tmp_path / "app.db")             # mở lại app: lượt chờ vẫn còn
    assert len(db2.scheduled_jobs(pid)) == 2
    db2.close()


def test_learn_category(env):
    db, main, ctl, products = env
    pid = next(iter(main.profiles))
    job = db.create_job(products[0].id, pid, "x", "Shop A")
    db.init_steps(job)
    learned = []
    ctl.product_learned.connect(learned.append)
    ctl._on_learn(job, "category", "Thực phẩm và đồ uống > Đồ uống > Trà")
    assert db.get_product(products[0].id).category == "Thực phẩm và đồ uống > Đồ uống > Trà"
    assert learned == [products[0].id]
    step = {r["key"]: r for r in db.list_steps(job)}["category"]
    assert step["status"] == STEP_OK and "nhớ" in step["detail"]
    ctl._on_learn(job, "category", "Thực phẩm và đồ uống > Đồ uống > Cà phê")   # khác: không ghi đè, báo
    assert db.get_product(products[0].id).category.endswith("Trà")
    assert {r["key"]: r for r in db.list_steps(job)}["category"]["status"] == STEP_WARN
