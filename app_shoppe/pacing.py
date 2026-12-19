"""Đăng theo nhịp: giới hạn số lượt mỗi shop mỗi ngày, nghỉ ngẫu nhiên giữa 2 lượt, chỉ chạy trong khung giờ.

Phần này chỉ tính giờ (không đụng giao diện / trình duyệt) để kiểm thử được:
- plan(): xếp giờ dự kiến cho các lượt mới của MỘT shop.
- decide(): đến giờ chạy một lượt thì kiểm tra lại (app có thể đã tắt qua đêm, nhiều lượt cùng tới hạn):
  được chạy ngay, hay phải dời tới giờ nào.
"""

from __future__ import annotations

import random
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta

TIME_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass
class PaceConfig:
    per_day: int = 10          # tối đa số lượt mỗi shop mỗi ngày (0 = không giới hạn)
    gap_min: float = 3.0       # nghỉ ngẫu nhiên giữa 2 lượt trên cùng shop (phút)
    gap_max: float = 8.0
    start: str = "08:00"       # khung giờ được đăng
    end: str = "22:00"

    # ------------------------------------------------------------ tiện ích
    @property
    def start_time(self) -> time:
        return parse_hhmm(self.start, time(0, 0))

    @property
    def end_time(self) -> time:
        return parse_hhmm(self.end, time(23, 59))

    def problem(self) -> str:
        """Lý do cấu hình không dùng được ("" = hợp lệ)."""
        if self.per_day < 0:
            return "Số lượt mỗi ngày không được âm"
        if self.gap_min < 0 or self.gap_max < self.gap_min:
            return "Thời gian nghỉ: \"đến\" phải lớn hơn hoặc bằng \"từ\""
        if self.start_time >= self.end_time:
            return "Khung giờ: giờ kết thúc phải sau giờ bắt đầu"
        return ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> PaceConfig:
        d = d or {}
        base = cls()
        try:
            return cls(per_day=int(d.get("per_day", base.per_day)),
                       gap_min=float(d.get("gap_min", base.gap_min)),
                       gap_max=float(d.get("gap_max", base.gap_max)),
                       start=str(d.get("start", base.start)), end=str(d.get("end", base.end)))
        except (TypeError, ValueError):
            return base

    def in_window(self, t: datetime) -> bool:
        return self.start_time <= t.time() < self.end_time

    def window_start(self, day: date) -> datetime:
        return datetime.combine(day, self.start_time)

    def gap(self, rng: random.Random) -> timedelta:
        return timedelta(minutes=rng.uniform(self.gap_min, max(self.gap_min, self.gap_max)))

    def jitter(self, rng: random.Random) -> timedelta:
        """Lệch ngẫu nhiên vài phút đầu khung giờ để các shop không cùng bắt đầu đúng 08:00:00."""
        return timedelta(minutes=rng.uniform(0, max(1.0, self.gap_max)))


def parse_hhmm(text: str, default: time) -> time:
    try:
        h, m = str(text).strip().split(":")[:2]
        return time(int(h), int(m))
    except (ValueError, TypeError):
        return default


def parse_time(text: str) -> datetime | None:
    try:
        return datetime.strptime(str(text)[:19], TIME_FMT)
    except (TypeError, ValueError):
        return None


def fmt_time(t: datetime) -> str:
    return t.strftime(TIME_FMT)


def _fit(cfg: PaceConfig, t: datetime, counts: dict[date, int], rng: random.Random) -> datetime:
    """Đưa giờ t vào khung giờ và vào ngày còn hạn mức."""
    for _ in range(3660):  # tối đa ~10 năm, tránh lặp vô hạn
        if t.time() < cfg.start_time:
            t = cfg.window_start(t.date()) + cfg.jitter(rng)
        if t.time() >= cfg.end_time or not cfg.in_window(t):
            t = cfg.window_start(t.date() + timedelta(days=1)) + cfg.jitter(rng)
            continue
        if cfg.per_day and counts.get(t.date(), 0) >= cfg.per_day:
            t = cfg.window_start(t.date() + timedelta(days=1)) + cfg.jitter(rng)
            continue
        return t
    return t


def plan(cfg: PaceConfig, earliest: datetime, n: int, counts: dict[date, int] | None = None,
         last: datetime | None = None, rng: random.Random | None = None) -> list[datetime]:
    """Giờ dự kiến cho n lượt mới của một shop.

    counts: số lượt đã chạy / đã xếp lịch theo ngày; last: giờ của lượt gần nhất (đã chạy hoặc đã xếp).
    Lượt đầu chạy ngay (nếu đang trong khung giờ, còn hạn mức và đã nghỉ đủ sau lượt trước).
    """
    rng = rng or random.Random()
    counts = dict(counts or {})
    out: list[datetime] = []
    for _ in range(max(0, n)):
        t = earliest
        if last is not None and last + timedelta(minutes=cfg.gap_min) > t:
            t = last + cfg.gap(rng)
        t = _fit(cfg, t, counts, rng)
        out.append(t)
        counts[t.date()] = counts.get(t.date(), 0) + 1
        last = t
    return out


def decide(cfg: PaceConfig, now: datetime, started: list[datetime],
           rng: random.Random | None = None) -> tuple[datetime | None, str]:
    """Lượt tới hạn: (None, "") = chạy ngay được; ngược lại (giờ phải dời tới, lý do)."""
    rng = rng or random.Random()
    counts: dict[date, int] = {}
    for t in started:
        counts[t.date()] = counts.get(t.date(), 0) + 1
    last = max(started) if started else None
    ok_window = cfg.in_window(now)
    ok_quota = not cfg.per_day or counts.get(now.date(), 0) < cfg.per_day
    ok_gap = last is None or now >= last + timedelta(minutes=cfg.gap_min)
    if ok_window and ok_quota and ok_gap:
        return None, ""
    if not ok_window:
        why = f"ngoài khung giờ {cfg.start}-{cfg.end}"
    elif not ok_quota:
        why = f"shop đã chạy đủ {cfg.per_day} lượt hôm nay"
    else:
        why = "nghỉ giữa 2 lượt trên cùng shop"
    t = now if ok_gap or last is None else last + cfg.gap(rng)
    return _fit(cfg, max(t, now), counts, rng), why


def summarize(times: list[datetime], now: datetime) -> str:
    """'hôm nay 12 lượt, 20/12: 8 lượt' - tóm tắt lịch theo ngày."""
    if not times:
        return "không có lượt nào"
    by_day: dict[date, int] = {}
    for t in times:
        by_day[t.date()] = by_day.get(t.date(), 0) + 1
    parts = []
    for d in sorted(by_day):
        label = "hôm nay" if d == now.date() else ("ngày mai" if d == now.date() + timedelta(days=1)
                                                   else d.strftime("%d/%m"))
        parts.append(f"{label} {by_day[d]} lượt")
    if len(parts) > 4:
        parts = parts[:3] + [f"... tới {max(by_day).strftime('%d/%m')}"]
    return ", ".join(parts)


def when_text(t: datetime, now: datetime) -> str:
    """'14:35' (hôm nay), '08:12 ngày mai', '08:12 21/12'."""
    if t.date() == now.date():
        return t.strftime("%H:%M")
    if t.date() == now.date() + timedelta(days=1):
        return t.strftime("%H:%M ngày mai")
    return t.strftime("%H:%M %d/%m")
