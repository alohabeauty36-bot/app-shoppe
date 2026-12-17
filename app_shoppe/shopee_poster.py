"""Điền form "Thêm sản phẩm" trên Kênh Người Bán Shopee bằng Playwright.

Cách tìm ô nhập: tìm chữ nhãn (vd "Tên sản phẩm") trên trang rồi lấy ô nhập
gần nhất trong cùng khối. Cách này không phụ thuộc tên class của Shopee nên ít
hỏng khi Shopee đổi giao diện. Nhãn và các tùy chỉnh nằm trong file
``data/shopee_form.json`` - sửa file đó là đổi được mà không cần build lại app.

Quy trình mỗi lượt đăng (một tab):
  1. Mở trang thêm sản phẩm, kiểm tra đã đăng nhập.
  2. Tải ảnh, điền tên và mô tả.
  3. Các ô giá, kho, cân nặng, kích thước, SKU: Shopee thường chỉ hiện sau khi
     chọn Ngành hàng -> app chờ, ô nào hiện ra thì điền ngay.
  4. Báo "Đã điền - chờ bấm Lưu" (hoặc tự bấm Lưu nếu bật).
  5. Theo dõi tab: trang chuyển khỏi form = đã lưu; tab bị đóng = chưa lưu.

Tất cả hàm async ở đây chạy trong event loop của BrowserManager.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import paths
from .db import (
    JOB_CANCELLED,
    JOB_CLOSED,
    JOB_ERROR,
    JOB_FILLED,
    JOB_FILLING,
    JOB_NEED_CATEGORY,
    JOB_SAVED,
)

log = logging.getLogger(__name__)

TEXT_FIELD_SELECTOR = (
    "input:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio])"
    ":not([type=button]):not([type=submit]), textarea, [contenteditable=true], [contenteditable='']"
)

DEFAULT_CONFIG: dict = {
    "add_product_url": "https://banhang.shopee.vn/portal/product/new",
    "new_product_url_marker": "/product/new",
    "login_url_markers": ["/account/signin", "/login", "signin", "accounts.shopee"],
    "page_timeout_ms": 60000,
    "form_ready_timeout_sec": 40,
    "fields": {
        "name": {"labels": ["Tên sản phẩm"], "selector": ""},
        "description": {"labels": ["Mô tả sản phẩm"], "selector": ""},
        "price": {"labels": ["Giá"], "selector": ""},
        "stock": {"labels": ["Kho hàng"], "selector": ""},
        "weight": {"labels": ["Cân nặng (Sau khi đóng gói)", "Cân nặng"], "selector": ""},
        "dimensions": {
            "labels": ["Kích thước đóng gói (Phí vận chuyển thực tế sẽ thay đổi nếu bạn nhập sai kích thước)",
                       "Kích thước đóng gói", "Kích thước"],
            "selector": "",
            "order": ["rong", "dai", "cao"],
            "selectors": {},
        },
        "sku": {"labels": ["SKU sản phẩm", "SKU"], "selector": ""},
    },
    "images": {
        "labels": ["Hình ảnh sản phẩm", "Ảnh sản phẩm"],
        "selector": "",
        "fallback_selector": "input[type=file][accept*='image']",
        "wait_per_image_sec": 1.5,
    },
    "save_buttons": {
        "show": ["Lưu & Hiển thị", "Lưu và Hiển thị", "Lưu và hiển thị"],
        "hide": ["Lưu & Ẩn", "Lưu và Ẩn", "Lưu và ẩn"],
    },
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def config_path() -> Path:
    return paths.data_dir() / "shopee_form.json"


def load_config() -> dict:
    """Đọc file cấu hình form; chưa có thì tạo file mặc định để người dùng sửa."""
    path = config_path()
    if not path.exists():
        path.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=2), encoding="utf-8")
        return copy.deepcopy(DEFAULT_CONFIG)
    try:
        user = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.error("File cấu hình form lỗi, dùng mặc định: %s", exc)
        return copy.deepcopy(DEFAULT_CONFIG)
    return _merge(DEFAULT_CONFIG, user)


@dataclass
class PostPayload:
    job_id: int
    name: str
    description: str
    images: list[str]
    price: int | None = None
    stock: int | None = None
    weight_g: int | None = None
    dims: tuple[int, int, int] | None = None  # rộng, dài, cao (cm)
    sku: str = ""


@dataclass
class PostOptions:
    auto_save: bool = False
    save_mode: str = "show"            # show | hide
    tabs_per_profile: int = 3
    wait_fields_minutes: float = 20    # chờ người dùng chọn ngành hàng
    watch_minutes: float = 120         # theo dõi tab chờ bấm Lưu
    poll_sec: float = 2.0


Reporter = Callable[[int, str, str], None]  # job_id, trạng thái, ghi chú


# --------------------------------------------------------------------- JS
FIND_FIELDS_JS = r"""
({key, labels, sel, allowHidden}) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const clean = s => norm(s).replace(/^[*\s]+/, '').replace(/[\s*:]+$/, '').replace(/\s*\d+\s*\/\s*\d+$/, '');
  const wanted = labels.map(clean).filter(Boolean);
  const visible = el => {
    if (!el.isConnected) return false;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  // Không lấy ô đã thuộc về trường khác (tránh ghi đè ô Tên khi tìm ô Mô tả...).
  const ok = el => {
    if (!(allowHidden || visible(el))) return false;
    const owner = el.getAttribute('data-appshoppe');
    return !owner || owner.startsWith(key + '-');
  };
  document.querySelectorAll('[data-appshoppe^="' + key + '-"]').forEach(e => e.removeAttribute('data-appshoppe'));
  const mark = fields => { fields.forEach((f, i) => f.setAttribute('data-appshoppe', key + '-' + i)); return fields.length; };

  // 1) Tìm phần tử nhãn: chữ trùng khớp (ưu tiên khớp chính xác, rồi khớp phần đầu).
  const exact = [], prefix = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
  let el;
  while ((el = walker.nextNode())) {
    if (el.matches('script,style,noscript,option,select,textarea,input,button')) continue;
    if (el.childElementCount > 4) continue;
    const t = clean(el.textContent);
    if (!t || t.length > 120) continue;
    for (let i = 0; i < wanted.length; i++) {
      const w = wanted[i];
      if (t === w) { exact.push([i, el]); break; }
      if (t.startsWith(w) && t.length <= w.length + 15 && !/[0-9a-zà-ỹđ]/i.test(t.charAt(w.length))) { prefix.push([i, el]); break; }
    }
  }
  const byRank = (a, b) => a[0] - b[0];
  const candidates = exact.sort(byRank).concat(prefix.sort(byRank));
  for (const [, lab] of candidates) {
    if (!visible(lab)) continue;
    if (lab.tagName === 'LABEL' && lab.htmlFor) {
      const target = document.getElementById(lab.htmlFor);
      if (target && target.matches(sel) && ok(target)) return mark([target]);
    }
    // Bắt đầu từ chính phần tử nhãn (có thể là cả dòng chứa ô nhập), rồi đi dần ra ngoài.
    let node = lab;
    for (let depth = 0; depth < 7 && node && node !== document.body; depth++, node = node.parentElement) {
      const fields = [...node.querySelectorAll(sel)].filter(ok);
      if (fields.length) return mark(fields);
    }
  }
  // 2) Không có nhãn: thử placeholder / aria-label.
  const byAttr = [...document.querySelectorAll(sel)].filter(f => {
    if (!ok(f)) return false;
    const p = clean(f.getAttribute('placeholder')) || clean(f.getAttribute('aria-label'));
    return p && wanted.some(w => p === w || p.startsWith(w));
  });
  return mark(byAttr);
}
"""

DUMP_CONTROLS_JS = r"""
() => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const visible = el => { const st = getComputedStyle(el); const r = el.getBoundingClientRect();
    return st.display !== 'none' && st.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const out = [];
  const els = document.querySelectorAll('input, textarea, select, button, [contenteditable=true], [contenteditable=""], [role=button]');
  els.forEach((el, idx) => {
    let ctx = '', node = el;
    for (let d = 0; d < 5 && node && !ctx; d++) {
      node = node.parentElement;
      if (!node) break;
      const t = norm(node.innerText);
      if (t) ctx = t.slice(0, 160);
    }
    out.push({
      idx, tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || '',
      name: el.getAttribute('name') || '', id: el.id || '',
      placeholder: el.getAttribute('placeholder') || '', aria: el.getAttribute('aria-label') || '',
      accept: el.getAttribute('accept') || '', multiple: el.hasAttribute('multiple'),
      cls: (el.getAttribute('class') || '').slice(0, 160),
      text: el.matches('button,[role=button]') ? norm(el.innerText).slice(0, 80) : '',
      visible: visible(el), disabled: !!el.disabled, context: ctx,
    });
  });
  return {url: location.href, title: document.title, controls: out};
}
"""


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


class FieldFiller:
    """Tìm và điền ô trên một trang."""

    def __init__(self, page, cfg: dict):
        self.page = page
        self.cfg = cfg

    async def find(self, key: str, spec: dict, sel: str = TEXT_FIELD_SELECTOR, allow_hidden: bool = False):
        if spec.get("selector"):
            loc = self.page.locator(spec["selector"])
            try:
                n = await loc.count()
            except Exception:  # selector viết sai
                n = 0
            if n:
                return [loc.nth(i) for i in range(n)]
        count = await self.page.evaluate(
            FIND_FIELDS_JS, {"key": key, "labels": spec.get("labels", []), "sel": sel, "allowHidden": allow_hidden}
        )
        return [self.page.locator(f'[data-appshoppe="{key}-{i}"]') for i in range(count)]

    async def set_value(self, loc, value: str, numeric: bool = False) -> tuple[bool, str]:
        """Điền và đọc lại để chắc chắn. Trả về (thành công, giá trị thực tế)."""
        if not await loc.is_visible() or not await loc.is_editable():
            return False, ""
        is_ce = await loc.evaluate("e => e.isContentEditable")
        await loc.scroll_into_view_if_needed()
        await loc.click()
        await loc.fill(value)
        await loc.evaluate(
            "e => { e.dispatchEvent(new Event('change', {bubbles: true})); e.blur && e.blur(); }"
        )
        await asyncio.sleep(0.2)
        actual = await (loc.inner_text() if is_ce else loc.input_value())
        if numeric:
            return _digits(actual) == _digits(value), actual
        return _norm_text(actual) == _norm_text(value), actual

    async def fill_field(self, key: str, value) -> tuple[str, str]:
        """Điền một ô. Trả về (kết quả, ghi chú): ok | missing | mismatch."""
        spec = self.cfg["fields"][key]
        fields = await self.find(key, spec)
        if not fields:
            return "missing", ""
        numeric = key in ("price", "stock", "weight")
        for loc in fields:
            ok, actual = await self.set_value(loc, str(value), numeric=numeric)
            if ok:
                return "ok", ""
            if actual:
                return "mismatch", f"Shopee nhận '{actual[:40]}' thay vì '{str(value)[:40]}'"
        return "missing", ""

    async def fill_dimensions(self, dims: tuple[int, int, int]) -> tuple[str, str]:
        spec = self.cfg["fields"]["dimensions"]
        values = dict(zip(("rong", "dai", "cao"), dims))
        learned = spec.get("selectors") or {}
        if all(learned.get(k) for k in values):
            # Đã học selector cho từng ô từ extension.
            locs = {k: self.page.locator(learned[k]).first for k in values}
            try:
                found = all([await loc.count() for loc in locs.values()])
            except Exception:
                found = False
            if found:
                bad = []
                for k, loc in locs.items():
                    ok, _ = await self.set_value(loc, str(values[k]), numeric=True)
                    if not ok:
                        bad.append(k)
                if not bad:
                    return "ok", ""
                if len(bad) < 3:
                    return "mismatch", "Chưa điền được kích thước: " + ", ".join(bad)
        fields = await self.find("dimensions", spec)
        fields = [f for f in fields if await f.is_visible()]
        if len(fields) < 3:
            return "missing", ""
        # Ưu tiên khớp theo placeholder R/D/C (Rộng/Dài/Cao), không được thì theo thứ tự cấu hình.
        mapping: dict[str, object] = {}
        for f in fields:
            ph = ((await f.get_attribute("placeholder")) or "").strip().lower()
            for k, prefixes in (("rong", ("r", "rộng", "rong", "w")), ("dai", ("d", "dài", "dai", "l")),
                                ("cao", ("c", "cao", "h"))):
                if ph and any(ph == p or ph.startswith(p + " ") or ph == p + " (cm)" for p in prefixes):
                    mapping.setdefault(k, f)
        if len(mapping) != 3:
            order = spec.get("order") or ["rong", "dai", "cao"]
            mapping = dict(zip(order, fields[:3]))
        bad = []
        for k, loc in mapping.items():
            ok, actual = await self.set_value(loc, str(values[k]), numeric=True)
            if not ok:
                bad.append(k)
        if bad:
            return "mismatch", "Chưa điền được kích thước: " + ", ".join(bad)
        return "ok", ""

    async def upload_images(self, images: list[str]) -> tuple[bool, str]:
        spec = self.cfg["images"]
        sel = "input[type=file]"
        inputs = await self.find("images", spec, sel=sel, allow_hidden=True)
        image_inputs = []
        for loc in inputs:
            accept = (await loc.get_attribute("accept")) or ""
            if not accept or "image" in accept or ".jpg" in accept or ".png" in accept:
                image_inputs.append(loc)
        if not image_inputs:
            fallback = self.page.locator(spec.get("fallback_selector") or "input[type=file]")
            if await fallback.count() == 0:
                return False, "Không thấy ô tải ảnh trên trang"
            image_inputs = [fallback.first]
        target = image_inputs[0]
        multiple = await target.get_attribute("multiple") is not None
        if multiple:
            await target.set_input_files(images)
        else:
            for img in images:
                await target.set_input_files(img)
                await asyncio.sleep(1.0)
        wait = min(25.0, 2.0 + float(spec.get("wait_per_image_sec", 1.5)) * len(images))
        await asyncio.sleep(wait)
        return True, ""

    async def click_save(self, mode: str) -> bool:
        names = self.cfg["save_buttons"].get(mode) or []
        for name in names:
            btn = self.page.get_by_role("button", name=name, exact=True)
            if await btn.count() == 0:
                btn = self.page.get_by_text(name, exact=True)
            if await btn.count() > 0 and await btn.first.is_visible():
                await btn.first.click()
                return True
        return False


class ShopeePoster:
    """Quản lý các lượt đăng đang chạy (dùng trong luồng Playwright)."""

    def __init__(self, report: Reporter):
        self.report = report
        self._sems: dict[int, asyncio.Semaphore] = {}
        self._pages: dict[int, object] = {}
        self._cancelled: set[int] = set()

    def _sem(self, profile_id: int, n: int) -> asyncio.Semaphore:
        if profile_id not in self._sems:
            self._sems[profile_id] = asyncio.Semaphore(max(1, n))
        return self._sems[profile_id]

    async def cancel(self, job_id: int) -> None:
        self._cancelled.add(job_id)

    async def bring_to_front(self, job_id: int) -> bool:
        page = self._pages.get(job_id)
        if page is None or page.is_closed():
            return False
        await page.bring_to_front()
        return True

    def forget_profile(self, profile_id: int) -> None:
        self._sems.pop(profile_id, None)

    async def run_job(self, context, profile_id: int, payload: PostPayload, cfg: dict, opts: PostOptions) -> None:
        async with self._sem(profile_id, opts.tabs_per_profile):
            if payload.job_id in self._cancelled:
                return
            try:
                await self._run(context, payload, cfg, opts)
            except Exception as exc:  # noqa: BLE001
                text = str(exc)
                page = self._pages.get(payload.job_id)
                left_form = False
                try:
                    left_form = page is not None and not page.is_closed() \
                        and cfg["new_product_url_marker"] not in page.url
                except Exception:  # noqa: BLE001
                    pass
                if left_form:
                    # Người dùng bấm Lưu khi app còn đang điền -> trang đã chuyển đi.
                    self.report(payload.job_id, JOB_SAVED,
                                "Trang đã chuyển khỏi form trước khi app điền xong - hãy kiểm tra lại sản phẩm")
                elif "closed" in text.lower() or "Target page" in text:
                    msg = "Trình duyệt hoặc tab đã bị đóng trước khi xong"
                    self.report(payload.job_id, JOB_CLOSED, msg)
                else:
                    log.exception("Lượt đăng %s lỗi", payload.job_id)
                    self.report(payload.job_id, JOB_ERROR, text.splitlines()[0][:300] if text else repr(exc))
            finally:
                self._cancelled.discard(payload.job_id)
                self._pages.pop(payload.job_id, None)

    async def _run(self, context, p: PostPayload, cfg: dict, opts: PostOptions) -> None:
        job = p.job_id
        self.report(job, JOB_FILLING, "Mở trang thêm sản phẩm")
        page = await context.new_page()
        self._pages[job] = page
        await page.goto(cfg["add_product_url"], wait_until="domcontentloaded", timeout=cfg["page_timeout_ms"])
        filler = FieldFiller(page, cfg)

        # Đợi form hiện ra (trang dạng ứng dụng, tải dần).
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(cfg["form_ready_timeout_sec"])
        while True:
            url = page.url.lower()
            if any(m.lower() in url for m in cfg["login_url_markers"]):
                self.report(job, JOB_ERROR, "Profile chưa đăng nhập Shopee - hãy đăng nhập trong tab vừa mở rồi đăng lại")
                return
            if await filler.find("name", cfg["fields"]["name"]):
                break
            if loop.time() > deadline:
                self.report(job, JOB_ERROR, "Không tìm thấy ô 'Tên sản phẩm'. Có thể Shopee đã đổi giao diện: "
                                            "dùng nút 'Chụp cấu trúc trang' rồi gửi file cho người hỗ trợ")
                return
            await asyncio.sleep(1.0)
        if job in self._cancelled:
            self.report(job, JOB_CANCELLED, "Đã hủy")
            return

        notes: list[str] = []
        if p.images:
            self.report(job, JOB_FILLING, f"Đang tải {len(p.images)} ảnh")
            ok, msg = await filler.upload_images(p.images)
            if not ok:
                notes.append(msg)

        self.report(job, JOB_FILLING, "Điền tên và mô tả")
        for key, value in (("name", p.name), ("description", p.description)):
            result, msg = await filler.fill_field(key, value)
            if result == "missing":
                notes.append(f"Không tìm thấy ô {LABELS[key]}")
            elif result == "mismatch":
                notes.append(f"{LABELS[key]}: {msg}")

        # Các ô chỉ hiện sau khi chọn ngành hàng.
        pending: dict[str, object] = {}
        if p.price:
            pending["price"] = p.price
        if p.stock is not None:
            pending["stock"] = p.stock
        if p.weight_g:
            pending["weight"] = p.weight_g
        if p.dims:
            pending["dimensions"] = p.dims
        if p.sku:
            pending["sku"] = p.sku

        deadline = loop.time() + opts.wait_fields_minutes * 60
        asked = False
        while pending:
            for key in list(pending):
                if key == "dimensions":
                    result, msg = await filler.fill_dimensions(pending[key])
                else:
                    result, msg = await filler.fill_field(key, pending[key])
                if result == "ok":
                    pending.pop(key)
                elif result == "mismatch":
                    notes.append(f"{LABELS[key]}: {msg}")
                    pending.pop(key)
            if not pending:
                break
            if page.is_closed():
                self.report(job, JOB_CLOSED, "Tab đã bị đóng trước khi điền xong")
                return
            if job in self._cancelled:
                self.report(job, JOB_CANCELLED, "Đã hủy")
                return
            if loop.time() > deadline:
                notes.append("Hết thời gian chờ, chưa điền: " + ", ".join(LABELS[k] for k in pending))
                break
            if not asked:
                self.report(job, JOB_NEED_CATEGORY,
                            "Hãy chọn Ngành hàng trong tab này. App sẽ tự điền: "
                            + ", ".join(LABELS[k] for k in pending))
                asked = True
            await asyncio.sleep(opts.poll_sec)

        summary = "; ".join(notes)
        marker = cfg["new_product_url_marker"]
        if opts.auto_save and not pending:
            if await filler.click_save(opts.save_mode):
                self.report(job, JOB_FILLED, "Đã bấm Lưu, đang chờ Shopee xử lý"
                            + (f" ({summary})" if summary else ""))
            else:
                notes.append("Không thấy nút Lưu, hãy tự bấm")
                summary = "; ".join(notes)
                self.report(job, JOB_FILLED, "Kiểm tra lại rồi tự bấm Lưu. " + summary)
        else:
            self.report(job, JOB_FILLED,
                        "Kiểm tra lại ngành hàng, thuộc tính bắt buộc (thương hiệu...) rồi bấm Lưu"
                        + (f". Lưu ý: {summary}" if summary else ""))

        # Theo dõi: trang rời khỏi form thêm sản phẩm = đã lưu.
        watch_deadline = loop.time() + opts.watch_minutes * 60
        while True:
            if page.is_closed():
                self.report(job, JOB_CLOSED, "Tab đã đóng mà chưa thấy lưu sản phẩm")
                break
            if marker not in page.url:
                self.report(job, JOB_SAVED, "Trang đã chuyển khỏi form (Shopee đã nhận sản phẩm)")
                break
            if job in self._cancelled:
                self.report(job, JOB_CANCELLED, "Ngừng theo dõi (tab vẫn mở)")
                break
            if loop.time() > watch_deadline:
                self.report(job, JOB_FILLED, "Ngừng theo dõi sau thời gian chờ - hãy kiểm tra tab")
                break
            await asyncio.sleep(opts.poll_sec)
        self._pages.pop(job, None)


LABELS = {
    "name": "Tên sản phẩm", "description": "Mô tả", "price": "Giá", "stock": "Kho hàng",
    "weight": "Cân nặng", "dimensions": "Kích thước", "sku": "SKU",
}


async def capture_diagnostics(context, out_dir: Path) -> Path:
    """Lưu ảnh chụp, HTML và danh sách ô nhập của trang Shopee đang mở thành file zip."""
    pages = [p for p in context.pages if not p.is_closed()]
    if not pages:
        raise RuntimeError("Profile không có tab nào đang mở")
    page = next((p for p in reversed(pages) if "/product/new" in p.url), None) \
        or next((p for p in reversed(pages) if "shopee" in p.url), None) or pages[-1]
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = out_dir / f"chan_doan_{stamp}.zip"
    data = await page.evaluate(DUMP_CONTROLS_JS)
    shot = await page.screenshot(full_page=True)
    html = await page.content()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("controls.json", json.dumps(data, ensure_ascii=False, indent=2))
        zf.writestr("page.html", html)
        zf.writestr("screenshot.png", shot)
        zf.writestr("shopee_form.json", json.dumps(load_config(), ensure_ascii=False, indent=2))
    return zip_path
