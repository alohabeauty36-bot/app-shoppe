"""Sức khỏe shop: đọc tình trạng shop trên Kênh Người Bán và đánh giá từng shop.

Đọc trên Shopee (khi bấm "Kiểm tra trên Shopee", trong trình duyệt của shop đó, tab riêng rồi đóng):
1. Trang "Sản phẩm của tôi": còn đăng nhập không (bị chuyển sang trang đăng nhập = đã văng), số sản phẩm
   theo từng thẻ: Đang hoạt động, Vi phạm, Đang được duyệt, Chưa được đăng (đọc chữ trên thẻ, vd "Vi phạm (3)").
2. Trang Sức khỏe tài khoản: Điểm Sao Quả Tạ (điểm phạt).

Không đọc được thì app lưu ảnh chụp + chữ trên trang trong data/diagnostics để chỉnh. Mọi nhãn, địa chỉ nằm
trong mục ``health`` của data/shopee_form.json.

Đánh giá (evaluate) gộp thêm dữ liệu app đã có: proxy, IP trùng, lượt đăng lỗi, lỗi đăng nhập khi đăng.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_HEALTH: dict = {
    "products_url": "https://banhang.shopee.vn/portal/product/list/all",
    # Nhãn thẻ trên trang Sản phẩm của tôi (so không dấu, không phân biệt hoa thường, khớp phần đầu)
    "tabs": {
        "live": ["Đang hoạt động", "Đang bán", "Live"],
        "violation": ["Vi phạm", "Violation"],
        "reviewing": ["Đang được duyệt", "Đang xét duyệt", "Chờ duyệt", "Reviewing"],
        "unpublished": ["Chưa được đăng", "Chưa đăng", "Đã ẩn", "Unpublished", "Delisted"],
    },
    "account_url": "https://banhang.shopee.vn/portal/accounthealth/home",
    "penalty_labels": ["Điểm Sao Quả Tạ", "Sao Quả Tạ", "Điểm phạt", "Penalty Points"],
    "ready_timeout_sec": 30,     # chờ các thẻ sản phẩm hiện ra
    "account_timeout_sec": 20,   # chờ điểm Sao Quả Tạ
    "violation_url": "https://banhang.shopee.vn/portal/product/list/violation",
}

TAB_LABELS = {"live": "Đang hoạt động", "violation": "Vi phạm", "reviewing": "Đang được duyệt",
              "unpublished": "Chưa được đăng"}

LEVEL_OK, LEVEL_WARN, LEVEL_BAD = "ok", "warn", "bad"
LEVEL_TEXT = {LEVEL_OK: "Tốt", LEVEL_WARN: "Cần xem", LEVEL_BAD: "Có vấn đề"}
STALE_DAYS = 3          # kết quả kiểm tra cũ hơn số ngày này thì nhắc kiểm tra lại
PENALTY_BAD = 3         # từ 3 điểm Sao Quả Tạ Shopee bắt đầu hạn chế shop


def health_config(cfg: dict | None) -> dict:
    spec = json.loads(json.dumps(DEFAULT_HEALTH))
    user = (cfg or {}).get("health") or {}
    for k, v in user.items():
        if k == "tabs" and isinstance(v, dict):
            spec["tabs"].update(v)
        else:
            spec[k] = v
    return spec


def fold(text: str) -> str:
    t = unicodedata.normalize("NFD", str(text or "")).replace("đ", "d").replace("Đ", "D")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t).strip().lower()


def parse_tab_counts(texts: list[str], tabs: dict[str, list[str]]) -> dict[str, int | None]:
    """Từ chữ trên các thẻ ("Vi phạm (3)", "Đang hoạt động 120") -> {"violation": 3, "live": 120}.

    Thấy nhãn thẻ mà không có số đi kèm thì ghi None (không rõ) - không đoán là 0.
    """
    out: dict[str, int | None] = {}
    for raw in texts:
        t = fold(raw)
        if not t or len(t) > 60:
            continue
        for key, labels in tabs.items():
            if out.get(key) is not None:
                continue
            for label in labels:
                lab = fold(label)
                if not t.startswith(lab):
                    continue
                rest = t[len(lab):].strip()
                m = re.fullmatch(r"[(\[]?\s*([\d.,]+)\s*[)\]]?", rest)
                if m:
                    out[key] = int(re.sub(r"[.,]", "", m.group(1)))
                elif rest == "":
                    out.setdefault(key, None)
                break
    return out


def parse_penalty(text: str, labels: list[str]) -> int | None:
    """Số ngay sau nhãn Điểm Sao Quả Tạ (trong khoảng 80 ký tự)."""
    t = fold(text)
    for label in labels:
        i = t.find(fold(label))
        if i < 0:
            continue
        m = re.search(r"(?<![\d.])(\d{1,3})(?![\d.,]\d)", t[i + len(fold(label)): i + len(fold(label)) + 80])
        if m:
            return int(m.group(1))
    return None


@dataclass
class HealthScan:
    logged_in: bool | None = None          # None = không xác định
    counts: dict = field(default_factory=dict)   # live / violation / reviewing / unpublished
    penalty: int | None = None
    detail: str = ""
    screenshot: str = ""
    debug_file: str = ""
    at: str = ""


TEXTS_JS = r"""
() => {
  const visible = el => { const st = getComputedStyle(el); const r = el.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const out = [];
  for (const el of document.querySelectorAll('[role=tab], [class*=tab], li, a, span, div, p, button')) {
    if (el.childElementCount > 4) continue;
    const t = (el.innerText || '').replace(/\s+/g, ' ').trim();
    if (!t || t.length > 60 || !visible(el)) continue;
    out.push(t);
    if (out.length > 3000) break;
  }
  return out;
}
"""


async def _goto(page, url: str, timeout_ms: int) -> str:
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        return ""
    except Exception as exc:  # noqa: BLE001
        return str(exc).splitlines()[0][:160] if str(exc) else repr(exc)


async def scan_shop(context, cfg: dict, debug_dir: Path | None = None, tag: str = "") -> HealthScan:
    """Mở tab mới trong trình duyệt của shop, đọc tình trạng, đóng tab."""
    spec = health_config(cfg)
    login_markers = [m.lower() for m in (cfg or {}).get("login_url_markers",
                                                        ["/account/signin", "/login", "signin"])]
    timeout_ms = int((cfg or {}).get("page_timeout_ms", 60000))
    loop = asyncio.get_running_loop()
    res = HealthScan(at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    notes: list[str] = []
    page = await context.new_page()

    def on_login() -> bool:
        return any(m in page.url.lower() for m in login_markers)

    try:
        err = await _goto(page, spec["products_url"], timeout_ms)
        if err and not on_login():
            res.detail = f"Không mở được trang Sản phẩm của tôi: {err}"
            await _debug(page, res, [], debug_dir, tag)
            return res
        texts: list[str] = []
        deadline = loop.time() + float(spec["ready_timeout_sec"])
        while True:
            if on_login():
                res.logged_in = False
                res.detail = "Shopee chuyển sang trang đăng nhập: shop đã bị đăng xuất"
                return res
            try:
                texts = await page.evaluate(TEXTS_JS)
            except Exception:  # noqa: BLE001 - trang đang chuyển
                texts = []
            res.counts = parse_tab_counts(texts, spec["tabs"])
            if res.counts.get("live") is not None or res.counts.get("violation") is not None:
                break
            if loop.time() > deadline:
                break
            await asyncio.sleep(1.0)
        if res.counts:
            res.logged_in = True
            await asyncio.sleep(1.5)      # số trên thẻ đôi khi cập nhật sau
            try:
                again = parse_tab_counts(await page.evaluate(TEXTS_JS), spec["tabs"])
                res.counts.update({k: v for k, v in again.items() if v is not None})
            except Exception:  # noqa: BLE001
                pass
            if any(v is None for v in res.counts.values()):
                notes.append("có thẻ không đọc được số: " + ", ".join(
                    TAB_LABELS[k] for k, v in res.counts.items() if v is None and k in TAB_LABELS))
                await _debug(page, res, texts, debug_dir, tag + "_sanpham")
        else:
            notes.append(f"không đọc được số sản phẩm trên các thẻ sau {spec['ready_timeout_sec']} giây")
            await _debug(page, res, texts, debug_dir, tag + "_sanpham")

        # Điểm Sao Quả Tạ
        if spec.get("account_url"):
            err = await _goto(page, spec["account_url"], timeout_ms)
            body = ""
            deadline = loop.time() + float(spec["account_timeout_sec"])
            while not err:
                if on_login():
                    res.logged_in = False
                    res.detail = "Shopee chuyển sang trang đăng nhập: shop đã bị đăng xuất"
                    return res
                try:
                    body = await page.evaluate("() => document.body ? document.body.innerText : ''")
                except Exception:  # noqa: BLE001
                    body = ""
                res.penalty = parse_penalty(body, spec["penalty_labels"])
                if res.penalty is not None or loop.time() > deadline:
                    break
                await asyncio.sleep(1.0)
            if res.penalty is None:
                notes.append("không đọc được Điểm Sao Quả Tạ")
                if not res.debug_file:
                    await _debug(page, res, [body[:20000]] if body else [], debug_dir, tag + "_saoquata")
            elif res.logged_in is None:
                res.logged_in = True
        parts = []
        if res.counts:
            parts.append(", ".join(f"{TAB_LABELS[k]} {'?' if v is None else v}" for k, v in res.counts.items()
                                   if k in TAB_LABELS))
        if res.penalty is not None:
            parts.append(f"Sao Quả Tạ {res.penalty}")
        res.detail = "; ".join(parts + (["Lưu ý: " + ", ".join(notes)] if notes else []))
        return res
    finally:
        try:
            await page.close()
        except Exception:  # noqa: BLE001
            pass


async def _debug(page, res: HealthScan, texts: list[str], debug_dir: Path | None, tag: str) -> None:
    if debug_dir is None:
        return
    try:
        debug_dir.mkdir(parents=True, exist_ok=True)
        base = debug_dir / f"suc_khoe_{tag or 'x'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        try:
            await page.screenshot(path=str(base.with_suffix(".png")), timeout=10000)
            res.screenshot = str(base.with_suffix(".png"))
        except Exception:  # noqa: BLE001
            pass
        info = {"url": page.url if not page.is_closed() else "", "texts": texts[:1500]}
        base.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        res.debug_file = str(base.with_suffix(".json"))
    except Exception:  # noqa: BLE001
        log.warning("Không ghi được file kiểm tra sức khỏe shop", exc_info=True)


# --------------------------------------------------------------------- đánh giá
@dataclass
class Activity:
    """Hoạt động đăng sản phẩm của shop (từ lịch sử lượt đăng)."""
    saved_24h: int = 0
    errors_24h: int = 0
    last_saved: str = ""
    last_login_error: str = ""
    scheduled: int = 0


@dataclass
class Verdict:
    level: str
    reasons: list[str]
    notes: list[str]
    logged_in: bool | None = None     # theo dấu hiệu mới nhất (kiểm tra Shopee / lượt đăng)

    @property
    def text(self) -> str:
        return LEVEL_TEXT[self.level]


def _parse(t: str) -> datetime | None:
    try:
        return datetime.strptime(str(t)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def evaluate(profile, scan: dict | None, act: Activity, dup_ip: bool = False, dup_proxy: bool = False,
             now: datetime | None = None) -> Verdict:
    """Gộp mọi dấu hiệu thành: Tốt / Cần xem / Có vấn đề, kèm lý do."""
    now = now or datetime.now()
    bad: list[str] = []
    warn: list[str] = []
    notes: list[str] = []
    stale = timedelta(days=STALE_DAYS)

    # Proxy
    if getattr(profile, "proxy_error", ""):
        bad.append("Lỗi mật khẩu proxy")
    elif profile.proxy is None:
        warn.append("Chưa có proxy (dùng IP thật của máy)")
    elif profile.check_ok is False:
        bad.append("Proxy lỗi" + (f": {profile.check_error}" if profile.check_error else ""))
    elif profile.check_ok is None:
        warn.append("Chưa kiểm tra proxy")
    else:
        at = _parse(profile.check_at)
        if at is None or now - at > stale:
            notes.append(f"Proxy kiểm tra lần cuối hơn {STALE_DAYS} ngày trước")
    if dup_proxy:
        warn.append("Proxy dùng chung với shop khác")
    if dup_ip:
        warn.append("IP trùng với shop khác")

    # Đăng nhập: lấy dấu hiệu mới nhất giữa lần kiểm tra Shopee, lỗi đăng nhập khi đăng, lần lưu thành công
    scan_at = _parse(scan["at"]) if scan else None
    login_err_at = _parse(act.last_login_error)
    saved_at = _parse(act.last_saved)
    events = []
    if scan and scan.get("logged_in") is not None and scan_at:
        events.append((scan_at, bool(scan["logged_in"]), "lần kiểm tra trên Shopee"))
    if login_err_at:
        events.append((login_err_at, False, "lượt đăng gần đây"))
    if saved_at:
        events.append((saved_at, True, "lượt đăng"))
    logged_in = None
    if events:
        at, ok, src = max(events, key=lambda e: e[0])
        logged_in = ok
        if not ok:
            bad.append(f"Shop đã bị đăng xuất Shopee (theo {src} lúc {at.strftime('%H:%M %d/%m')})")

    # Kết quả đọc trên Shopee
    if not scan:
        notes.append("Chưa kiểm tra trên Shopee")
    else:
        if scan_at and now - scan_at > stale:
            notes.append(f"Kiểm tra trên Shopee lần cuối hơn {STALE_DAYS} ngày trước")
        if scan.get("violation"):
            bad.append(f"{scan['violation']} sản phẩm vi phạm")
        pen = scan.get("penalty")
        if pen is not None and pen >= PENALTY_BAD:
            bad.append(f"{pen} điểm Sao Quả Tạ (từ {PENALTY_BAD} điểm Shopee hạn chế shop)")
        elif pen:
            warn.append(f"{pen} điểm Sao Quả Tạ")
        if scan.get("reviewing"):
            notes.append(f"{scan['reviewing']} sản phẩm đang được duyệt")
        if scan.get("logged_in") and scan.get("violation") is None:
            warn.append("Không đọc được số sản phẩm vi phạm trên Shopee")

    # Lượt đăng
    if act.errors_24h >= 3 and act.errors_24h > act.saved_24h:
        warn.append(f"{act.errors_24h} lượt đăng lỗi trong 24 giờ qua")
    elif act.errors_24h:
        notes.append(f"{act.errors_24h} lượt đăng lỗi trong 24 giờ qua")

    level = LEVEL_BAD if bad else (LEVEL_WARN if warn else LEVEL_OK)
    return Verdict(level, bad + warn, notes, logged_in)
