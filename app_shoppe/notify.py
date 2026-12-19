"""Báo qua Telegram: gửi tin, lấy Chat ID, các mẫu tin nhắn.

Cài đặt trong app: Cài đặt → thẻ Telegram (bot token được mã hóa như mật khẩu proxy trước khi lưu).
Mạng chặn Telegram thì điền "Proxy gửi tin" (HTTP hoặc SOCKS5, cùng cách viết như proxy của shop).
"""

from __future__ import annotations

import html
import logging
import platform
from dataclasses import dataclass

import requests

from . import secret
from .proxy import ProxyFormatError, parse_proxy

log = logging.getLogger(__name__)

API_BASE = "https://api.telegram.org"
MAX_LEN = 3900          # Telegram tối đa 4096 ký tự / tin
MAX_LINES = 25          # liệt kê tối đa từng ấy dòng, còn lại ghi "... và N lượt khác"


class TelegramError(Exception):
    pass


@dataclass
class TelegramSettings:
    enabled: bool = False
    token: str = ""
    chat_id: str = ""
    proxy: str = ""
    on_batch: bool = True        # đợt đăng xong
    on_problem: bool = True      # lượt lỗi / cần bạn xử lý (gộp mỗi phút)
    on_health: bool = True       # kiểm tra sức khỏe thấy shop có vấn đề
    daily: bool = False          # tóm tắt mỗi ngày
    daily_time: str = "21:00"

    @property
    def ready(self) -> bool:
        return self.enabled and bool(self.token.strip()) and bool(self.chat_id.strip())

    @classmethod
    def load(cls, db) -> TelegramSettings:
        def flag(key: str) -> bool:
            return db.get_setting(key) == "1"

        try:
            token = secret.decrypt(db.get_setting("tg_token"))
        except Exception:  # noqa: BLE001 - chép data sang máy khác: không giải mã được
            token = ""
        try:
            proxy = secret.decrypt(db.get_setting("tg_proxy"))
        except Exception:  # noqa: BLE001
            proxy = ""
        return cls(enabled=flag("tg_enabled"), token=token, chat_id=db.get_setting("tg_chat_id").strip(),
                   proxy=proxy, on_batch=flag("tg_on_batch"), on_problem=flag("tg_on_problem"),
                   on_health=flag("tg_on_health"), daily=flag("tg_daily"),
                   daily_time=db.get_setting("tg_daily_time") or "21:00")

    def save(self, db) -> None:
        db.set_setting("tg_enabled", "1" if self.enabled else "0")
        db.set_setting("tg_token", secret.encrypt(self.token.strip()) if self.token.strip() else "")
        db.set_setting("tg_chat_id", self.chat_id.strip())
        db.set_setting("tg_proxy", secret.encrypt(self.proxy.strip()) if self.proxy.strip() else "")
        for key, value in (("tg_on_batch", self.on_batch), ("tg_on_problem", self.on_problem),
                           ("tg_on_health", self.on_health), ("tg_daily", self.daily)):
            db.set_setting(key, "1" if value else "0")
        db.set_setting("tg_daily_time", self.daily_time)


def _proxies(proxy_text: str) -> dict | None:
    if not proxy_text.strip():
        return None
    try:
        p = parse_proxy(proxy_text)
    except ProxyFormatError as exc:
        raise TelegramError(f"Proxy gửi tin viết sai: {exc}") from exc
    return p.requests_proxies() if p else None


def _call(token: str, method: str, payload: dict | None = None, proxy: str = "", api_base: str | None = None,
          timeout: float = 15.0):
    token = (token or "").strip()
    if not token:
        raise TelegramError("Chưa nhập Bot token")
    url = f"{(api_base or API_BASE).rstrip('/')}/bot{token}/{method}"
    try:
        resp = requests.post(url, json=payload or {}, proxies=_proxies(proxy), timeout=timeout)
    except requests.exceptions.ProxyError as exc:
        raise TelegramError("Không kết nối được proxy gửi tin") from exc
    except (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout) as exc:
        raise TelegramError("Hết thời gian chờ Telegram (mạng chặn Telegram? thử điền Proxy gửi tin)") from exc
    except requests.exceptions.ConnectionError as exc:
        raise TelegramError("Không kết nối được Telegram (mạng chặn Telegram? thử điền Proxy gửi tin)") from exc
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.status_code == 200 and data.get("ok"):
        return data.get("result")
    desc = str(data.get("description") or f"mã {resp.status_code}")
    low = desc.lower()
    if resp.status_code == 401 or "unauthorized" in low:
        raise TelegramError("Bot token sai (Telegram báo Unauthorized). Chép lại token từ @BotFather.")
    if resp.status_code == 404:
        raise TelegramError("Bot token sai (không tìm thấy bot). Chép lại token từ @BotFather.")
    if "chat not found" in low:
        raise TelegramError("Chat ID sai, hoặc bạn chưa nhắn cho bot lần nào (mở bot, bấm Start rồi thử lại).")
    if "blocked" in low:
        raise TelegramError("Bạn đã chặn bot. Mở bot trên Telegram, bỏ chặn rồi thử lại.")
    if "kicked" in low or "not a member" in low:
        raise TelegramError("Bot không còn trong nhóm. Thêm lại bot vào nhóm rồi thử lại.")
    raise TelegramError(f"Telegram báo lỗi: {desc}")


def bot_name(token: str, proxy: str = "", api_base: str | None = None) -> str:
    me = _call(token, "getMe", proxy=proxy, api_base=api_base) or {}
    return "@" + str(me.get("username") or me.get("first_name") or "bot")


def find_chats(token: str, proxy: str = "", api_base: str | None = None) -> list[tuple[str, str]]:
    """Các cuộc trò chuyện gần đây đã nhắn cho bot: [(chat_id, tên)], mới nhất trước."""
    updates = _call(token, "getUpdates", {"limit": 100, "timeout": 0}, proxy=proxy, api_base=api_base) or []
    out: dict[str, str] = {}
    for u in reversed(updates):
        for key in ("message", "edited_message", "channel_post", "my_chat_member", "chat_member"):
            chat = (u.get(key) or {}).get("chat")
            if not chat or "id" not in chat:
                continue
            cid = str(chat["id"])
            if cid in out:
                continue
            if chat.get("type") == "private":
                name = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x) or "Bạn"
                if chat.get("username"):
                    name += f" (@{chat['username']})"
                name = f"Tin nhắn riêng: {name}"
            else:
                name = f"Nhóm: {chat.get('title') or cid}"
            out[cid] = name
    return list(out.items())


def send(settings: TelegramSettings, text: str, api_base: str | None = None) -> None:
    """Gửi tin (HTML). Dài quá thì cắt bớt."""
    if not settings.chat_id.strip():
        raise TelegramError("Chưa nhập Chat ID")
    if len(text) > MAX_LEN:
        text = text[:MAX_LEN] + "\n…"
    _call(settings.token, "sendMessage", {"chat_id": settings.chat_id.strip(), "text": text, "parse_mode": "HTML",
                                          "disable_web_page_preview": True},
          proxy=settings.proxy, api_base=api_base)


# --------------------------------------------------------------------- mẫu tin nhắn
def esc(text) -> str:
    return html.escape(str(text or ""), quote=False)


def header() -> str:
    return f"🛒 <b>App Shoppe</b> · máy {esc(platform.node() or '?')}"


def _limit(lines: list[str]) -> list[str]:
    if len(lines) <= MAX_LINES:
        return lines
    return lines[:MAX_LINES] + [f"… và {len(lines) - MAX_LINES} dòng khác (xem trong app)"]


def test_message() -> str:
    return f"{header()}\n✅ Kết nối Telegram thành công. App sẽ báo tin vào đây."


def batch_message(counts: dict[str, int], problems: list[tuple[str, str, str, str]], total: int) -> str:
    """Đợt đăng xong. counts: trạng thái -> số lượt; problems: [(trạng thái, shop, sản phẩm, ghi chú)]."""
    icon = "✅" if not problems else "⚠️"
    lines = [header(), f"{icon} <b>Đợt đăng xong</b>: {total} lượt"]
    for status, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        lines.append(f"• {esc(status)}: {n}")
    if problems:
        lines.append("")
        lines.append("<b>Cần xem:</b>")
        lines += _limit([f"• {esc(shop)} · {esc(prod)}: {esc(st)}" + (f" - {esc(note)}" if note else "")
                         for st, shop, prod, note in problems])
    return "\n".join(lines)


def problem_message(items: list[tuple[str, str, str, str]]) -> str:
    """Lượt lỗi / cần bạn xử lý (gộp). items: [(trạng thái, shop, sản phẩm, ghi chú)]."""
    lines = [header(), f"⚠️ <b>{len(items)} lượt cần bạn xem</b>"]
    lines += _limit([f"• <b>{esc(st)}</b> · {esc(shop)} · {esc(prod)}" + (f"\n   {esc(note)}" if note else "")
                     for st, shop, prod, note in items])
    lines.append("Mở app → Theo dõi đăng để xử lý.")
    return "\n".join(lines)


def health_message(checked: int, bad: list[tuple[str, list[str]]], warn: list[tuple[str, list[str]]]) -> str:
    lines = [header(), f"🩺 <b>Kiểm tra sức khỏe {checked} shop</b>: {len(bad)} có vấn đề, {len(warn)} cần xem"]
    if bad:
        lines.append("")
        lines += _limit([f"🔴 <b>{esc(name)}</b>: {esc('; '.join(reasons))}" for name, reasons in bad])
    if warn:
        lines.append("")
        lines += _limit([f"🟡 {esc(name)}: {esc('; '.join(reasons))}" for name, reasons in warn])
    return "\n".join(lines)


def daily_message(day: str, per_shop: list[tuple[str, int, int]], scheduled: int, bad_shops: list[str]) -> str:
    """Tóm tắt ngày. per_shop: [(shop, số lượt lưu, số lượt lỗi)]."""
    saved = sum(s for _, s, _ in per_shop)
    errors = sum(e for _, _, e in per_shop)
    lines = [header(), f"📊 <b>Tóm tắt ngày {esc(day)}</b>: đã lưu {saved} sản phẩm, {errors} lượt lỗi"]
    active = [(n, s, e) for n, s, e in per_shop if s or e]
    if active:
        lines += _limit([f"• {esc(n)}: lưu {s}" + (f", lỗi {e}" if e else "") for n, s, e in
                         sorted(active, key=lambda x: (-x[1], x[0]))])
    if scheduled:
        lines.append(f"⏳ Còn {scheduled} lượt chờ đến giờ")
    if bad_shops:
        lines.append(f"🔴 Shop có vấn đề: {esc(', '.join(bad_shops))}")
    return "\n".join(lines)
