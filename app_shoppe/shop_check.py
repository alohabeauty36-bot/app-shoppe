"""Kiểm tra shop đã có sản phẩm cùng tên chưa, trước khi đăng.

Cách làm: mở trang "Sản phẩm của tôi" trên Kênh Người Bán (trong trình duyệt của shop đó),
gõ tên sản phẩm vào ô tìm kiếm rồi đọc kết quả theo 2 đường:

1. Dữ liệu Shopee trả về cho trang (các phản hồi JSON của API danh sách sản phẩm): lấy mọi
   tên sản phẩm trong đó.
2. Chữ hiện trên trang: dòng sản phẩm có tên trùng khớp, hoặc thông báo "Không tìm thấy".

Kết quả:
* ``found``   - shop đã có sản phẩm trùng tên -> không đăng.
* ``absent``  - Shopee đã trả kết quả tìm kiếm và không có tên trùng -> đăng.
* ``unknown`` - không chắc (không thấy ô tìm kiếm, trang không trả kết quả...) -> không đăng,
  app lưu file ghi lại (ảnh chụp + các địa chỉ API thấy được) trong data/diagnostics để chỉnh lại.
* ``login``   - profile chưa đăng nhập Shopee.

So tên: không phân biệt hoa/thường, khoảng trắng thừa, kiểu gõ dấu (dựng sẵn/tổ hợp).
Mọi nhãn, địa chỉ, chữ nhận biết nằm trong mục ``product_list`` của data/shopee_form.json.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PRODUCT_LIST: dict = {
    "url": "https://banhang.shopee.vn/portal/product/list/all",
    # CSS của ô tìm kiếm; trống = tìm theo chữ gợi ý trong ô (placeholder) bên dưới
    "search_selector": "",
    "search_placeholders": ["Tìm", "Tên sản phẩm", "Search", "Mã sản phẩm", "SKU"],
    "search_buttons": ["Tìm", "Tìm kiếm", "Áp dụng"],
    # Phản hồi JSON được đọc: địa chỉ chứa 1 trong api_markers và 1 trong api_words;
    # là "kết quả danh sách" nếu địa chỉ chứa 1 trong list_words.
    "api_markers": ["/api/"],
    "api_words": ["product", "item", "mpsku", "listing"],
    "list_words": ["search", "list"],
    "name_keys": ["name", "product_name", "item_name", "title"],
    "empty_texts": ["Không tìm thấy sản phẩm", "Không tìm thấy kết quả", "Không có sản phẩm", "Chưa có sản phẩm",
                    "No products found", "No result"],
    # Bỏ qua chữ trong các khối gợi ý / lịch sử tìm kiếm (có thể chứa đúng tên vừa gõ)
    "ignore_selector": "input, textarea, [class*=popover], [class*=popper], [class*=dropdown], "
                       "[class*=suggest], [class*=history], [class*=autocomplete]",
    "ready_timeout_sec": 30,   # chờ trang danh sách hiện ô tìm kiếm
    "result_wait_sec": 20,     # chờ kết quả tìm kiếm
    "settle_sec": 2.5,         # sau khi có kết quả, chờ thêm cho chắc trước khi kết luận "chưa có"
}

STATUS_FOUND = "found"
STATUS_ABSENT = "absent"
STATUS_UNKNOWN = "unknown"
STATUS_LOGIN = "login"


@dataclass
class ShopCheck:
    status: str
    detail: str
    matches: list[str] = field(default_factory=list)
    seen: int = 0                 # số tên sản phẩm đọc được trong kết quả
    debug_file: str = ""          # file ghi lại khi không chắc
    screenshot: str = ""


def norm_name(text: str) -> str:
    """Chuẩn hóa tên để so: NFC, chữ thường, gộp khoảng trắng."""
    t = unicodedata.normalize("NFC", str(text or ""))
    return re.sub(r"\s+", " ", t).strip().casefold()


def same_name(a: str, b: str) -> bool:
    return bool(norm_name(a)) and norm_name(a) == norm_name(b)


def collect_names(data, keys=("name", "product_name", "item_name", "title"), limit: int = 2000) -> list[str]:
    """Mọi chuỗi nằm ở khóa tên (name, product_name...) trong dữ liệu JSON."""
    out: list[str] = []
    keys = {k.lower() for k in keys}
    stack = [data]
    while stack and len(out) < limit:
        cur = stack.pop()
        if isinstance(cur, dict):
            for k, v in cur.items():
                if isinstance(v, str):
                    if str(k).lower() in keys and v.strip():
                        out.append(v)
                elif isinstance(v, (dict, list)):
                    stack.append(v)
        elif isinstance(cur, list):
            stack.extend(x for x in cur if isinstance(x, (dict, list)))
    return out


FIND_SEARCH_JS = r"""
({words, sel}) => {
  const visible = el => { const st = getComputedStyle(el); const r = el.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  document.querySelectorAll('[data-appshoppe-search]').forEach(e => e.removeAttribute('data-appshoppe-search'));
  let found = null;
  if (sel) found = [...document.querySelectorAll(sel)].find(visible) || null;
  if (!found) {
    const low = s => (s || '').toLowerCase();
    const inputs = [...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio])'
                                                   + ':not([type=file]):not([type=number])')].filter(visible);
    for (const w of words.map(low)) {
      found = inputs.find(i => low(i.getAttribute('placeholder')).includes(w) || low(i.getAttribute('aria-label')).includes(w));
      if (found) break;
    }
  }
  if (!found) return null;
  found.setAttribute('data-appshoppe-search', '1');
  return {placeholder: found.getAttribute('placeholder') || ''};
}
"""

READ_RESULTS_JS = r"""
({name, emptyTexts, ignore}) => {
  const norm = s => (s || '').normalize('NFC').replace(/\s+/g, ' ').trim().toLowerCase();
  const want = norm(name);
  const visible = el => { const st = getComputedStyle(el); const r = el.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  let exact = false;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  let el;
  while ((el = walker.nextNode())) {
    if (el.childElementCount > 3) continue;
    if (el.matches('script,style,noscript,option')) continue;
    if (ignore && el.closest(ignore)) continue;
    const t = norm(el.textContent);
    if (t === want && visible(el)) { exact = true; break; }
  }
  const body = norm(document.body ? document.body.innerText : '');
  const empty = emptyTexts.some(e => body.includes(norm(e)));
  return {exact, empty};
}
"""


async def _find_search_box(page, spec: dict):
    info = await page.evaluate(FIND_SEARCH_JS, {"words": spec["search_placeholders"], "sel": spec["search_selector"]})
    if not info:
        return None
    return page.locator("[data-appshoppe-search]").first


async def check_product_on_shop(context, name: str, cfg: dict, debug_dir: Path | None = None,
                                tag: str = "") -> ShopCheck:
    """Mở trang danh sách sản phẩm của shop trong ``context`` và tìm ``name``."""
    spec = dict(DEFAULT_PRODUCT_LIST)
    spec.update(cfg.get("product_list") or {})
    login_markers = [m.lower() for m in cfg.get("login_url_markers", [])]
    loop = asyncio.get_running_loop()
    state = {"searched_at": None}
    responses: list[dict] = []
    tasks: set = set()
    want = norm_name(name)

    def is_wanted_url(url: str) -> bool:
        low = url.lower()
        return any(m in low for m in spec["api_markers"]) and any(w in low for w in spec["api_words"])

    async def grab(resp) -> None:
        try:
            url = resp.url
            if not is_wanted_url(url):
                return
            if "json" not in (resp.headers.get("content-type") or ""):
                return
            data = await resp.json()
        except Exception:  # noqa: BLE001 - trang đóng, phản hồi không phải JSON...
            return
        names = collect_names(data, spec["name_keys"])
        responses.append({
            "url": url[:300], "after_search": state["searched_at"] is not None,
            "is_list": any(w in url.lower() for w in spec["list_words"]),
            "names": names, "at": loop.time(),
        })

    def on_response(resp) -> None:
        t = asyncio.ensure_future(grab(resp))
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    page = await context.new_page()
    page.on("response", on_response)
    result: ShopCheck | None = None
    try:
        try:
            await page.goto(spec["url"], wait_until="domcontentloaded", timeout=cfg.get("page_timeout_ms", 60000))
        except Exception as exc:  # noqa: BLE001
            result = ShopCheck(STATUS_UNKNOWN, f"Không mở được trang danh sách sản phẩm: {str(exc)[:160]}")
            return result

        # 1) Chờ ô tìm kiếm
        box = None
        deadline = loop.time() + float(spec["ready_timeout_sec"])
        while box is None:
            if any(m in page.url.lower() for m in login_markers):
                result = ShopCheck(STATUS_LOGIN, "Shopee chuyển sang trang đăng nhập: " + page.url[:100])
                return result
            box = await _find_search_box(page, spec)
            if box is not None:
                break
            if loop.time() > deadline:
                result = ShopCheck(STATUS_UNKNOWN, f"Sau {spec['ready_timeout_sec']} giây không thấy ô tìm kiếm "
                                                   f"trên trang danh sách sản phẩm ({page.url[:80]})")
                return result
            await asyncio.sleep(1.0)

        # 2) Gõ tên, bấm Enter (và nút Tìm nếu có)
        await box.click()
        await box.fill("")
        await box.fill(name)
        state["searched_at"] = loop.time()
        await box.press("Enter")
        for label in spec["search_buttons"]:
            btn = page.get_by_role("button", name=label, exact=True)
            try:
                if await btn.count() and await btn.first.is_visible():
                    await btn.first.click(timeout=2000)
                    break
            except Exception:  # noqa: BLE001
                pass

        # 3) Đọc kết quả
        deadline = loop.time() + float(spec["result_wait_sec"])
        empty_since = None
        while True:
            after = [r for r in responses if r["after_search"]]
            matches = sorted({n for r in after for n in r["names"] if norm_name(n) == want})
            # Tên trong phản hồi đọc trước khi gõ tìm cũng tính (trang đầu có sẵn sản phẩm đó)
            matches += sorted({n for r in responses if not r["after_search"] for n in r["names"]
                               if norm_name(n) == want} - set(matches))
            dom = await page.evaluate(READ_RESULTS_JS, {"name": name, "emptyTexts": spec["empty_texts"],
                                                        "ignore": spec["ignore_selector"]})
            seen = sum(len(r["names"]) for r in after)
            if matches or dom.get("exact"):
                where = "dữ liệu Shopee trả về" if matches else "danh sách trên trang"
                result = ShopCheck(STATUS_FOUND, f"Shop đã có sản phẩm trùng tên (thấy trong {where})",
                                   matches or [name], seen)
                return result
            now = loop.time()
            lists = [r for r in after if r["is_list"]]
            if lists and now - lists[0]["at"] >= float(spec["settle_sec"]):
                result = ShopCheck(STATUS_ABSENT, f"Shopee trả {seen} tên sản phẩm cho từ khóa, không có tên trùng",
                                   [], seen)
                return result
            if dom.get("empty"):
                empty_since = empty_since or now
                if now - empty_since >= float(spec["settle_sec"]) and now - state["searched_at"] >= 3:
                    result = ShopCheck(STATUS_ABSENT, "Shopee báo không tìm thấy sản phẩm nào với tên này", [], seen)
                    return result
            else:
                empty_since = None
            if now > deadline:
                result = ShopCheck(STATUS_UNKNOWN,
                                   f"Sau {spec['result_wait_sec']} giây chưa đọc được kết quả tìm kiếm "
                                   f"({len(after)} phản hồi dữ liệu, không có kết quả danh sách)", [], seen)
                return result
            await asyncio.sleep(0.5)
    finally:
        if result is not None and result.status == STATUS_UNKNOWN and debug_dir is not None:
            await _save_debug(page, result, responses, name, debug_dir, tag)
        for t in list(tasks):
            t.cancel()
        try:
            await page.close()
        except Exception:  # noqa: BLE001
            pass


async def _save_debug(page, result: ShopCheck, responses: list[dict], name: str, debug_dir: Path, tag: str) -> None:
    """Ghi lại trang và các phản hồi thấy được để chỉnh cấu hình khi không kiểm tra được."""
    try:
        debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        base = debug_dir / f"kiem_tra_shop_{tag or 'x'}_{stamp}"
        try:
            await page.screenshot(path=str(base.with_suffix(".png")), timeout=10000)
            result.screenshot = str(base.with_suffix(".png"))
        except Exception:  # noqa: BLE001
            pass
        info = {
            "name": name, "page_url": page.url if not page.is_closed() else "", "status": result.status,
            "detail": result.detail,
            "responses": [{"url": r["url"], "after_search": r["after_search"], "is_list": r["is_list"],
                           "names": r["names"][:20], "count": len(r["names"])} for r in responses[-60:]],
        }
        base.with_suffix(".json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        result.debug_file = str(base.with_suffix(".json"))
    except Exception:  # noqa: BLE001
        log.warning("Không ghi được file kiểm tra shop", exc_info=True)
