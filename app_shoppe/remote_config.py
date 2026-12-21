"""Cài đặt do người bán phần mềm đặt từ trang quản trị (phần "config" trong docs/API.md).

Mỗi mục có hai kiểu:
- đặt sẵn (locked=false): ghi vào cài đặt trên máy mỗi khi người bán đổi giá trị, sau đó khách vẫn đổi lại được.
- bắt buộc (locked=true): luôn dùng giá trị của người bán, ô trong app bị khóa.

Tên mục khớp config/app_settings.php bên repo api_products; thêm mục thì thêm cả hai nơi.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import replace

from . import shopee_poster

log = logging.getLogger(__name__)
STATE_KEY = "remote_config"
LOCKED_TIP = "Người bán phần mềm đặt mục này, không đổi được trong app."
DEFAULT_CONTACT = "người bán phần mềm"


# ====================================================================== kiểu giá trị: JSON -> chuỗi lưu trong database
def _bool(v) -> str:
    if not isinstance(v, bool):
        raise ValueError("phải là true / false")
    return "1" if v else "0"


def _number(lo: float, hi: float, whole: bool = True, empty: bool = False):
    def conv(v) -> str:
        if v is None and empty:
            return ""
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi or (whole and v != int(v)):
            raise ValueError(f"phải là số từ {lo} đến {hi}")
        return str(int(v)) if whole else f"{v:g}"
    return conv


def _choice(*options: str):
    def conv(v) -> str:
        if str(v) not in options:
            raise ValueError("không có trong danh sách")
        return str(v)
    return conv


def _text(limit: int):
    def conv(v) -> str:
        if not isinstance(v, str) or len(v) > limit:
            raise ValueError(f"phải là chữ, tối đa {limit} ký tự")
        return v.strip()
    return conv


def _time(v) -> str:
    if not isinstance(v, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
        raise ValueError("phải có dạng 08:00")
    return v


# tên mục trên máy chủ -> (các khóa trong bảng settings, cách đổi). Hai khóa: giá trị là [từ, đến].
SPECS: dict = {
    "post_brand": (("post_brand",), _text(80)),
    "post_default_price": (("post_default_price",), _number(0, 1_000_000_000, empty=True)),
    "post_default_stock": (("post_default_stock",), _number(0, 10_000_000, empty=True)),
    "post_check_existing": (("post_check_existing",), _bool),
    "post_auto_save": (("post_auto_save",), _bool),
    "post_save_mode": (("post_save_mode",), _choice("show", "hide")),
    "post_tabs_per_profile": (("post_tabs_per_profile",), _number(1, 10)),
    "post_pace": (("post_pace",), _bool),
    "post_pace_per_day": (("post_pace_per_day",), _number(0, 500)),
    "post_pace_gap": (("post_pace_gap_min", "post_pace_gap_max"), _number(0, 240)),
    "post_pace_window": (("post_pace_start", "post_pace_end"), _time),
    "post_var_spin": (("post_var_spin",), _bool),
    "post_var_shuffle": (("post_var_shuffle",), _bool),
    "post_var_price_pct": (("post_var_price_pct",), _number(0, 20, whole=False)),
    "post_var_price_round": (("post_var_price_round",), _choice("100", "500", "1000", "5000")),
    "browser_channel": (("browser_channel",), _choice("chrome", "msedge", "chromium")),
    "open_delay_sec": (("open_delay_sec",), _number(0, 120)),
    "check_before_open": (("check_before_open",), _bool),
    "check_workers": (("check_workers",), _number(1, 32)),
    "tg_on_batch": (("tg_on_batch",), _bool),
    "tg_on_problem": (("tg_on_problem",), _bool),
    "tg_on_health": (("tg_on_health",), _bool),
    "tg_daily": (("tg_daily",), _bool),
    "tg_daily_time": (("tg_daily_time",), _time),
    "auto_check_update": (("auto_check_update",), _bool),
}


def _parse(name: str, value) -> dict[str, str]:
    """Giá trị của một mục -> {khóa trong database: chuỗi}. Sai kiểu thì ValueError."""
    keys, conv = SPECS[name]
    if len(keys) == 1:
        return {keys[0]: conv(value)}
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("phải có hai giá trị [từ, đến]")
    return dict(zip(keys, (conv(v) for v in value)))


# ====================================================================== nhận, nhớ, khôi phục
def _load(db) -> dict:
    try:
        state = json.loads(db.get_setting(STATE_KEY) or "{}")
    except ValueError:
        state = {}
    return state if isinstance(state, dict) else {}


def _activate(db, state: dict) -> None:
    db.locked_settings = frozenset(state.get("locked") or ())
    shopee_poster.set_remote_form(state.get("form"))


def restore(db) -> None:
    """Khi mở app: dùng lại cài đặt nhận lần trước, kể cả lúc chưa nối được máy chủ."""
    _activate(db, _load(db))


def apply(db, config) -> bool:
    """Áp phần "config" máy chủ vừa trả. Trả về True nếu có gì thay đổi. Máy chủ bản cũ không gửi thì giữ nguyên."""
    if not isinstance(config, dict):
        return False
    old = _load(db)
    sent = config.get("settings")
    values: dict[str, str] = {}
    locked: set[str] = set()
    for name, item in (sent.items() if isinstance(sent, dict) else ()):
        if name not in SPECS or not isinstance(item, dict):
            continue        # mục của bản app mới hơn
        try:
            parsed = _parse(name, item.get("value"))
        except ValueError as exc:
            log.warning("Bỏ qua cài đặt %s từ máy chủ: %s", name, exc)
            continue
        values.update(parsed)
        if item.get("locked") is True:
            locked.update(parsed)
    form = config.get("form")
    state = {"values": values, "locked": sorted(locked), "form": form if isinstance(form, dict) else {},
             "contact": str(config.get("contact") or "").strip()[:200], "notices": _notices(config.get("notices"))}
    before = old.get("values") or {}
    db.locked_settings = frozenset()    # mở khóa để ghi giá trị mới
    for key, value in values.items():
        # Đặt sẵn: chỉ ghi khi người bán vừa đổi, không đè lựa chọn của khách ở các lần hỏi sau
        if (key in locked or before.get(key) != value) and db.get_setting(key) != value:
            db.set_setting(key, value)
    if state != old:
        db.set_setting(STATE_KEY, json.dumps(state, ensure_ascii=False))
    _activate(db, state)
    if state != old:
        log.info("Nhận cài đặt từ máy chủ: %d mục, %d mục bắt buộc", len(values), len(locked))
    return state != old


# ====================================================================== thông báo của người bán
READ_KEY = "notices_read"


def _notices(sent) -> list[dict]:
    """Phần "notices" của config: [{id, text, level}], bỏ dòng sai kiểu."""
    out = []
    for n in sent if isinstance(sent, list) else []:
        if isinstance(n, dict) and isinstance(n.get("id"), int) and isinstance(n.get("text"), str) and n["text"].strip():
            out.append({"id": n["id"], "text": n["text"].strip()[:500], "level": "warn" if n.get("level") == "warn" else "info"})
    return out[:10]


def _read_ids(db) -> set[int]:
    try:
        ids = json.loads(db.get_setting(READ_KEY) or "[]")
    except ValueError:
        return set()
    return {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()


def notices(db) -> list[dict]:
    """Thông báo còn hiện: người bán đang gửi và khách chưa bấm Đã đọc."""
    read = _read_ids(db)
    return [n for n in _load(db).get("notices") or [] if n["id"] not in read]


def mark_read(db, notice_id: int) -> None:
    """Khách bấm Đã đọc. Chỉ giữ id của thông báo người bán còn gửi để danh sách không dài mãi."""
    live = {n["id"] for n in _load(db).get("notices") or []}
    db.set_setting(READ_KEY, json.dumps(sorted((_read_ids(db) & live) | {notice_id})))


# ====================================================================== câu liên hệ
def contact(db) -> str:
    return (_load(db).get("contact") or DEFAULT_CONTACT).rstrip(".")


def support_text(db) -> str:
    """Hiện ở trang đăng nhập."""
    return f"Chưa có tài khoản hoặc hết hạn? Liên hệ {contact(db)}."


def renew_text(db) -> str:
    """Hiện ở hộp thoại Tài khoản và khi hết số shop của gói."""
    return f"Cần gia hạn hoặc đổi gói? Liên hệ {contact(db)}."


# ====================================================================== ép mục bắt buộc vào lượt đăng
def _locked_fields(db, mapping: dict) -> dict:
    """{tên trường: giá trị} của các mục đang bị khóa. mapping: khóa database -> (tên trường, cách đọc)."""
    return {attr: read(db.get_setting(key)) for key, (attr, read) in mapping.items() if key in db.locked_settings}


def _flag(text: str) -> bool:
    return text == "1"


def force_options(db, opts):
    """PostOptions với các mục bắt buộc. Cần cho lượt xếp lịch từ trước khi người bán đổi cài đặt."""
    return replace(opts, **_locked_fields(db, {
        "post_brand": ("brand", str), "post_check_existing": ("check_existing", _flag),
        "post_auto_save": ("auto_save", _flag), "post_save_mode": ("save_mode", str),
        "post_tabs_per_profile": ("tabs_per_profile", int)}))


def force_pace(db, pace):
    return replace(pace, **_locked_fields(db, {
        "post_pace_per_day": ("per_day", int), "post_pace_gap_min": ("gap_min", float),
        "post_pace_gap_max": ("gap_max", float), "post_pace_start": ("start", str), "post_pace_end": ("end", str)}))


def force_variation(db, var):
    return replace(var, **_locked_fields(db, {
        "post_var_spin": ("spin", _flag), "post_var_shuffle": ("shuffle_bullets", _flag),
        "post_var_price_pct": ("price_pct", float), "post_var_price_round": ("price_round", int)}))


def force_default(db, key: str, value: int | None) -> int | None:
    """Giá, kho mặc định."""
    if key not in db.locked_settings:
        return value
    text = db.get_setting(key)
    return int(text) if text else None
