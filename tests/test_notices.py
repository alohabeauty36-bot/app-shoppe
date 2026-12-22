"""Thông báo của người bán: nhận trong config, hiện trên cùng cửa sổ, bấm Đã đọc thì ẩn."""

import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from app_shoppe import remote_config  # noqa: E402
from app_shoppe.db import Database  # noqa: E402
from app_shoppe.gui.notice_bar import NoticeBar  # noqa: E402


@pytest.fixture
def db(tmp_path):
    d = Database(tmp_path / "app.db")
    yield d
    d.close()


def config(notices):
    return {"version": "x", "settings": {}, "form": {}, "contact": "", "notices": notices}


def test_notices_from_config(db):
    assert remote_config.apply(db, config([{"id": 1, "text": " Bảo trì tối nay ", "level": "warn"},
                                           {"id": "2", "text": "sai kiểu"}, {"id": 3, "text": ""},
                                           {"id": 4, "text": "Kho có trà mới", "level": "lạ"}]))
    assert remote_config.notices(db) == [{"id": 1, "text": "Bảo trì tối nay", "level": "warn"},
                                         {"id": 4, "text": "Kho có trà mới", "level": "info"}]
    remote_config.mark_read(db, 1)
    assert [n["id"] for n in remote_config.notices(db)] == [4]
    # Người bán gỡ thông báo 1: danh sách đã đọc chỉ giữ thông báo còn gửi
    assert remote_config.apply(db, config([{"id": 4, "text": "Kho có trà mới", "level": "info"}]))
    remote_config.mark_read(db, 4)
    assert db.get_setting(remote_config.READ_KEY) == "[4]"
    assert not remote_config.apply(db, config([{"id": 4, "text": "Kho có trà mới", "level": "info"}]))
    # Máy chủ cũ không gửi notices: không có thông báo
    remote_config.apply(db, {"settings": {}})
    assert remote_config.notices(db) == []


def test_notice_bar(db):
    QApplication.instance() or QApplication([])
    remote_config.apply(db, config([{"id": 1, "text": "Bảo trì tối nay", "level": "warn"},
                                    {"id": 2, "text": "Kho có trà mới", "level": "info"}]))
    bar = NoticeBar(db)
    assert not bar.isHidden()
    assert [w.text() for w in bar.findChildren(QLabel)] == ["Bảo trì tối nay", "Kho có trà mới"]
    bar.findChildren(QPushButton)[0].click()
    QApplication.processEvents()
    assert [n["id"] for n in remote_config.notices(db)] == [2]
    remote_config.mark_read(db, 2)
    bar.reload()
    assert bar.isHidden()
