"""Đăng theo nhịp: xếp lịch theo hạn mức / ngày, nghỉ ngẫu nhiên, khung giờ."""

import random
from datetime import datetime, timedelta

from app_shoppe import pacing
from app_shoppe.pacing import PaceConfig

CFG = PaceConfig(per_day=3, gap_min=5, gap_max=10, start="08:00", end="22:00")


def test_plan_spacing_quota_and_window():
    now = datetime(2026, 12, 19, 20, 0)
    times = pacing.plan(CFG, now, 7, rng=random.Random(1))
    assert times[0] == now                                   # lượt đầu chạy ngay
    for a, b in zip(times, times[1:]):
        assert b - a >= timedelta(minutes=5)                 # nghỉ ít nhất 5 phút
    for t in times:
        assert CFG.in_window(t)
    days = [t.date() for t in times]
    assert days.count(now.date()) == 3                       # hạn mức 3 lượt / ngày
    assert days.count(now.date() + timedelta(days=1)) == 3
    assert days.count(now.date() + timedelta(days=2)) == 1
    assert times[3].hour == 8                                # sang ngày sau bắt đầu từ 08:xx
    assert times == sorted(times)


def test_plan_outside_window_waits_until_morning():
    now = datetime(2026, 12, 19, 23, 30)
    t = pacing.plan(CFG, now, 1, rng=random.Random(2))[0]
    assert t.date() == datetime(2026, 12, 20).date() and t.hour == 8
    early = datetime(2026, 12, 19, 6, 0)
    t = pacing.plan(CFG, early, 1, rng=random.Random(2))[0]
    assert t.date() == early.date() and t.hour == 8


def test_plan_counts_existing_and_last():
    now = datetime(2026, 12, 19, 10, 0)
    # hôm nay shop đã chạy 2 lượt, lượt gần nhất 9:58 -> lượt mới phải sau 10:03 và chỉ còn 1 lượt hôm nay
    times = pacing.plan(CFG, now, 2, counts={now.date(): 2}, last=datetime(2026, 12, 19, 9, 58),
                        rng=random.Random(3))
    assert times[0] >= datetime(2026, 12, 19, 10, 3)
    assert times[1].date() == now.date() + timedelta(days=1)


def test_unlimited_per_day():
    cfg = PaceConfig(per_day=0, gap_min=0, gap_max=0, start="00:00", end="23:59")
    now = datetime(2026, 12, 19, 10, 0)
    assert pacing.plan(cfg, now, 50) == [now] * 50


def test_decide():
    now = datetime(2026, 12, 19, 10, 0)
    rng = random.Random(4)
    assert pacing.decide(CFG, now, [], rng) == (None, "")
    assert pacing.decide(CFG, now, [now - timedelta(minutes=6)], rng) == (None, "")
    # vừa chạy 2 phút trước -> dời
    t, why = pacing.decide(CFG, now, [now - timedelta(minutes=2)], rng)
    assert t is not None and t >= now - timedelta(minutes=2) + timedelta(minutes=5) and t > now
    assert "nghỉ" in why
    # đủ hạn mức hôm nay -> sáng mai
    t, why = pacing.decide(CFG, now, [now - timedelta(hours=h) for h in (1, 2, 3)], rng)
    assert t.date() == now.date() + timedelta(days=1) and t.hour == 8 and "đủ 3 lượt" in why
    # app mở lại lúc 23:00 với lượt quá hạn -> sáng mai
    t, why = pacing.decide(CFG, datetime(2026, 12, 19, 23, 0), [], rng)
    assert t.date() == now.date() + timedelta(days=1) and "khung giờ" in why
    # hôm qua đủ hạn mức không ảnh hưởng hôm nay
    yesterday = [now - timedelta(days=1, hours=h) for h in (1, 2, 3)]
    assert pacing.decide(CFG, now, yesterday, rng) == (None, "")


def test_config_roundtrip_and_problems():
    cfg = PaceConfig.from_dict(CFG.to_dict())
    assert cfg == CFG
    assert PaceConfig.from_dict({"per_day": "x"}) == PaceConfig()
    assert PaceConfig(start="22:00", end="08:00").problem()
    assert PaceConfig(gap_min=9, gap_max=3).problem()
    assert not CFG.problem()


def test_summarize_and_when_text():
    now = datetime(2026, 12, 19, 10, 0)
    times = [now, now + timedelta(hours=1), now + timedelta(days=1), now + timedelta(days=3)]
    assert pacing.summarize(times, now) == "hôm nay 2 lượt, ngày mai 1 lượt, 22/12 1 lượt"
    assert pacing.when_text(now + timedelta(minutes=5), now) == "10:05"
    assert pacing.when_text(now + timedelta(days=1), now) == "10:00 ngày mai"
    assert pacing.when_text(now + timedelta(days=2), now) == "10:00 21/12"
