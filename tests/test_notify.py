"""Báo qua Telegram: gửi tin, lấy Chat ID, lỗi dễ hiểu, sự kiện trong app (máy chủ Telegram giả, chạy trong máy)."""

import json
import os
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app_shoppe import health, notify
from app_shoppe.db import (JOB_CANCELLED, JOB_ERROR, JOB_EXISTS, JOB_NEED_CATEGORY, JOB_SAVED, STEP_WARN, Database,
                           Profile)

TOKEN = "123456:GOODTOKEN"


class FakeTelegram(BaseHTTPRequestHandler):
    sent: list = []
    updates: list = []

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        _, bot, method = self.path.split("/")
        if bot != "bot" + TOKEN:
            return self._reply(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
        if method == "getMe":
            return self._reply(200, {"ok": True, "result": {"username": "moctam_bot"}})
        if method == "getUpdates":
            return self._reply(200, {"ok": True, "result": FakeTelegram.updates})
        if method == "sendMessage":
            if str(body.get("chat_id")) != "42":
                return self._reply(400, {"ok": False, "description": "Bad Request: chat not found"})
            FakeTelegram.sent.append(body)
            return self._reply(200, {"ok": True, "result": {"message_id": 1}})
        return self._reply(404, {"ok": False, "description": "Not Found"})

    def _reply(self, code, data):
        raw = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


@pytest.fixture
def tg(monkeypatch):
    FakeTelegram.sent, FakeTelegram.updates = [], []
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeTelegram)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    monkeypatch.setattr(notify, "API_BASE", base)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    yield FakeTelegram
    srv.shutdown()


def _st(**kw):
    base = dict(enabled=True, token=TOKEN, chat_id="42")
    base.update(kw)
    return notify.TelegramSettings(**base)


def test_send_and_errors(tg):
    notify.send(_st(), "<b>xin chào</b> & ")
    assert tg.sent[-1]["text"] == "<b>xin chào</b> & " and tg.sent[-1]["parse_mode"] == "HTML"
    with pytest.raises(notify.TelegramError, match="Bot token sai"):
        notify.send(_st(token="1:BAD"), "x")
    with pytest.raises(notify.TelegramError, match="Chat ID sai"):
        notify.send(_st(chat_id="7"), "x")
    with pytest.raises(notify.TelegramError, match="Chưa nhập Bot token"):
        notify.send(_st(token=""), "x")
    with pytest.raises(notify.TelegramError, match="Proxy gửi tin viết sai"):
        notify.send(_st(proxy="abc:def:ghi:jkl:mno"), "x")
    notify.send(_st(), "a" * 5000)
    assert len(tg.sent[-1]["text"]) <= notify.MAX_LEN + 2


def test_find_chats_and_bot_name(tg):
    assert notify.bot_name(TOKEN) == "@moctam_bot"
    assert notify.find_chats(TOKEN) == []
    tg.updates = [
        {"update_id": 1, "message": {"chat": {"id": 42, "type": "private", "first_name": "Lan", "username": "lan"}}},
        {"update_id": 2, "my_chat_member": {"chat": {"id": -100, "type": "supergroup", "title": "Nhóm shop"}}},
        {"update_id": 3, "message": {"chat": {"id": 42, "type": "private", "first_name": "Lan"}}},
    ]
    assert notify.find_chats(TOKEN) == [("42", "Tin nhắn riêng: Lan"), ("-100", "Nhóm: Nhóm shop")]


def test_settings_roundtrip_encrypts_token(tmp_path):
    db = Database(tmp_path / "app.db")
    assert notify.TelegramSettings.load(db).ready is False
    st = _st(proxy="http://u:p@1.2.3.4:8000", daily=True, daily_time="20:30", on_health=False)
    st.save(db)
    assert TOKEN not in db.get_setting("tg_token") and db.get_setting("tg_token")
    assert notify.TelegramSettings.load(db) == st
    db.close()


def test_messages_escape_and_limit():
    msg = notify.problem_message([(JOB_ERROR, "Shop <A>", "Trà & cà phê", "lỗi <b>")] * 40)
    assert "Shop &lt;A&gt;" in msg and "Trà &amp; cà phê" in msg and "40 lượt" in msg
    assert "… và 15 dòng khác" in msg
    msg = notify.batch_message({JOB_SAVED: 3, JOB_ERROR: 1}, [(JOB_ERROR, "Shop A", "Trà", "proxy lỗi")], 4)
    assert "Đợt đăng xong</b>: 4 lượt" in msg and "Đã lưu: 3" in msg and "proxy lỗi" in msg
    msg = notify.health_message(5, [("Shop A", ["2 sản phẩm vi phạm"])], [])
    assert "1 có vấn đề" in msg and "2 sản phẩm vi phạm" in msg
    msg = notify.daily_message("19/12/2026", [("Shop A", 5, 1), ("Shop B", 0, 0)], 7, ["Shop C"])
    assert "đã lưu 5 sản phẩm, 1 lượt lỗi" in msg and "Shop B" not in msg and "7 lượt chờ" in msg


# ------------------------------------------------------------------ Notifier trong app
QtCore = pytest.importorskip("PySide6.QtCore")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _Posting(QtCore.QObject):
    job_changed = QtCore.Signal(int)

    def scheduled_count(self):
        return 2


class _Main(QtCore.QObject):
    def __init__(self, db):
        super().__init__()
        self.db, self.posting, self.profiles, self.statuses = db, _Posting(), {}, []

    def status(self, text, ms=0):
        self.statuses.append(text)


def _wait(app, cond, n=200):
    import time
    for _ in range(n):
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def env(app, tg, tmp_path):
    from app_shoppe.gui.notifier import Notifier
    db = Database(tmp_path / "app.db")
    _st().save(db)
    main = _Main(db)
    for name in ("Shop A", "Shop B"):
        p = db.add_profile(Profile(name=name))
        main.profiles[p.id] = p
    n = Notifier(main)
    yield db, main, n, tg
    n.shutdown()
    db.close()


def test_batch_done_message(env, app):
    db, main, n, tg = env
    a, b = list(main.profiles)
    jobs = [db.create_job(1, a, "Trà 1", "Shop A", batch="x1"), db.create_job(1, b, "Trà 1", "Shop B", batch="x1"),
            db.create_job(2, a, "Trà 2", "Shop A", batch="x1")]
    db.update_job(jobs[0], JOB_SAVED)
    main.posting.job_changed.emit(jobs[0])
    db.update_job(jobs[1], JOB_EXISTS)
    main.posting.job_changed.emit(jobs[1])
    app.processEvents()
    assert tg.sent == []                       # còn 1 lượt chưa xong
    db.update_job(jobs[2], JOB_ERROR, "Profile chưa đăng nhập Shopee")
    main.posting.job_changed.emit(jobs[2])
    main.posting.job_changed.emit(jobs[2])     # báo lặp: chỉ gửi 1 lần
    assert _wait(app, lambda: tg.sent)
    text = tg.sent[0]["text"]
    assert "Đợt đăng xong</b>: 3 lượt" in text and "Profile chưa đăng nhập" in text
    assert len([m for m in tg.sent if "Đợt đăng xong" in m["text"]]) == 1
    # lượt lỗi cũng được gom vào tin "cần bạn xem" (gửi khi tới giờ gộp)
    assert len(n.buffer) == 1
    n.flush()
    assert _wait(app, lambda: any("1 lượt cần bạn xem" in m["text"] for m in tg.sent))
    assert db.get_setting("tg_last_ok")


def test_cancelled_batch_and_problem_grouping(env, app):
    db, main, n, tg = env
    a = next(iter(main.profiles))
    j = db.create_job(1, a, "Trà", "Shop A", batch="x2")
    db.update_job(j, JOB_CANCELLED)
    main.posting.job_changed.emit(j)
    k = db.create_job(1, a, "Trà", "Shop A")
    db.update_job(k, JOB_NEED_CATEGORY)
    main.posting.job_changed.emit(k)
    main.posting.job_changed.emit(k)
    assert len(n.buffer) == 1 and n.flush_timer.isActive()
    from app_shoppe.db import JOB_FILLED
    m = db.create_job(2, a, "Cà phê", "Shop A")
    db.init_steps(m)
    db.update_job(m, JOB_FILLED)
    main.posting.job_changed.emit(m)
    assert len(n.buffer) == 1                  # điền xong, không có bước cần kiểm tra: không báo
    db.set_step(m, "attributes", STEP_WARN, "thiếu xuất xứ")
    db.update_job(m, JOB_FILLED, "x")
    main.posting.job_changed.emit(m)
    assert len(n.buffer) == 2
    n.flush()
    assert _wait(app, lambda: tg.sent)
    assert len(tg.sent) == 1 and "2 lượt cần bạn xem" in tg.sent[0]["text"]


def test_disabled_sends_nothing(env, app):
    db, main, n, tg = env
    db.set_setting("tg_enabled", "0")
    a = next(iter(main.profiles))
    j = db.create_job(1, a, "Trà", "Shop A", batch="x3")
    db.update_job(j, JOB_ERROR)
    main.posting.job_changed.emit(j)
    assert n.buffer == [] and not _wait(app, lambda: tg.sent, n=10)


def test_send_error_reported_once(env, app):
    db, main, n, tg = env
    db.set_setting("tg_chat_id", "7")
    n.send("x")
    n.send("y")
    assert _wait(app, lambda: db.get_setting("tg_last_error"))
    _wait(app, lambda: False, n=10)
    assert "Chat ID sai" in db.get_setting("tg_last_error")
    assert len([s for s in main.statuses if "Telegram" in s]) == 1


def test_daily_summary_once_per_day(env, app):
    db, main, n, tg = env
    db.set_setting("tg_daily", "1")
    db.set_setting("tg_daily_time", "21:00")
    a = next(iter(main.profiles))
    j = db.create_job(1, a, "Trà", "Shop A")
    db.update_job(j, JOB_SAVED)
    today = datetime.now()
    assert not n.check_daily(today.replace(hour=20, minute=59))
    assert n.check_daily(today.replace(hour=21, minute=0))
    assert not n.check_daily(today.replace(hour=22, minute=0))
    assert _wait(app, lambda: tg.sent)
    assert "Tóm tắt ngày" in tg.sent[0]["text"] and "Shop A: lưu 1" in tg.sent[0]["text"]
    assert "2 lượt chờ" in tg.sent[0]["text"]


def test_health_message(env, app):
    db, main, n, tg = env
    a, b = list(main.profiles)

    class _Tab:
        def compute(self):
            return [(main.profiles[a], health.Verdict(health.LEVEL_BAD, ["Shop đã bị đăng xuất"], []), None, None),
                    (main.profiles[b], health.Verdict(health.LEVEL_OK, [], []), None, None)]

    main.health_tab = _Tab()
    n.on_health([b])
    assert not _wait(app, lambda: tg.sent, n=10)      # shop vừa kiểm tra đều tốt: không gửi
    n.on_health([a, b])
    assert _wait(app, lambda: tg.sent)
    assert "Kiểm tra sức khỏe 2 shop" in tg.sent[0]["text"] and "đăng xuất" in tg.sent[0]["text"]


def test_settings_dialog(app, tg, tmp_path, monkeypatch):
    from app_shoppe.gui.dialogs import SettingsDialog
    db = Database(tmp_path / "app.db")
    dlg = SettingsDialog(None, db)
    dlg.tg_enabled.setChecked(True)
    dlg.tg_token.setText(TOKEN)
    tg.updates = [{"update_id": 1, "message": {"chat": {"id": 42, "type": "private", "first_name": "Lan"}}}]
    dlg._tg_find_chat()
    assert dlg.tg_chat.text() == "42"
    dlg._tg_test()
    assert "Đã gửi" in dlg.tg_status.text() and "thành công" in tg.sent[-1]["text"]
    dlg.tg_chat.setText("7")
    dlg._tg_test()
    assert "Chat ID sai" in dlg.tg_status.text()
    dlg.tg_chat.setText("42")
    dlg.tg_daily.setChecked(True)
    dlg._save()
    st = notify.TelegramSettings.load(db)
    assert st.ready and st.daily and st.token == TOKEN
    # bật mà thiếu chat ID: không lưu
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg2 = SettingsDialog(None, db)
    dlg2.tg_chat.setText("")
    dlg2._save()
    assert warned and "Chat ID" in warned[0] and notify.TelegramSettings.load(db).chat_id == "42"
    db.close()
