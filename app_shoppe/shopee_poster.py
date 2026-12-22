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
import functools
import json
import logging
import re
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import images as imgs
from . import library
from . import paths
from . import post_sync
from . import shop_check
from .products import category_matches, normalize_category, split_category
from .db import (
    JOB_CANCELLED,
    JOB_CLOSED,
    JOB_ERROR,
    JOB_EXISTS,
    JOB_FILLED,
    JOB_FILLING,
    JOB_NEED_CATEGORY,
    JOB_SAVED,
    STEP_DEFS,
    STEP_ERROR,
    STEP_OK,
    STEP_RUNNING,
    STEP_SKIP,
    STEP_WAIT,
    STEP_WARN,
)

log = logging.getLogger(__name__)

TEXT_FIELD_SELECTOR = (
    "input:not([type=hidden]):not([type=file]):not([type=checkbox]):not([type=radio])"
    ":not([type=button]):not([type=submit]), textarea, [contenteditable=true], [contenteditable='']"
)

def _fid(field_id: str, inner: str = "") -> str:
    """Selector theo thuộc tính ổn định Shopee gắn cho từng ô của form (học từ trang thật, 12/2026)."""
    sel = f'[data-product-edit-field-unique-id="{field_id}"]'
    return f"{sel} {inner}" if inner else sel


DEFAULT_CONFIG: dict = {
    "add_product_url": "https://banhang.shopee.vn/portal/product/new",
    "new_product_url_marker": "/product/new",
    "login_url_markers": ["/account/signin", "/login", "signin", "accounts.shopee"],
    "page_timeout_ms": 60000,
    "form_ready_timeout_sec": 40,
    # Từ 12/2026 form có 2 bước: bước 1 chỉ có Ảnh, Ảnh bìa, Tên, GTIN rồi nút "Tiếp theo";
    # bước 2 mới có Ngành hàng, Mô tả, Giá, Kho, Cân nặng, Kích thước, SKU.
    "next_buttons": ["Tiếp theo"],
    "next_wait_sec": 120,      # chờ ảnh tải xong để nút Tiếp theo sáng lên
    "step2_timeout_sec": 40,   # chờ bước 2 hiện ra sau khi bấm Tiếp theo
    "fields": {
        "name": {"labels": ["Tên sản phẩm"], "selector": _fid("name", "input")},
        "description": {"labels": ["Mô tả sản phẩm"], "selector": _fid("description", ".ql-editor")},
        "price": {"labels": ["Giá"], "selector": _fid("price", "input")},
        "stock": {"labels": ["Kho hàng"], "selector": _fid("stock", "input")},
        "weight": {"labels": ["Cân nặng (Sau khi đóng gói)", "Cân nặng"], "selector": _fid("weight", "input")},
        "dimensions": {
            "labels": ["Kích thước đóng gói (Phí vận chuyển thực tế sẽ thay đổi nếu bạn nhập sai kích thước)",
                       "Kích thước đóng gói", "Kích thước"],
            "selector": "",
            "order": ["rong", "dai", "cao"],
            "selectors": {
                "rong": _fid("dimension.width", "input"),
                "dai": _fid("dimension.length", "input"),
                "cao": _fid("dimension.height", "input"),
            },
        },
        "sku": {"labels": ["SKU sản phẩm", "SKU"], "selector": _fid("parentSku", "input")},
    },
    "images": {
        "labels": ["Hình ảnh sản phẩm", "Ảnh sản phẩm"],
        "selector": _fid("images", "input[type=file]"),
        "fallback_selector": "input[type=file][accept*='image']",
        "wait_per_image_sec": 1.5,
        # Khối chứa ảnh: đọc bộ đếm "(3/9)" để biết ảnh đã vào chưa.
        "box_selector": _fid("images"),
        # Ảnh bìa: Shopee thường tự lấy ảnh đầu; nếu còn trống "(0/1)" thì app tải ảnh đầu vào.
        "cover_selector": _fid("promotionImages", "input[type=file]"),
        "cover_box_selector": _fid("promotionImages"),
    },
    # Ngành hàng: bấm ô mở bảng chọn (popup có ô tìm kiếm + các cột cấp 1, 2, 3...), bấm lần lượt từng cấp
    # rồi bấm Xác nhận. Không thấy theo cột thì gõ tên cấp cuối vào ô tìm kiếm và chọn dòng kết quả khớp.
    "category": {
        "label": "Ngành hàng", "selector": _fid("category"), "text": "",
        "open_selector": "",       # phần tử bấm để mở bảng chọn (trống = bấm vào ô Ngành hàng)
        "modal_selector": ".eds-modal__content, .eds-modal__box, .eds-modal, [role=dialog]",
        "modal_title": "Ngành hàng",
        "confirm_buttons": ["Xác nhận", "Đồng ý", "OK"],
        "cancel_buttons": ["Hủy", "Đóng"],
        "level_wait_sec": 0.8,     # chờ cột cấp sau hiện ra sau khi bấm một cấp
        "search_wait_sec": 1.5,    # chờ kết quả tìm kiếm
    },
    # Khối thuộc tính (Thương hiệu, Xuất xứ, Hạn sử dụng...): app liệt kê ô bắt buộc để bạn điền.
    "attributes_selector": _fid("brandAndAttributes"),
    # Video sản phẩm (bước 2): ô "Thêm video", nhận 1 tệp MP4 ≤30MB, 10-60 giây.
    "video": {
        "box_selector": _fid("video"),
        "main_selector": ".video-manager",          # phần tải/xem video (không gồm dòng ghi chú quy định)
        "empty_text": "Thêm video",
        "busy_pattern": r"progress|loading|uploading|spin|percent",
        "error_pattern": r"lỗi|thất bại|không thành công|không hợp lệ|vượt quá|quá dài|quá ngắn|failed|error",
        "upload_wait_sec": 300,
    },
    # Chứng từ sản phẩm (học từ trang thật 12/2026): nút "Thêm Chứng từ" mở popup "Chỉnh sửa Chứng từ
    # Sản phẩm" gồm Số Chứng từ (≤50 ký tự), Tài liệu Giấy phép (Tải tệp lên (n/3), jpg/png/pdf),
    # Ngày hết hạn (Có hiệu lực vĩnh viễn / Có ngày hết hạn), nút Hủy / Xác nhận.
    "certificate": {
        "box_selector": _fid("certificationInfo"),
        "open_buttons": ["Thêm Chứng từ", "Chỉnh sửa", "Sửa"],
        "modal_selector": ".eds-modal__content:visible",
        "modal_title": "Chứng từ Sản phẩm",
        "number_label": "Số Chứng từ",
        "file_selector": ".certification-proof input[type=file]",
        "upload_button_text": "Tải tệp lên",
        "forever_text": "Có hiệu lực vĩnh viễn",
        "confirm_text": "Xác nhận",
        "upload_wait_sec": 120,
        # Mỗi tệp là một .file-item. Đang tải: có thanh xanh (.eds-progress trong .file-item-uploading-info);
        # tải xong: thanh xanh mất và hiện các nút thao tác (.file-item-action). Bộ đếm "(n/3)" tăng NGAY
        # khi chọn tệp, trước khi tải xong, nên không dùng bộ đếm để biết đã xong.
        "file_item_selector": ".file-item",
        "uploading_selector": ".file-item-uploading-info",   # có trong trang = còn đang tải (xong thì bị gỡ)
        "progress_selector": ".eds-progress",                  # thanh xanh
        "file_done_selector": ".file-item-action",
        "file_failed_pattern": r"thất bại|lỗi|không thành công|failed|error",
    },
    # Các ô Thông tin chi tiết (học từ trang thật 12/2026). Ô chọn: có nút gợi ý dưới ô, hoặc mở
    # danh sách, gõ tìm, bấm đúng tên; chưa có thì "+ Thêm thuộc tính mới", gõ, bấm ✓. Danh sách hiện
    # ở cuối trang (không nằm trong ô). KHÔNG bấm Esc để đóng: Shopee sẽ chọn luôn dòng đang sáng.
    "attribute": {
        "item_selector": _fid("brandAndAttributes", ".attribute-select-item"),
        "title_selector": ".item-title-text",
        "counter_selector": ".item-title",
        "selector": ".eds-selector",
        "value_selector": ".eds-selector__inner",
        "chip_selector": ".attribute-item-rcmd-box__item, .brand-rcmd-box__item",
        "popper_selector": ".eds-select-popover-content:visible",
        "search_selector": ".eds-select__filter input",
        "option_selector": ".eds-option",
        "add_selector": ".eds-option-add__text",
        "add_input_selector": ".eds-option-add__input input",
        "add_confirm_selector": ".eds-option-add__add-confirm-icon",
        "appear_wait_sec": 10,
        "search_wait_sec": 6,
    },
    # Trang "Sản phẩm của tôi": tìm tên trước khi đăng để không đăng trùng (xem shop_check.py)
    "product_list": copy.deepcopy(shop_check.DEFAULT_PRODUCT_LIST),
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
        elif v == "" and isinstance(out.get(k), str) and out[k]:
            # File cấu hình của bản cũ ghi "selector": "" -> vẫn dùng selector mặc định mới.
            # (Selector sai hoặc không có trên trang thì app tự quay về tìm theo nhãn.)
            continue
        else:
            out[k] = v
    return out


def config_path() -> Path:
    return paths.data_dir() / "shopee_form.json"


_remote_form: dict = {}


def set_remote_form(form: dict | None) -> None:
    """Phần sửa cách điền form do người bán gửi từ trang quản trị (remote_config.py)."""
    global _remote_form
    _remote_form = form if isinstance(form, dict) else {}


def _fit(base: dict, override: dict) -> dict:
    """Bỏ các mục sai kiểu so với cấu hình đang có và địa chỉ ngoài Shopee, để một chỗ viết sai không làm hỏng app."""
    out = {}
    for k, v in override.items():
        cur = base.get(k)
        if isinstance(cur, dict) and isinstance(v, dict):
            out[k] = _fit(cur, v)
            continue
        number = isinstance(cur, (int, float)) and isinstance(v, (int, float)) and not isinstance(v, bool)
        if cur is not None and not number and type(v) is not type(cur):
            log.warning("Cấu hình form từ máy chủ: bỏ qua %s vì sai kiểu", k)
            continue
        if isinstance(v, str) and "://" in v:
            u = urlsplit(v)
            if u.scheme != "https" or not (u.hostname or "").endswith(".shopee.vn"):
                log.warning("Cấu hình form từ máy chủ: bỏ qua %s vì không phải trang của Shopee", k)
                continue
        out[k] = v
    return out


def load_config(remote: bool = True) -> dict:
    """Cấu hình form: mặc định của app, rồi file trên máy, rồi phần người bán gửi từ máy chủ."""
    cfg = _load_local()
    return _merge(cfg, _fit(cfg, _remote_form)) if remote and _remote_form else cfg


def _load_local() -> dict:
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
    # Có kế hoạch ảnh thì app tự cắt 1:1, gắn khung, nén ≤2MB rồi mới tải lên (đủ 9 ảnh).
    image_plan: object = None
    # Thông tin chi tiết: tên ô trên Shopee -> giá trị (Thương hiệu, Xuất xứ, Hạn sử dụng...)
    attributes: dict = field(default_factory=dict)
    # Chứng từ sản phẩm: số chứng từ + tối đa 3 tệp (.jpg/.png/.pdf), luôn chọn "Có hiệu lực vĩnh viễn"
    cert_number: str = ""
    cert_files: list = field(default_factory=list)
    # Video sản phẩm: 1 video đã chọn ngẫu nhiên trong thư mục video (rỗng = không có video)
    video: str = ""
    video_folder: str = ""
    # Ngành hàng đã lưu trong sản phẩm ("Cấp 1 > Cấp 2 > Cấp 3"); trống = để Shopee gợi ý / bạn chọn
    category: str = ""
    # Sản phẩm từ Kho: hàm tải ảnh + video lúc tới bước chuẩn bị, (progress, cancelled) -> library.CloudMedia
    media_loader: Callable | None = None
    video_note: str = ""        # kho có video nhưng không dùng được
    # Có tài khoản phần mềm: hàm khai shop với máy chủ (mã shop Shopee) -> lý do không được đăng, '' = được
    shop_gate: Callable | None = None
    shop_key: str = ""          # mã Shopee đọc từ cookie lúc khai shop, gửi kèm khi lấy ảnh kho


@dataclass
class PostOptions:
    auto_save: bool = False
    save_mode: str = "show"            # show | hide
    tabs_per_profile: int = 3
    wait_fields_minutes: float = 20    # chờ người dùng chọn ngành hàng
    watch_minutes: float = 120         # theo dõi tab chờ bấm Lưu
    poll_sec: float = 2.0
    brand: str = ""                    # Thương hiệu chọn trong danh sách của Shopee, rỗng = để bạn chọn
    check_existing: bool = False       # trước khi đăng: tìm tên trong danh sách sản phẩm của shop


Reporter = Callable[[int, str, str], None]  # job_id, trạng thái, ghi chú
# job_id, bước, trạng thái bước, chi tiết, cách xử lý, đường dẫn ảnh chụp
StepReporter = Callable[[int, str, str, str, str, str], None]


# --------------------------------------------------------------------- JS
# Tìm 1 dòng trong bảng chọn ngành hàng (chạy với phần tử popup), đánh dấu data-appshoppe-cat="1".
# mode "item": dòng có đúng tên một cấp (bấm từng cấp); mode "search": dòng kết quả tìm kiếm
# dạng "A > B > C" khớp đường dẫn (hoặc đúng tên cấp cuối).
PICK_CATEGORY_JS = r"""
(root, {name, mode, levels}) => {
  const norm = s => (s || '').normalize('NFC').replace(/[\s›»>]+$/, '').replace(/\s+/g, ' ').trim().toLowerCase();
  const fold = s => norm(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd');
  const split = s => (s || '').split(/\s*[>›»]\s*/).map(fold).filter(Boolean);
  const visible = el => {
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  document.querySelectorAll('[data-appshoppe-cat]').forEach(e => e.removeAttribute('data-appshoppe-cat'));
  const want = levels.map(fold);
  const line = el => (el.innerText || '').trim();
  const pick = el => el.closest('li, [role=option], [role=treeitem], [class*=item], [class*=option]') || el;
  const cands = [];
  for (const el of root.querySelectorAll('li, [role=option], [role=treeitem], p, span, div, a, label')) {
    if (!visible(el) || el.closest('input, textarea, button, [class*=footer]')) continue;
    const t = line(el);
    if (!t || t.includes('\n')) continue;
    if (mode === 'item') {
      if (fold(t) !== fold(name)) continue;
      // bỏ dòng "Đã chọn: A > B" (đường dẫn), chỉ lấy dòng trong các cột
      const parent = el.parentElement;
      if (parent && !line(parent).includes('\n') && /[>›»]/.test(line(parent))) continue;
      cands.push({el, exact: norm(t) === norm(name), depth: 0});
    } else {
      const parts = split(t);
      if (!parts.length) continue;
      const ok = want.length > 1
        ? parts.length >= want.length && want.every((w, i) => parts[parts.length - want.length + i] === w)
        : parts[parts.length - 1] === want[0];
      if (!ok) continue;
      cands.push({el, exact: parts.length > 1, depth: parts.length});
    }
  }
  if (!cands.length) return false;
  // ưu tiên: khớp đúng dấu / có đường dẫn đầy đủ, rồi phần tử nhỏ nhất (trong cùng)
  cands.sort((a, b) => (b.exact - a.exact) || (b.depth - a.depth));
  const best = cands.filter(c => c.exact === cands[0].exact && c.depth === cands[0].depth)
    .filter(c => !cands.some(o => o !== c && c.el.contains(o.el)));
  const target = pick((best[0] || cands[0]).el);
  target.setAttribute('data-appshoppe-cat', '1');
  return true;
}
"""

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
  let labelText = '', how = '', labelCount = 0;
  const mark = fields => {
    fields.forEach((f, i) => f.setAttribute('data-appshoppe', key + '-' + i));
    return {count: fields.length, how, label: labelText, labels: labelCount};
  };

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
  // Đếm số nhãn khác nhau trên trang khớp (bỏ phần tử chứa nhãn khác) để biết có dễ nhầm không.
  const vis = exact.map(c => c[1]).filter(visible);
  labelCount = vis.filter(a => !vis.some(b => b !== a && a.contains(b))).length;
  for (const [, lab] of candidates) {
    if (!visible(lab)) continue;
    labelText = (lab.innerText || lab.textContent || '').replace(/\s+/g, ' ').trim()
      .replace(/^[*\s]+/, '').replace(/\s*\d+\s*\/\s*\d+$/, '').slice(0, 80);
    how = 'label';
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
  how = 'placeholder'; labelText = '';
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


REQUIRED_ATTRS_JS = r"""
(sel) => {
  const box = document.querySelector(sel);
  if (!box) return null;
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  box.querySelectorAll('.edit-row').forEach(row => {
    const lab = row.querySelector('.edit-label');
    if (!lab) return;
    const t = norm(lab.innerText);
    if (!t.startsWith('*')) return;
    const name = t.replace(/^[*\s]+/, '').replace(/\s*\d+\s*\/\s*\d+$/, '');
    const body = norm(row.innerText.slice(lab.innerText.length));
    const inputs = [...row.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio])')];
    const empty = /Vui lòng chọn|Vui lòng điền/i.test(body) || (inputs.length > 0 && inputs.every(i => !i.value));
    out.push({name, empty});
  });
  return out;
}
"""


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s or "")


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _unaccent(s: str) -> str:
    """Bỏ dấu tiếng Việt để so sánh khi gõ thiếu dấu (Viet Nam = Việt Nam)."""
    t = unicodedata.normalize("NFD", _fold(s)).replace("đ", "d")
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _fold(s: str) -> str:
    """So tên không phân biệt hoa/thường, khoảng trắng, kiểu gõ dấu tiếng Việt."""
    return _norm_text(unicodedata.normalize("NFC", s or "")).casefold()


HINT_MISSING = ("App không thấy ô \"{title}\" trên trang. Lượt này hãy tự điền ô đó trong tab. "
                "Để lần sau app tự điền: trên extension bấm Ghi tiếp → bấm vào ô {title} → chọn "
                "\"Ô này là {title}\" → Xuất file → trong app bấm \"Học từ extension\".")
HINT_AMBIGUOUS = ("Trang có {n} ô có thể là \"{title}\". App đã điền vào ô viền ĐỎ trong ảnh chụp "
                  "(ô viền cam là các ô khác cũng khớp). Nếu app chọn sai: sửa tay trong tab, rồi dùng "
                  "extension gán lại ô {title} để lần sau chọn đúng.")
HINT_DIMS_ORDER = ("Các ô kích thước không ghi rõ ô nào là Rộng/Dài/Cao nên app điền theo thứ tự Rộng → Dài → Cao. "
                   "Xem ảnh chụp/tab, nếu sai thì sửa tay; để lần sau đúng, dùng extension gán từng ô "
                   "Kích thước - Rộng/Dài/Cao.")
HINT_PREPARE = ("Kiểm tra thư mục ảnh đại diện / thư mục ảnh sản phẩm (cần ít nhất 8 ảnh khác ảnh đại diện) "
                "và file khung của shop, rồi bấm \"Đăng lại\".")
HINT_LIBRARY = ("Kiểm tra mạng rồi bấm \"Đăng lại\". Vẫn lỗi: báo người quản lý kho xem lại ảnh của sản phẩm "
                "(file Google Drive phải chia sẻ \"Bất kỳ ai có đường liên kết\").")
HINT_FRAME = "Xem ảnh đã chuẩn bị trong data/post_images. Nếu khung che ảnh hoặc bị méo, đổi file khung ở hộp thoại Sửa shop."
HINT_IMAGE_COUNT = ("Shopee phải có đủ {n} ảnh. Bấm \"Xem tab\", tải bù ảnh còn thiếu (ảnh đã chuẩn bị nằm trong "
                    "data/post_images) hoặc chờ ảnh tải xong rồi mới bấm Lưu.")
HINT_MISMATCH = ("Shopee không nhận đúng giá trị (ô giới hạn ký tự, sai định dạng, hoặc app điền nhầm ô). "
                 "Xem ảnh chụp và sửa lại trong tab.")
HINT_LOGIN = "Đăng nhập Shopee trong tab vừa mở (profile này), rồi chọn lượt này và bấm \"Đăng lại\"."
HINT_FORM = ("Xem ảnh chụp để biết trang đang hiện gì. Nếu Shopee đã đổi giao diện: dùng extension ghi lại "
             "thao tác đăng tay, hoặc bấm \"Chụp cấu trúc trang\" rồi gửi file cho người hỗ trợ.")
HINT_CATEGORY = ("Bấm \"Xem tab\" để chuyển tới tab Shopee và chọn Ngành hàng. "
                 "App sẽ tự điền các ô còn lại ngay khi chúng hiện ra.")
HINT_CATEGORY_AUTO = ("App không tự chọn được ngành hàng đã lưu trong sản phẩm. Bấm \"Xem tab\" để chọn đúng ngành hàng "
                      "trong tab Shopee rồi bấm Lưu. Kiểm tra tên ngành hàng trong cửa sổ Sửa sản phẩm (mục Thông tin "
                      "chi tiết) có đúng như Shopee hiển thị không. Lần nào cũng lỗi: gửi ảnh chụp và file "
                      "nganh_hang_luot... trong data/diagnostics cho người phát triển.")
HINT_SAVE = "Kiểm tra lại các thuộc tính bắt buộc của ngành hàng (thương hiệu, xuất xứ...) rồi bấm Lưu trong tab."
HINT_SAVE_REJECTED = ("App đã bấm Lưu nhưng Shopee chưa nhận - thường do thiếu ngành hàng hoặc thuộc tính bắt buộc. "
                      "Xem ảnh chụp/tab, bổ sung rồi tự bấm Lưu.")
HINT_IMAGES = ("Không tải được ảnh. Hãy tự tải ảnh trong tab. Để lần sau app tự làm: dùng extension, "
               "chọn ảnh bằng tay khi đang ghi (ô ảnh tự được nhận ra).")

HINT_NEXT = ("Shopee chưa cho bấm \"Tiếp theo\" - thường do ảnh chưa tải xong, thiếu ảnh bìa, hoặc tên sản phẩm "
             "chưa hợp lệ (quá ngắn, có từ cấm). Xem tab, sửa rồi tự bấm Tiếp theo: app sẽ chờ bước 2 hiện ra "
             "và điền tiếp.")
HINT_STEP2 = ("Đã bấm \"Tiếp theo\" nhưng Shopee chưa chuyển sang bước 2. Xem tab xem Shopee báo lỗi gì, sửa rồi "
              "bấm Tiếp theo lại - app vẫn đang chờ.")
HINT_BRAND = ("Không chọn được Thương hiệu. Thương hiệu phải có sẵn trong danh sách của Shopee (đã đăng ký). "
              "Kiểm tra tên trong cửa sổ Đăng sản phẩm (ô Thương hiệu) cho đúng từng chữ, hoặc tự chọn trong tab.")
HINT_ATTR = ("Không chọn/thêm được \"{label}\". Mở phần Thông tin chi tiết trong tab, chọn hoặc bấm "
             "\"+ Thêm thuộc tính mới\" để nhập rồi bấm ✓. Kiểm tra lại giá trị trong phần Sửa sản phẩm của app.")
ATTRIBUTE_STEPS = (
    ("brand", "Thương hiệu"),
    ("origin", "Xuất xứ"),
    ("shelf_life", "Hạn sử dụng"),
    ("maker_name", "Tên tổ chức chịu trách nhiệm sản xuất"),
    ("maker_address", "Địa chỉ tổ chức chịu trách nhiệm sản xuất"),
)
HINT_CERT = ("Chưa xác nhận được Chứng từ sản phẩm. Xem popup trong tab: điền Số Chứng từ, tải tệp (jpg/png/pdf, "
             "tối đa 3), chọn \"Có hiệu lực vĩnh viễn\" rồi bấm Xác nhận. Kiểm tra số chứng từ và tệp trong phần "
             "Sửa sản phẩm của app.")
HINT_EXISTS_UNKNOWN = ("App không chắc shop đã có sản phẩm này chưa nên KHÔNG đăng (tránh đăng trùng). "
                      "Mở trang Sản phẩm của tôi trong trình duyệt shop để tự kiểm tra rồi bấm \"Đăng lại\". "
                      "Nếu lần nào cũng báo thế này: gửi file kiem_tra_shop_... trong data/diagnostics (và ảnh chụp) "
                      "cho người hỗ trợ để chỉnh lại; tạm thời có thể bỏ tích \"Kiểm tra trùng tên trên shop\" "
                      "trong cửa sổ Đăng sản phẩm.")
HINT_SHOP_LIMIT = ("Shop vượt số shop của gói thì không đăng được. Dùng shop đã đăng trước đây, hoặc liên hệ người bán "
                   "phần mềm để đổi shop / nâng gói, rồi bấm \"Đăng lại\".")
HINT_EXISTS_FOUND = ("Shop đã có sản phẩm cùng tên nên app không đăng. Nếu đó là sản phẩm khác (chỉ trùng tên), "
                     "hãy đổi tên trong phần Sửa sản phẩm rồi đăng lại.")
HINT_VIDEO = ("Chưa tải được video. Xem ô Video sản phẩm trong tab: Shopee chỉ nhận 1 video MP4, tối đa 30MB, "
              "dài 10-60 giây. Có thể tự bấm \"Thêm video\" để tải, hoặc đổi video trong thư mục video của sản phẩm.")
HINT_ATTRS = ("Ngành hàng này có thuộc tính bắt buộc. Điền các ô có dấu * trong phần Thông tin chi tiết "
              "(chọn từ danh sách của Shopee) trước khi bấm Lưu.")

# Các bước sau bước kiểm tra trùng tên (bỏ qua hết khi không đăng)
DEFAULT_STEPS_AFTER_CHECK = [(k, t) for k, t in STEP_DEFS if k != "exists"]

FIELD_TITLES = {
    "name": "Tên sản phẩm", "description": "Mô tả sản phẩm", "price": "Giá", "stock": "Kho hàng",
    "weight": "Cân nặng", "dimensions": "Kích thước", "sku": "SKU",
}
HOW_TEXT = {"selector": "theo mã ô cố định", "label": "theo nhãn", "for": "theo nhãn",
            "placeholder": "theo chữ gợi ý trong ô"}


@dataclass
class FillResult:
    status: str                 # ok | missing | mismatch
    message: str = ""
    loc: object = None          # ô đã điền
    others: list | None = None  # các ô khác cũng khớp
    how: str = ""
    label: str = ""

    @property
    def ambiguous(self) -> bool:
        return bool(self.others)

    def where(self) -> str:
        how = HOW_TEXT.get(self.how, self.how)
        if self.how == "selector":
            return how
        return f"{how} \"{self.label}\"" if self.label else how


class FieldFiller:
    """Tìm và điền ô trên một trang."""

    def __init__(self, page, cfg: dict):
        self.page = page
        self.cfg = cfg
        self.info: dict = {}
        self.last_image_count: int | None = None

    async def find(self, key: str, spec: dict, sel: str = TEXT_FIELD_SELECTOR, allow_hidden: bool = False):
        if spec.get("selector"):
            loc = self.page.locator(spec["selector"])
            try:
                n = await loc.count()
            except Exception:  # selector viết sai
                n = 0
            found = [loc.nth(i) for i in range(n)]
            if not allow_hidden:
                # Ô có trong trang nhưng đang ẩn (vd bước 2 chưa mở) thì coi như chưa thấy.
                found = [f for f in found if await f.is_visible()]
            if found:
                self.info = {"how": "selector", "label": spec["selector"], "count": len(found), "labels": 1}
                return found
        info = await self.page.evaluate(
            FIND_FIELDS_JS, {"key": key, "labels": spec.get("labels", []), "sel": sel, "allowHidden": allow_hidden}
        )
        self.info = info
        return [self.page.locator(f'[data-appshoppe="{key}-{i}"]') for i in range(info["count"])]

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

    async def fill_field(self, key: str, value) -> FillResult:
        spec = self.cfg["fields"][key]
        fields = await self.find(key, spec)
        info = dict(self.info)
        if not fields:
            return FillResult("missing")
        numeric = key in ("price", "stock", "weight")
        usable = [f for f in fields if await f.is_visible()]
        for loc in usable or fields:
            ok, actual = await self.set_value(loc, str(value), numeric=numeric)
            others = [f for f in usable if f is not loc]
            res = FillResult("ok" if ok else "mismatch", loc=loc, others=others or None,
                             how=info.get("how", ""), label=info.get("label", ""))
            if info.get("labels", 1) > 1:
                # Nhiều chỗ trên trang cùng mang nhãn này -> dễ nhầm.
                res.message = f"Có {info['labels']} chỗ trên trang mang nhãn giống \"{res.label}\""
            if ok:
                return res
            if actual:
                res.message = f"Shopee nhận \"{actual[:40]}\" thay vì \"{str(value)[:40]}\""
                return res
        return FillResult("missing")

    async def fill_dimensions(self, dims: tuple[int, int, int]) -> FillResult:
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
                    return FillResult("ok", loc=locs["rong"], how="selector", label="Rộng/Dài/Cao")
                if len(bad) < 3:
                    return FillResult("mismatch", "Chưa điền được: " + ", ".join(bad), loc=locs[bad[0]],
                                      how="selector")
        fields = await self.find("dimensions", spec)
        info = dict(self.info)
        fields = [f for f in fields if await f.is_visible()]
        if len(fields) < 3:
            return FillResult("missing")
        # Ưu tiên khớp theo placeholder R/D/C (Rộng/Dài/Cao), không được thì theo thứ tự cấu hình.
        mapping: dict[str, object] = {}
        for f in fields:
            ph = ((await f.get_attribute("placeholder")) or "").strip().lower()
            for k, prefixes in (("rong", ("r", "rộng", "rong", "w")), ("dai", ("d", "dài", "dai", "l")),
                                ("cao", ("c", "cao", "h"))):
                if ph and any(ph == p or ph.startswith(p + " ") or ph == p + " (cm)" for p in prefixes):
                    mapping.setdefault(k, f)
        by_order = len(mapping) != 3
        if by_order:
            order = spec.get("order") or ["rong", "dai", "cao"]
            mapping = dict(zip(order, fields[:3]))
        bad = []
        for k, loc in mapping.items():
            ok, _ = await self.set_value(loc, str(values[k]), numeric=True)
            if not ok:
                bad.append(k)
        res = FillResult("ok", loc=fields[0], how=info.get("how", ""), label=info.get("label", ""),
                         others=fields[3:] or None)
        if len(fields) > 3:
            res.message = f"Khối kích thước có {len(fields)} ô, app dùng 3 ô đầu"
        elif by_order:
            res.message = "Ô không ghi rõ Rộng/Dài/Cao, app điền theo thứ tự " + "/".join(
                {"rong": "Rộng", "dai": "Dài", "cao": "Cao"}[k] for k in mapping)
        if bad:
            res.status = "mismatch"
            res.message = "Chưa điền được: " + ", ".join(bad)
        return res

    async def upload_images(self, images: list[str]) -> tuple[bool, str]:
        spec = self.cfg["images"]
        sel = "input[type=file]"
        inputs = await self.find("images", spec, sel=sel, allow_hidden=True)
        image_inputs = []
        for loc in inputs:
            accept = (await loc.get_attribute("accept")) or ""
            if not accept or "image" in accept or ".jpg" in accept or ".png" in accept:
                image_inputs.append(loc)
        how = HOW_TEXT.get(self.info.get("how", ""), "")
        if not image_inputs:
            fallback = self.page.locator(spec.get("fallback_selector") or "input[type=file]")
            if await fallback.count() == 0:
                return False, "Không thấy ô tải ảnh trên trang"
            image_inputs = [fallback.first]
            how = "ô tải ảnh đầu tiên trên trang"
        target = image_inputs[0]
        before = await self.box_count(spec.get("box_selector", "")) or 0
        multiple = await target.get_attribute("multiple") is not None
        if multiple:
            await target.set_input_files(images)
        else:
            for img in images:
                await target.set_input_files(img)
                await asyncio.sleep(1.0)
        # Chờ bộ đếm "(n/9)" của Shopee tăng đủ; không đọc được bộ đếm thì chờ theo số ảnh như cũ.
        loop = asyncio.get_running_loop()
        wait = min(25.0, 2.0 + float(spec.get("wait_per_image_sec", 1.5)) * len(images))
        deadline = loop.time() + wait
        counted = None
        while loop.time() < deadline:
            counted = await self.box_count(spec.get("box_selector", ""))
            if counted is not None and counted - before >= len(images):
                break
            await asyncio.sleep(0.5)
        self.last_image_count = counted
        msg = f"Đã chọn {len(images)} ảnh ({how})"
        if counted is not None:
            msg += f", Shopee đang có {counted} ảnh"
        cover = await self.fill_cover(images[0])
        if cover:
            msg += ". " + cover
        return True, msg

    async def _box_text(self, sel: str) -> str | None:
        if not sel:
            return None
        loc = self.page.locator(sel)
        try:
            if await loc.count() == 0:
                return None
            return _norm_text(await loc.first.inner_text())
        except Exception:  # noqa: BLE001
            return None

    async def box_count(self, sel: str) -> int | None:
        """Đọc bộ đếm kiểu "Thêm hình ảnh (3/9)" trong một khối."""
        text = await self._box_text(sel)
        m = re.search(r"\((\d+)\s*/\s*\d+\)", text or "")
        return int(m.group(1)) if m else None

    async def fill_cover(self, image: str) -> str:
        """Ảnh bìa (bắt buộc từ 12/2026): Shopee thường tự lấy ảnh đầu, nếu còn trống thì tải ảnh đầu vào."""
        spec = self.cfg["images"]
        box = spec.get("cover_box_selector", "")
        sel = spec.get("cover_selector", "")
        if not box or not sel:
            return ""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 6
        while True:
            text = await self._box_text(box)
            if text is None:
                return ""  # form không có ô ảnh bìa
            if not re.search(r"\(\s*0\s*/\s*1\s*\)", text):
                return "Ảnh bìa đã có"
            if loop.time() > deadline:
                break
            await asyncio.sleep(1.0)
        inp = self.page.locator(sel)
        if await inp.count() == 0:
            return "Ảnh bìa còn trống, không thấy ô tải ảnh bìa"
        await inp.first.set_input_files(image)
        await asyncio.sleep(2.0)
        return "Đã tải ảnh đầu làm ảnh bìa"

    async def next_button(self):
        for name in self.cfg.get("next_buttons") or []:
            btn = self.page.get_by_role("button", name=name, exact=True)
            try:
                n = await btn.count()
                for i in range(n):
                    if await btn.nth(i).is_visible():
                        return btn.nth(i)
            except Exception:  # noqa: BLE001
                pass
        return None

    @staticmethod
    async def is_clickable(btn) -> bool:
        try:
            if not await btn.is_enabled():
                return False
            cls = (await btn.get_attribute("class")) or ""
            return "disabled" not in cls
        except Exception:  # noqa: BLE001
            return False

    async def category_text(self) -> str:
        spec = self.cfg.get("category") or {}
        sel = spec.get("selector", "")
        if not sel:
            return ""
        try:
            loc = self.page.locator(sel)
            if await loc.count() == 0:
                return ""
            raw = await loc.first.inner_text()
        except Exception:  # noqa: BLE001
            return ""
        # Dòng đầu có dấu ">" là ngành hàng đang chọn (bỏ qua chữ hướng dẫn, gợi ý bên dưới).
        for line in (raw or "").splitlines():
            if ">" in line or "›" in line:
                return normalize_category(line)
        return ""

    async def _category_modal(self):
        spec = self.cfg["category"]
        modal = self.page.locator(spec["modal_selector"]).filter(has_text=spec.get("modal_title") or "")
        n = await modal.count()
        for i in range(n - 1, -1, -1):
            if await modal.nth(i).is_visible():
                return modal.nth(i)
        return None

    async def _modal_button(self, modal, names: list[str]):
        for name in names:
            btn = modal.get_by_role("button", name=name, exact=True)
            if await btn.count() == 0:
                btn = modal.get_by_text(name, exact=True)
            for i in range(await btn.count()):
                if await btn.nth(i).is_visible():
                    return btn.nth(i)
        return None

    async def category_modal_html(self) -> str:
        modal = await self._category_modal()
        try:
            return await modal.evaluate("e => e.outerHTML") if modal is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    async def close_category_modal(self) -> None:
        modal = await self._category_modal()
        if modal is None:
            return
        btn = await self._modal_button(modal, self.cfg["category"]["cancel_buttons"])
        if btn is not None:
            try:
                await btn.click()
            except Exception:  # noqa: BLE001
                pass

    async def select_category(self, path: str) -> tuple[str, str]:
        """Chọn ngành hàng theo đường dẫn "Cấp 1 > Cấp 2 > Cấp 3" (hoặc chỉ tên cấp cuối).

        Trả về (ok | missing | mismatch, mô tả). Không chọn được thì đóng bảng chọn (bấm Hủy),
        để nguyên ngành hàng Shopee đang gợi ý.
        """
        spec = self.cfg["category"]
        levels = split_category(path)
        if not levels:
            return "missing", "Sản phẩm chưa có ngành hàng"
        current = await self.category_text()
        if category_matches(current, path):
            return "ok", f"Đã đúng ngành hàng: {current}"
        box = self.page.locator(spec["selector"]) if spec.get("selector") else None
        if box is None or await box.count() == 0:
            return "missing", "Không thấy ô Ngành hàng trên trang"
        box = box.first
        opener = box.locator(spec["open_selector"]) if spec.get("open_selector") else None
        if opener is not None and await opener.count():
            box = opener.first
        await box.scroll_into_view_if_needed()
        await box.click()
        modal = None
        for _ in range(20):
            modal = await self._category_modal()
            if modal is not None:
                break
            await asyncio.sleep(0.3)
        if modal is None:
            return "missing", "Bấm ô Ngành hàng nhưng không thấy bảng chọn ngành hàng"

        how = ""
        if len(levels) > 1:
            picked = 0
            for name in levels:
                found = await modal.evaluate(PICK_CATEGORY_JS, {"name": name, "mode": "item", "levels": levels})
                if not found:
                    break
                await self.page.locator('[data-appshoppe-cat="1"]').first.click()
                picked += 1
                await asyncio.sleep(float(spec.get("level_wait_sec", 0.8)))
            if picked == len(levels):
                how = "chọn từng cấp"
        if not how:
            # Tìm theo tên cấp cuối trong ô tìm kiếm của bảng chọn
            search = modal.locator("input:not([type=hidden]):not([type=checkbox]):not([type=radio])")
            box_in = None
            for i in range(await search.count()):
                if await search.nth(i).is_visible():
                    box_in = search.nth(i)
                    break
            if box_in is not None:
                await box_in.click()
                await box_in.fill("")
                await box_in.press_sequentially(levels[-1], delay=30)
                await asyncio.sleep(float(spec.get("search_wait_sec", 1.5)))
                found = await modal.evaluate(PICK_CATEGORY_JS, {"name": levels[-1], "mode": "search",
                                                                "levels": levels})
                if found:
                    await self.page.locator('[data-appshoppe-cat="1"]').first.click()
                    await asyncio.sleep(float(spec.get("level_wait_sec", 0.8)))
                    how = "tìm theo tên"
        if not how:
            return "missing", (f"Không tìm thấy \"{levels[-1] if len(levels) == 1 else ' > '.join(levels)}\" "
                               "trong bảng chọn ngành hàng")

        btn = await self._modal_button(modal, spec["confirm_buttons"])
        if btn is None:
            return "missing", "Đã chọn ngành hàng nhưng không thấy nút Xác nhận"
        if not await self.is_clickable(btn):
            return "missing", "Nút Xác nhận chưa bấm được - có thể chưa chọn tới ngành hàng cấp cuối"
        await btn.click()
        current = ""
        for _ in range(20):
            await asyncio.sleep(0.3)
            current = await self.category_text()
            if await self._category_modal() is None and category_matches(current, path):
                return "ok", f"App đã chọn ({how}): {current}"
        if await self._category_modal() is not None:
            return "missing", "Đã bấm Xác nhận nhưng bảng chọn ngành hàng chưa đóng"
        return "mismatch", f"Sau khi chọn, ô Ngành hàng là \"{current or '(trống)'}\", không khớp \"{path}\""

    # ---------------------------------------------------------- Thông tin chi tiết
    async def _attr_item(self, label: str):
        spec = self.cfg["attribute"]
        title = self.page.locator(spec["title_selector"],
                                  has_text=re.compile(r"^\s*" + re.escape(label) + r"\s*$", re.IGNORECASE))
        return self.page.locator(spec["item_selector"]).filter(has=title)

    async def _attr_values(self, item) -> list[str] | None:
        """Giá trị đang chọn của ô; None = ô không phải ô chọn (ô gõ chữ)."""
        spec = self.cfg["attribute"]
        sel = item.locator(spec["selector"])
        if await sel.count() == 0:
            return None
        sel = sel.first
        if "multiple" in ((await sel.get_attribute("class")) or ""):
            text = await sel.inner_text()
            return [t.strip() for t in re.split(r"[\n\r]+", text)
                    if t.strip() and not re.match(r"^(Vui lòng chọn|\+\d+)$", t.strip())]
        inner = sel.locator(spec["value_selector"])
        if await inner.count() == 0:
            return []
        inner = inner.first
        if "placeholder" in ((await inner.get_attribute("class")) or ""):
            return []
        text = _norm_text(await inner.inner_text())
        return [text] if text else []

    async def _attr_counter(self, item) -> int | None:
        loc = item.locator(self.cfg["attribute"]["counter_selector"])
        if await loc.count() == 0:
            return None
        m = re.search(r"(\d+)\s*/\s*\d+", await loc.first.inner_text())
        return int(m.group(1)) if m else None

    async def _attr_has(self, item, want: str, before: int | None, wait: float = 3.0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait
        while True:
            vals = await self._attr_values(item) or []
            if any(_fold(v) == want or _unaccent(v) == _unaccent(want) for v in vals):
                return True
            counter = await self._attr_counter(item)
            if before is not None and counter is not None and counter > before:
                return True
            if loop.time() > deadline:
                return False
            await asyncio.sleep(0.3)

    @staticmethod
    async def _click_exact_in(loc, want: str) -> bool:
        """Bấm phần tử có chữ đúng bằng want (không phân biệt hoa/thường; lần 2 bỏ qua dấu).

        Danh sách của Shopee vẽ lại khi đang gõ tìm, nên đọc chữ một lượt rồi bấm ngay, chờ tối đa 3 giây;
        lỡ danh sách đổi thì trả False để vòng ngoài thử lại.
        """
        try:
            texts = await loc.all_inner_texts()
        except Exception:  # noqa: BLE001
            return False
        for same in (lambda t: _fold(t) == want, lambda t: _unaccent(t) == _unaccent(want)):
            for i, text in enumerate(texts):
                if not same(text):
                    continue
                el = loc.nth(i)
                try:
                    if await el.is_visible() and same(await el.inner_text(timeout=1000)):
                        await el.click(timeout=3000)
                        return True
                except Exception:  # noqa: BLE001
                    return False
        return False

    @staticmethod
    async def type_text(box, value: str) -> None:
        """Gõ chữ như người dùng: Shopee chỉ bật nút ✓ khi có phím gõ thật (gán chữ bằng lệnh thì không)."""
        await box.click()
        await box.fill("")
        await box.press_sequentially(value, delay=15)
        if _norm_text(await box.input_value()) != _norm_text(value):
            await box.fill(value)

    async def _nudge(self, box) -> None:
        """Gõ thêm 1 dấu cách rồi xóa đi để Shopee nhận là có phím gõ."""
        await box.press("End")
        await box.press("Space")
        await box.press("Backspace")

    async def _close_popper(self, item) -> None:
        spec = self.cfg["attribute"]
        if await self.page.locator(spec["popper_selector"]).count() == 0:
            return
        try:  # bấm ra ngoài (vào tên ô) để đóng; không dùng Esc
            await item.locator(spec["title_selector"]).first.click(timeout=3000)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(0.4)

    async def select_attribute(self, label: str, value: str, allow_add: bool = True) -> tuple[str, str]:
        """Chọn/điền một ô Thông tin chi tiết. Trả về (ok | absent | missing, mô tả)."""
        spec = self.cfg["attribute"]
        want = _fold(value)
        loop = asyncio.get_running_loop()
        appear = loop.time() + float(spec.get("appear_wait_sec", 10))
        items = await self._attr_item(label)
        while await items.count() == 0:  # khối thuộc tính hiện sau khi có ngành hàng
            if loop.time() > appear:
                return "absent", f"Ngành hàng này không có ô \"{label}\""
            await asyncio.sleep(0.5)
        item = items.first
        vals = await self._attr_values(item)
        if vals is None:  # ô gõ chữ
            box = item.locator("input:visible, textarea:visible")
            if await box.count() == 0:
                return "missing", f"Không điền được ô \"{label}\""
            ok, actual = await self.set_value(box.first, value)
            return ("ok", f"Đã điền \"{actual}\"") if ok else ("missing", f"Ô \"{label}\" không nhận giá trị")
        if any(_fold(v) == want for v in vals):
            return "ok", f"Đã có sẵn \"{value}\""
        before = await self._attr_counter(item)
        # 1) Nút gợi ý của Shopee ngay dưới ô.
        if await self._click_exact_in(item.locator(spec["chip_selector"]), want) \
                and await self._attr_has(item, want, before):
            return "ok", f"Đã chọn \"{value}\" (nút gợi ý của Shopee)"
        # 2) Mở danh sách, gõ tìm, bấm đúng tên.
        await item.scroll_into_view_if_needed()
        await item.locator(spec["selector"]).first.click()
        popper = self.page.locator(spec["popper_selector"]).last
        typed_at = None
        deadline = loop.time() + float(spec.get("search_wait_sec", 6))
        while loop.time() < deadline:
            if typed_at is None:
                search = popper.locator(spec["search_selector"])
                if await search.count() and await search.first.is_visible():
                    await self.type_text(search.first, value)
                    typed_at = loop.time()
                    await asyncio.sleep(0.8)  # chờ Shopee lọc xong danh sách
            if await self._click_exact_in(popper.locator(spec["option_selector"]), want):
                if await self._attr_has(item, want, before):
                    await self._close_popper(item)
                    return "ok", f"Đã chọn \"{value}\" trong danh sách"
                break
            if allow_add and typed_at is not None and (
                    loop.time() - typed_at > 2.5
                    or await popper.get_by_text("Không có kết quả", exact=False).count()):
                break  # không có trong danh sách -> thêm giá trị mới
            await asyncio.sleep(0.5)
        # 3) "+ Thêm thuộc tính mới": gõ giá trị rồi bấm ✓.
        if allow_add:
            add = popper.locator(spec["add_selector"])
            if await add.count() and await add.first.is_visible():
                await add.first.click()
                box = popper.locator(spec["add_input_selector"])
                for _ in range(10):
                    if await box.count() and await box.first.is_visible():
                        break
                    await asyncio.sleep(0.3)
                if await box.count():
                    # Ô "Nhập vào" luôn trống (không lấy chữ đã gõ tìm): gõ giá trị từ phần mềm rồi bấm ✓.
                    await self.type_text(box.first, value[:80])
                    confirm = popper.locator(spec["add_confirm_selector"]).first
                    for attempt in range(15):
                        if await self.is_clickable(confirm):
                            break
                        if attempt in (3, 8):
                            await self._nudge(box.first)
                        await asyncio.sleep(0.3)
                    if not await self.is_clickable(confirm):
                        await self._close_popper(item)
                        return "missing", f"Đã gõ \"{value}\" nhưng nút ✓ của Shopee vẫn mờ"
                    await confirm.click()
                    if await self._attr_has(item, want, before) or (
                            await self._click_exact_in(popper.locator(spec["option_selector"]), want)
                            and await self._attr_has(item, want, before)):
                        await self._close_popper(item)
                        return "ok", f"Đã thêm giá trị mới \"{value}\""
        await self._close_popper(item)
        got = ", ".join(await self._attr_values(item) or [])
        where = "danh sách Thương hiệu của Shopee" if not allow_add else "danh sách của Shopee và không thêm được"
        return "missing", (f"Không thấy \"{value}\" trong {where}" + (f", ô đang là \"{got}\"" if got else ""))

    async def select_brand(self, brand: str) -> tuple[str, str]:
        """Thương hiệu chỉ chọn được tên có sẵn trong danh sách của Shopee (đã đăng ký)."""
        status, msg = await self.select_attribute("Thương hiệu", brand, allow_add=False)
        return ("missing" if status == "absent" else status), msg

    # ---------------------------------------------------------- Chứng từ sản phẩm
    async def fill_certificate(self, number: str, files: list[str]) -> tuple[str, str]:
        """Mở popup Chứng từ, điền số, tải tệp, chọn Có hiệu lực vĩnh viễn, bấm Xác nhận khi đủ.

        Trả về (ok | absent | missing, mô tả). Chưa đủ thì để popup mở cho bạn làm tiếp, không bấm Xác nhận.
        """
        spec = self.cfg["certificate"]
        loop = asyncio.get_running_loop()
        box = self.page.locator(spec["box_selector"])
        appear = loop.time() + 10
        while await box.count() == 0:
            if loop.time() > appear:
                return "absent", "Ngành hàng này không có mục Chứng từ sản phẩm"
            await asyncio.sleep(0.5)
        box = box.first
        if number and _fold(number) in _fold(await box.inner_text()):
            return "ok", f"Đã có chứng từ số {number}"
        opener = None
        for name in spec["open_buttons"]:
            btn = box.get_by_role("button", name=name)
            if await btn.count():
                opener = btn.first
                break
        if opener is None:
            return "missing", "Không thấy nút Thêm Chứng từ"
        await opener.scroll_into_view_if_needed()
        await opener.click()
        modal = self.page.locator(spec["modal_selector"]).filter(has_text=spec["modal_title"])
        for _ in range(20):
            if await modal.count():
                break
            await asyncio.sleep(0.3)
        if not await modal.count():
            return "missing", "Bấm Thêm Chứng từ nhưng không thấy popup"
        modal = modal.last
        done: list[str] = []
        problems: list[str] = []

        # 1) Số Chứng từ
        num_box = modal.locator(".eds-form-item").filter(has_text=spec["number_label"]).locator("input")
        if await num_box.count():
            await self.type_text(num_box.first, number[:50])
            if _norm_text(await num_box.first.input_value()) == _norm_text(number[:50]):
                done.append(f"số {number[:50]}")
            else:
                problems.append("Số Chứng từ không nhận giá trị")
        else:
            problems.append("không thấy ô Số Chứng từ")

        # 2) Tài liệu Giấy phép (tối đa 3 tệp)
        files = files[:3]
        up = modal.locator(spec["file_selector"])
        if await up.count() == 0:
            up = modal.locator("input[type=file]")
        if await up.count():
            counter_btn = modal.get_by_role("button", name=re.compile(re.escape(spec["upload_button_text"])))

            async def uploaded() -> int | None:
                if not await counter_btn.count():
                    return None
                m = re.search(r"\((\d+)\s*/\s*\d+\)", await counter_btn.first.inner_text())
                return int(m.group(1)) if m else None

            items = modal.locator(spec["file_item_selector"])
            before_items = await items.count()
            before = await uploaded() or 0
            if max(before, before_items) >= len(files):
                done.append(f"{max(before, before_items)} tệp đã có")
            else:
                await up.first.set_input_files(files)
                want = min(3, before_items + len(files))
                status, detail = await self._wait_cert_uploads(modal, want)
                if status == "ok":
                    done.append(detail)
                else:
                    problems.append(detail)
        else:
            problems.append("không thấy nút Tải tệp lên")

        # 3) Ngày hết hạn: Có hiệu lực vĩnh viễn
        forever = modal.locator("label").filter(has_text=spec["forever_text"])
        if await forever.count():
            await forever.first.click()
            radio = forever.first.locator("input[type=radio]")
            checked = await radio.first.is_checked() if await radio.count() else True
            if checked:
                done.append("có hiệu lực vĩnh viễn")
            else:
                problems.append("chưa chọn được Có hiệu lực vĩnh viễn")
        else:
            problems.append("không thấy lựa chọn Có hiệu lực vĩnh viễn")

        if problems:
            return "missing", ("Chưa bấm Xác nhận vì " + "; ".join(problems)
                               + (". Đã làm: " + ", ".join(done) if done else ""))
        # 4) Đủ thông tin -> Xác nhận (kiểm tra lại lần cuối: không còn thanh loading xanh)
        if await self.cert_uploading(modal):
            status, detail = await self._wait_cert_uploads(modal, await modal.locator(spec["file_item_selector"]).count())
            if status != "ok":
                return "missing", "Chưa bấm Xác nhận vì " + detail
        await modal.get_by_role("button", name=spec["confirm_text"], exact=True).click()
        for _ in range(30):
            if not await self.page.locator(spec["modal_selector"]).filter(has_text=spec["modal_title"]).count():
                return "ok", "Đã xác nhận chứng từ: " + ", ".join(done)
            await asyncio.sleep(0.3)
        err = ""
        try:
            err = _norm_text(await modal.locator(".eds-form-item__error, .eds-form-item__extra, .error")
                             .first.inner_text(timeout=1000))
        except Exception:  # noqa: BLE001
            pass
        return "missing", "Đã bấm Xác nhận nhưng popup chưa đóng" + (f": {err}" if err else "")

    # ---------------------------------------------------------- Video sản phẩm
    async def _video_state(self, box) -> tuple[int, str, bool]:
        """(số phần tử đang tải hiện trên màn hình, chữ báo lỗi, ô còn trống "Thêm video")."""
        spec = self.cfg["video"]
        main = box.locator(spec["main_selector"])
        area = main.first if await main.count() else box
        busy = await area.evaluate(
            r"""(el, pattern) => {
                const re = new RegExp(pattern, 'i');
                return [...el.querySelectorAll('*')].filter(e => {
                    const cls = String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className);
                    const r = e.getBoundingClientRect();
                    return r.width > 0 && r.height > 0 && (re.test(cls) || /^\s*\d{1,3}\s*%\s*$/.test(e.textContent || ''));
                }).length;
            }""", spec["busy_pattern"])
        text = _norm_text(await area.inner_text())
        err = ""
        m = re.search(spec["error_pattern"], text, re.IGNORECASE)
        if m:
            err = text[max(0, m.start() - 40): m.end() + 60].strip()
        return busy, err, spec["empty_text"].lower() in text.lower()

    async def upload_video(self, path: str) -> tuple[str, str]:
        """Tải 1 video vào ô Video sản phẩm và chờ Shopee tải xong. Trả về (ok | absent | missing, mô tả)."""
        spec = self.cfg["video"]
        loop = asyncio.get_running_loop()
        box = self.page.locator(spec["box_selector"])
        appear = loop.time() + 10
        while await box.count() == 0:
            if loop.time() > appear:
                return "absent", "Trang không có ô Video sản phẩm"
            await asyncio.sleep(0.5)
        box = box.first
        busy, err, empty = await self._video_state(box)
        if not empty and not busy:
            return "ok", "Sản phẩm đã có video, giữ nguyên"
        inp = box.locator("input[type=file]")
        if await inp.count() == 0:
            return "missing", "Không thấy nút Thêm video"
        await box.scroll_into_view_if_needed()
        await inp.first.set_input_files(path)
        name = Path(path).name
        deadline = loop.time() + float(spec.get("upload_wait_sec", 300))
        await asyncio.sleep(2.0)
        idle_since = None
        while loop.time() < deadline:
            busy, err, empty = await self._video_state(box)
            if err:
                return "missing", f"Shopee báo lỗi khi tải video {name}: {err}"
            if busy == 0 and not empty:
                idle_since = idle_since or loop.time()
                if loop.time() - idle_since >= 3.0:  # không còn thanh tải 3 giây liền
                    return "ok", f"Đã tải video {name}"
            else:
                idle_since = None
            await asyncio.sleep(1.0)
        busy, err, empty = await self._video_state(box)
        if empty and not busy:
            return "missing", f"Đã chọn {name} nhưng Shopee không nhận video (ô vẫn trống)"
        return "missing", f"Video {name} vẫn đang tải sau {spec.get('upload_wait_sec', 300)} giây"

    async def cert_uploading(self, modal) -> int:
        """Số tệp còn đang tải trong popup Chứng từ (khối đang tải còn trong trang, hoặc thanh xanh còn hiện)."""
        spec = self.cfg["certificate"]
        n = await modal.locator(spec["uploading_selector"]).count()
        if n:
            return n
        loc = modal.locator(spec.get("progress_selector", ".eds-progress"))
        for i in range(await loc.count()):
            try:
                if await loc.nth(i).is_visible():
                    n += 1
            except Exception:  # noqa: BLE001
                continue
        return n

    async def _wait_cert_uploads(self, modal, want: int) -> tuple[str, str]:
        """Chờ đủ `want` tệp và thanh loading xanh của mọi tệp biến mất. Trả về (ok | missing, mô tả)."""
        spec = self.cfg["certificate"]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + float(spec.get("upload_wait_sec", 120))
        items = modal.locator(spec["file_item_selector"])
        finished = modal.locator(f'{spec["file_item_selector"]} {spec["file_done_selector"]}')
        failed_re = re.compile(spec["file_failed_pattern"], re.IGNORECASE)
        await asyncio.sleep(0.8)  # chờ Shopee vẽ dòng tệp và thanh xanh
        idle_since = None
        while loop.time() < deadline:
            n_items, busy, n_done = await items.count(), await self.cert_uploading(modal), await finished.count()
            n_failed = await items.filter(has_text=failed_re).count()
            if n_failed:
                return "missing", f"Shopee báo tải tệp lỗi ({n_failed} tệp)"
            if n_items >= want and busy == 0 and n_done >= want:
                return "ok", f"{n_items} tệp đã tải xong"
            # Giao diện khác (không có nút thao tác): coi là xong khi đủ tệp và không còn thanh xanh 2 giây liền.
            if n_items >= want and busy == 0:
                idle_since = idle_since or loop.time()
                if loop.time() - idle_since >= 2.0:
                    return "ok", f"{n_items} tệp đã tải xong"
            else:
                idle_since = None
            await asyncio.sleep(0.5)
        busy = await self.cert_uploading(modal)
        if busy:
            return "missing", f"Tài liệu vẫn đang tải (thanh xanh chưa mất) sau {spec.get('upload_wait_sec', 120)} giây"
        return "missing", f"Shopee mới nhận {await items.count()}/{want} tệp"

    async def required_attributes(self) -> list[dict] | None:
        sel = self.cfg.get("attributes_selector") or ""
        if not sel:
            return None
        try:
            return await self.page.evaluate(REQUIRED_ATTRS_JS, sel)
        except Exception:  # noqa: BLE001
            return None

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

    def __init__(self, report: Reporter, step_report: StepReporter | None = None,
                 learn: Callable[[int, str, str], None] | None = None):
        self.report = report
        self.step_report = step_report or (lambda *a: None)
        # Ghi nhớ sau khi Shopee nhận sản phẩm: learn(job_id, "category", ngành hàng lúc lưu)
        self.learn = learn or (lambda *a: None)
        self._sems: dict[int, asyncio.Semaphore] = {}
        self._pages: dict[int, object] = {}
        self._cancelled: set[int] = set()
        self._current_step: dict[int, str] = {}

    # ---------------------------------------------------------------- tiện ích
    def _sem(self, profile_id: int, n: int) -> asyncio.Semaphore:
        if profile_id not in self._sems:
            self._sems[profile_id] = asyncio.Semaphore(max(1, n))
        return self._sems[profile_id]

    def step(self, job: int, key: str, status: str, detail: str = "", hint: str = "", shot: str = "") -> None:
        if status == STEP_RUNNING:
            self._current_step[job] = key
        self.step_report(job, key, status, detail, hint, shot)

    async def screenshot(self, page, job: int, key: str, target=None, others=None) -> str:
        """Chụp màn hình tab; ô đã điền viền đỏ, ô khác cũng khớp viền cam."""
        try:
            folder = paths.data_dir() / "screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"luot{job}_{key}_{datetime.now().strftime('%H%M%S')}.png"
            marked = []
            for loc, color in ([(target, "#e53935")] if target is not None else []) + \
                              [(o, "#fb8c00") for o in (others or [])]:
                try:
                    await loc.evaluate(
                        "(e, c) => { e.dataset.appshoppeOldOutline = e.style.outline || '';"
                        " e.style.outline = '3px solid ' + c; e.style.outlineOffset = '2px'; }", color)
                    marked.append(loc)
                except Exception:  # noqa: BLE001
                    pass
            if target is not None:
                try:
                    await target.scroll_into_view_if_needed(timeout=3000)
                except Exception:  # noqa: BLE001
                    pass
            await page.screenshot(path=str(path), timeout=15000)
            for loc in marked:
                try:
                    await loc.evaluate("e => { e.style.outline = e.dataset.appshoppeOldOutline || '';"
                                       " e.style.outlineOffset = ''; }")
                except Exception:  # noqa: BLE001
                    pass
            return str(path)
        except Exception as exc:  # noqa: BLE001
            log.warning("Không chụp được màn hình lượt %s: %s", job, exc)
            return ""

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

    # ---------------------------------------------------------------- chạy
    async def run_job(self, context, profile_id: int, payload: PostPayload, cfg: dict, opts: PostOptions) -> None:
        async with self._sem(profile_id, opts.tabs_per_profile):
            job = payload.job_id
            if job in self._cancelled:
                return
            try:
                await self._run(context, payload, cfg, opts)
            except Exception as exc:  # noqa: BLE001
                text = str(exc)
                page = self._pages.get(job)
                left_form = False
                try:
                    left_form = page is not None and not page.is_closed() \
                        and cfg["new_product_url_marker"] not in page.url
                except Exception:  # noqa: BLE001
                    pass
                cur = self._current_step.get(job, "open")
                if left_form:
                    # Người dùng bấm Lưu khi app còn đang điền -> trang đã chuyển đi.
                    self.step(job, cur, STEP_WARN, "Trang đã chuyển đi khi app đang làm bước này",
                              "Mở sản phẩm vừa lưu trên Shopee để kiểm tra các ô app chưa kịp điền.")
                    self.step(job, "save", STEP_OK, "Trang đã chuyển khỏi form (đã lưu)")
                    self.report(job, JOB_SAVED,
                                "Trang đã chuyển khỏi form trước khi app điền xong - hãy kiểm tra lại sản phẩm")
                elif "closed" in text.lower() or "Target page" in text:
                    msg = "Trình duyệt hoặc tab đã bị đóng trước khi xong"
                    self.step(job, cur, STEP_ERROR, msg, "Mở lại profile rồi bấm \"Đăng lại\".")
                    self.report(job, JOB_CLOSED, msg)
                else:
                    log.exception("Lượt đăng %s lỗi", job)
                    first = text.splitlines()[0][:300] if text else repr(exc)
                    shot = await self.screenshot(page, job, cur) if page is not None and not page.is_closed() else ""
                    self.step(job, cur, STEP_ERROR, first, HINT_FORM, shot)
                    self.report(job, JOB_ERROR, first)
            finally:
                self._cancelled.discard(job)
                self._pages.pop(job, None)
                self._current_step.pop(job, None)

    async def _fill_and_report(self, page, filler: FieldFiller, job: int, key: str, value) -> FillResult:
        title = FIELD_TITLES[key]
        res = await (filler.fill_dimensions(value) if key == "dimensions" else filler.fill_field(key, value))
        shown = "x".join(map(str, value)) if key == "dimensions" else re.sub(r"\s+", " ", str(value))
        if len(shown) > 60:
            shown = shown[:57] + "..."
        if res.status == "ok":
            detail = f"Đã điền \"{shown}\" vào ô tìm {res.where()}"
            if res.ambiguous or res.message:
                shot = await self.screenshot(page, job, key, res.loc, res.others)
                n = 1 + len(res.others or [])
                detail += ". " + (res.message or f"Có {n} ô khớp, app chọn ô đầu tiên")
                if key == "dimensions" and not res.ambiguous:
                    hint = HINT_DIMS_ORDER
                else:
                    hint = HINT_AMBIGUOUS.format(n=max(n, 2), title=title)
                self.step(job, key, STEP_WARN, detail, hint, shot)
            else:
                self.step(job, key, STEP_OK, detail)
        elif res.status == "mismatch":
            shot = await self.screenshot(page, job, key, res.loc, res.others)
            self.step(job, key, STEP_ERROR, f"Điền \"{shown}\" {res.where()}: {res.message}", HINT_MISMATCH, shot)
        return res

    async def _go_step2(self, page, filler: FieldFiller, job: int, cfg: dict, opts: PostOptions) -> tuple[bool, int]:
        """Bước 1 -> bước 2 của form. Trả về (đi tiếp được không, số mục cần kiểm tra)."""
        loop = asyncio.get_running_loop()
        desc_spec = cfg["fields"]["description"]
        if await filler.find("description", desc_spec):
            self.step(job, "next", STEP_SKIP, "Form một trang, không cần bấm Tiếp theo")
            return True, 0
        if await filler.next_button() is None:
            self.step(job, "next", STEP_SKIP, "Không thấy nút Tiếp theo")
            return True, 0
        self.step(job, "next", STEP_RUNNING, "Chờ ảnh tải xong để bấm Tiếp theo")
        start = loop.time()
        enable_deadline = start + float(cfg.get("next_wait_sec", 120))
        step2_timeout = float(cfg.get("step2_timeout_sec", 40))
        give_up = start + max(opts.wait_fields_minutes * 60, enable_deadline - start + step2_timeout)
        clicked_at = None
        warned = False
        while True:
            if await filler.find("description", desc_spec):
                who = "app đã bấm" if clicked_at is not None else "đã sang bước 2"
                self.step(job, "next", STEP_WARN if warned else STEP_OK,
                          f"Đã sang bước 2 ({who} Tiếp theo sau {loop.time() - start:.0f} giây)"
                          + (" - trước đó có chờ lâu, xem lại ảnh/tên trong tab" if warned else ""))
                return True, 1 if warned else 0
            if job in self._cancelled:
                self.step(job, "next", STEP_SKIP, "Đã hủy")
                self.report(job, JOB_CANCELLED, "Đã hủy")
                return False, 0
            now = loop.time()
            if clicked_at is None:
                btn = await filler.next_button()
                if btn is not None and await filler.is_clickable(btn):
                    await btn.click()
                    clicked_at = now
                    self.step(job, "next", STEP_RUNNING, "Đã bấm Tiếp theo, chờ bước 2 hiện ra")
                elif now > enable_deadline and not warned:
                    warned = True
                    shot = await self.screenshot(page, job, "next", btn)
                    self.step(job, "next", STEP_WAIT,
                              f"Sau {now - start:.0f} giây nút Tiếp theo vẫn chưa bấm được", HINT_NEXT, shot)
                    self.report(job, JOB_NEED_CATEGORY, "Shopee chưa cho bấm Tiếp theo - xem tab và sửa ảnh/tên")
            elif now - clicked_at > step2_timeout:
                if not warned:
                    warned = True
                    shot = await self.screenshot(page, job, "next")
                    self.step(job, "next", STEP_WAIT, "Đã bấm Tiếp theo nhưng chưa thấy bước 2", HINT_STEP2, shot)
                    self.report(job, JOB_NEED_CATEGORY, "Shopee chưa sang bước 2 - xem tab")
                clicked_at = None  # thử bấm lại nếu nút vẫn còn
            if now > give_up:
                shot = await self.screenshot(page, job, "next")
                self.step(job, "next", STEP_ERROR, "Hết thời gian chờ sang bước 2 của form", HINT_STEP2, shot)
                self.report(job, JOB_ERROR, "Không sang được bước 2 của form - xem Theo dõi đăng")
                return False, 1
            await asyncio.sleep(1.0)

    async def _apply_category(self, page, filler: FieldFiller, job: int, p: PostPayload) -> str:
        """Chọn ngành hàng đã lưu trong sản phẩm. Trả về ok | failed | none (sản phẩm chưa có ngành hàng)."""
        if not p.category:
            return "none"
        self.report(job, JOB_FILLING, "Chọn ngành hàng")
        self.step(job, "category", STEP_RUNNING, f"Đang chọn ngành hàng đã lưu: {p.category}")
        try:
            status, msg = await filler.select_category(p.category)
        except Exception as exc:  # noqa: BLE001
            status, msg = "missing", "Lỗi khi chọn ngành hàng: " + (str(exc).splitlines() or [repr(exc)])[0][:200]
        if status == "ok":
            self.step(job, "category", STEP_OK, msg)
            return "ok"
        shot = await self.screenshot(page, job, "category")
        extra = ""
        html = await filler.category_modal_html()
        if html:
            try:
                folder = paths.data_dir() / "diagnostics"
                folder.mkdir(parents=True, exist_ok=True)
                dump = folder / f"nganh_hang_luot{job}_{datetime.now().strftime('%H%M%S')}.html"
                dump.write_text(html, encoding="utf-8")
                extra = f". Đã lưu bảng chọn vào {dump.name}"
            except OSError:
                pass
        await filler.close_category_modal()
        current = await filler.category_text()
        self.step(job, "category", STEP_WARN,
                  msg + (f". Đang để ngành hàng: {current}" if current else "") + extra, HINT_CATEGORY_AUTO, shot)
        return "failed"

    async def _check_existing(self, context, p: PostPayload, cfg: dict, opts: PostOptions) -> bool:
        """Tìm tên trong danh sách sản phẩm của shop. Trả về True nếu được đăng tiếp."""
        job = p.job_id
        if not opts.check_existing:
            self.step(job, "exists", STEP_SKIP, "Không kiểm tra (đã tắt trong cửa sổ Đăng sản phẩm)")
            return True
        self.report(job, JOB_FILLING, "Kiểm tra shop đã có sản phẩm cùng tên chưa")
        self.step(job, "exists", STEP_RUNNING, "Đang tìm tên trong trang Sản phẩm của tôi")
        res = await shop_check.check_product_on_shop(context, p.name, cfg, paths.data_dir() / "diagnostics",
                                                     tag=f"luot{job}")
        if res.status == shop_check.STATUS_ABSENT:
            self.step(job, "exists", STEP_OK, "Chưa có trên shop - đăng tiếp. " + res.detail)
            return True
        for key, _title in DEFAULT_STEPS_AFTER_CHECK:
            self.step(job, key, STEP_SKIP, "Không đăng")
        if res.status == shop_check.STATUS_FOUND:
            same = "; ".join(res.matches[:3])
            self.step(job, "exists", STEP_OK, f"{res.detail}: {same}", HINT_EXISTS_FOUND)
            self.report(job, JOB_EXISTS, "Shop đã có sản phẩm cùng tên - không đăng")
        elif res.status == shop_check.STATUS_LOGIN:
            self.step(job, "exists", STEP_ERROR, res.detail, HINT_LOGIN)
            self.report(job, JOB_ERROR, "Profile chưa đăng nhập Shopee - hãy đăng nhập rồi đăng lại")
        else:
            extra = f" Đã lưu file ghi lại: {res.debug_file}" if res.debug_file else ""
            self.step(job, "exists", STEP_ERROR, res.detail + "." + extra, HINT_EXISTS_UNKNOWN, res.screenshot)
            self.report(job, JOB_ERROR, "Không kiểm tra được shop đã có sản phẩm này chưa - chưa đăng")
        return False

    async def _check_shop(self, context, p: PostPayload) -> bool:
        """Khai shop với máy chủ trước khi đăng (số shop của gói do máy chủ giữ). Trả về True nếu được đăng."""
        job = p.job_id
        try:
            key = post_sync.shop_key_from_cookies(await context.cookies(post_sync.SHOP_COOKIE_URLS))
        except Exception:  # noqa: BLE001
            key = ""
        p.shop_key = key
        reason = await asyncio.get_running_loop().run_in_executor(None, p.shop_gate, key)
        if not reason:
            return True
        self.step(job, "exists", STEP_ERROR, reason, HINT_SHOP_LIMIT)
        for key_, _title in DEFAULT_STEPS_AFTER_CHECK:
            self.step(job, key_, STEP_SKIP, "Không đăng")
        self.report(job, JOB_ERROR, reason[:300])
        return False

    async def _run(self, context, p: PostPayload, cfg: dict, opts: PostOptions) -> None:
        job = p.job_id
        loop = asyncio.get_running_loop()
        if p.shop_gate is not None and not await self._check_shop(context, p):
            return
        if not await self._check_existing(context, p, cfg, opts):
            return
        if job in self._cancelled:
            self.report(job, JOB_CANCELLED, "Đã hủy")
            return
        self.report(job, JOB_FILLING, "Mở trang thêm sản phẩm")
        self.step(job, "open", STEP_RUNNING, cfg["add_product_url"])
        page = await context.new_page()
        self._pages[job] = page
        await page.goto(cfg["add_product_url"], wait_until="domcontentloaded", timeout=cfg["page_timeout_ms"])
        self.step(job, "open", STEP_OK, "Đã mở " + page.url[:120])
        filler = FieldFiller(page, cfg)

        # Đợi form hiện ra (trang dạng ứng dụng, tải dần).
        self.step(job, "login", STEP_RUNNING)
        self.step(job, "form", STEP_RUNNING, "Đang chờ trang tải")
        deadline = loop.time() + float(cfg["form_ready_timeout_sec"])
        while True:
            url = page.url.lower()
            if any(m.lower() in url for m in cfg["login_url_markers"]):
                shot = await self.screenshot(page, job, "login")
                self.step(job, "login", STEP_ERROR, "Shopee chuyển sang trang đăng nhập: " + page.url[:100],
                          HINT_LOGIN, shot)
                self.step(job, "form", STEP_SKIP)
                self.report(job, JOB_ERROR, "Profile chưa đăng nhập Shopee - hãy đăng nhập trong tab vừa mở rồi đăng lại")
                return
            if await filler.find("name", cfg["fields"]["name"]):
                break
            if loop.time() > deadline:
                shot = await self.screenshot(page, job, "form")
                self.step(job, "login", STEP_OK, "Không bị chuyển sang trang đăng nhập")
                self.step(job, "form", STEP_ERROR,
                          f"Sau {cfg['form_ready_timeout_sec']} giây vẫn không thấy ô \"Tên sản phẩm\" ({page.url[:80]})",
                          HINT_FORM, shot)
                self.report(job, JOB_ERROR, "Không tìm thấy ô 'Tên sản phẩm'. Xem màn hình Theo dõi đăng để biết chi tiết")
                return
            await asyncio.sleep(1.0)
        self.step(job, "login", STEP_OK, "Đã đăng nhập")
        self.step(job, "form", STEP_OK, "Đã thấy form")
        if job in self._cancelled:
            self.report(job, JOB_CANCELLED, "Đã hủy")
            return

        problems = 0
        cat_state = "none"     # ok: app đã chọn đúng ngành hàng đã lưu | failed: không chọn được | none
        expected = len(p.images)
        if p.media_loader is not None:
            self.report(job, JOB_FILLING, "Tải ảnh, video từ kho")
            self.step(job, "prepare", STEP_RUNNING, "Đang tải ảnh từ kho")
            try:
                load = functools.partial(p.media_loader, shop=p.shop_key) if p.shop_key else p.media_loader
                media = await loop.run_in_executor(
                    None, load, lambda text: self.step(job, "prepare", STEP_RUNNING, text),
                    lambda: job in self._cancelled)
            except library.Cancelled:
                self.report(job, JOB_CANCELLED, "Đã hủy")
                return
            except Exception as exc:  # noqa: BLE001
                self.step(job, "prepare", STEP_ERROR, str(exc), HINT_LIBRARY)
                self.step(job, "images", STEP_SKIP, "Chưa có ảnh để tải")
                self.report(job, JOB_ERROR, "Không tải được ảnh từ kho: " + str(exc)[:200])
                return
            p.image_plan, p.video, p.video_note = media.plan, media.video, media.video_note
        if p.image_plan is not None:
            # Chọn sẵn 1 ảnh đại diện + 8 ảnh; cắt 1:1, gắn khung shop, nén ≤2MB.
            self.report(job, JOB_FILLING, "Chuẩn bị 9 ảnh")
            self.step(job, "prepare", STEP_RUNNING, "Đang cắt ảnh 1:1, gắn khung, nén ≤2MB")
            out_dir = paths.data_dir() / "post_images" / f"luot{job}"
            try:
                result = await loop.run_in_executor(None, imgs.prepare_images, p.image_plan, out_dir)
            except Exception as exc:  # noqa: BLE001
                self.step(job, "prepare", STEP_ERROR, str(exc), HINT_PREPARE)
                self.step(job, "images", STEP_SKIP, "Chưa có ảnh để tải")
                self.report(job, JOB_ERROR, "Không chuẩn bị được ảnh: " + str(exc)[:200])
                return
            p.images = result.paths
            expected = imgs.TOTAL_IMAGES
            detail = imgs.describe(result, p.image_plan)
            if result.warnings:
                problems += 1
                self.step(job, "prepare", STEP_WARN, detail + ". Lưu ý: " + " ".join(result.warnings), HINT_FRAME)
            else:
                self.step(job, "prepare", STEP_OK, detail)
        else:
            self.step(job, "prepare", STEP_SKIP, "Dùng ảnh có sẵn, không cắt/gắn khung")
        if p.images:
            self.report(job, JOB_FILLING, f"Đang tải {len(p.images)} ảnh")
            self.step(job, "images", STEP_RUNNING, f"Đang tải {len(p.images)} ảnh")
            ok, msg = await filler.upload_images(p.images)
            counted = filler.last_image_count
            if not ok:
                problems += 1
                self.step(job, "images", STEP_ERROR, msg, HINT_IMAGES, await self.screenshot(page, job, "images"))
            elif counted is not None and counted < expected:
                problems += 1
                self.step(job, "images", STEP_ERROR,
                          f"{msg}. Shopee mới nhận {counted}/{expected} ảnh",
                          HINT_IMAGE_COUNT.format(n=expected), await self.screenshot(page, job, "images"))
            elif counted is None:
                problems += 1
                self.step(job, "images", STEP_WARN, msg + ". Không đọc được số ảnh trên trang",
                          HINT_IMAGE_COUNT.format(n=expected), await self.screenshot(page, job, "images"))
            else:
                self.step(job, "images", STEP_OK, msg)
        else:
            self.step(job, "images", STEP_SKIP, "Sản phẩm không có ảnh")

        self.report(job, JOB_FILLING, "Điền tên sản phẩm")
        for key, value in (("name", p.name), ("next", None), ("description", p.description)):
            if key == "next":
                # Form 2 bước: bấm "Tiếp theo" để sang phần Mô tả / Giá / Vận chuyển.
                ok, step_problems = await self._go_step2(page, filler, job, cfg, opts)
                problems += step_problems
                if not ok:
                    return
                cat_state = await self._apply_category(page, filler, job, p)
                if cat_state == "failed":
                    problems += 1
                self.report(job, JOB_FILLING, "Điền mô tả")
                continue
            self.step(job, key, STEP_RUNNING)
            res = await self._fill_and_report(page, filler, job, key, value)
            if res.status == "missing":
                problems += 1
                shot = await self.screenshot(page, job, key)
                self.step(job, key, STEP_ERROR, f"Không tìm thấy ô {FIELD_TITLES[key]}",
                          HINT_MISSING.format(title=FIELD_TITLES[key]), shot)
            elif res.status != "ok" or res.ambiguous or res.message:
                problems += 1

        # Video sản phẩm: 1 video chọn ngẫu nhiên trong thư mục video (không bắt buộc).
        if p.video and Path(p.video).is_file():
            self.step(job, "video", STEP_RUNNING, f"Đang tải {Path(p.video).name}")
            status, msg = await filler.upload_video(p.video)
            if status == "ok":
                self.step(job, "video", STEP_OK, msg)
            elif status == "absent":
                self.step(job, "video", STEP_SKIP, msg)
            else:
                problems += 1
                self.step(job, "video", STEP_WARN, msg, HINT_VIDEO, await self.screenshot(page, job, "video"))
        elif p.video_note:
            problems += 1
            self.step(job, "video", STEP_WARN, p.video_note, HINT_VIDEO)
        elif p.video_folder:
            problems += 1
            self.step(job, "video", STEP_WARN, "Thư mục video không có video MP4 hợp lệ (≤30MB, 10-60 giây)",
                      HINT_VIDEO)
        else:
            self.step(job, "video", STEP_SKIP, "Sản phẩm không có video")

        # Các ô chỉ hiện sau khi chọn ngành hàng.
        pending: dict[str, object] = {}
        values = {"price": p.price, "stock": p.stock, "weight": p.weight_g, "dimensions": p.dims, "sku": p.sku}
        for key, value in values.items():
            if value is None or value == "" or (key == "price" and not value):
                if key in ("price", "stock", "weight"):
                    problems += 1
                    self.step(job, key, STEP_WARN, f"Excel/giá trị mặc định không có {FIELD_TITLES[key].lower()}",
                              f"Tự nhập {FIELD_TITLES[key].lower()} trong tab trước khi Lưu.")
                else:
                    self.step(job, key, STEP_SKIP, f"Không có {FIELD_TITLES[key]} trong dữ liệu")
            else:
                pending[key] = value

        deadline = loop.time() + opts.wait_fields_minutes * 60
        asked = False
        appeared_after_ask = False  # có ô nào hiện ra sau khi chờ chọn ngành hàng không
        while pending:
            for key in list(pending):
                res = await self._fill_and_report(page, filler, job, key, pending[key])
                if res.status != "missing":
                    appeared_after_ask = appeared_after_ask or asked
                    pending.pop(key)
                    if res.status != "ok" or res.ambiguous or res.message:
                        problems += 1
            if not pending:
                break
            if page.is_closed():
                self.step(job, "category", STEP_ERROR, "Tab đã đóng khi đang chờ chọn ngành hàng")
                self.report(job, JOB_CLOSED, "Tab đã bị đóng trước khi điền xong")
                return
            if job in self._cancelled:
                self.step(job, "category", STEP_SKIP, "Đã hủy")
                self.report(job, JOB_CANCELLED, "Đã hủy")
                return
            if loop.time() > deadline:
                for key in pending:
                    problems += 1
                    shot = await self.screenshot(page, job, key)
                    self.step(job, key, STEP_ERROR,
                              f"Sau {opts.wait_fields_minutes:g} phút vẫn không thấy ô {FIELD_TITLES[key]}",
                              HINT_MISSING.format(title=FIELD_TITLES[key]), shot)
                if appeared_after_ask:
                    self.step(job, "category", STEP_OK, "Đã chọn (các ô bán hàng đã hiện ra)")
                else:
                    self.step(job, "category", STEP_WARN, "Hết thời gian chờ - có thể chưa chọn ngành hàng",
                              HINT_CATEGORY)
                break
            if not asked:
                waiting_for = ", ".join(FIELD_TITLES[k] for k in pending)
                self.step(job, "category", STEP_WAIT, "Đang chờ bạn chọn ngành hàng. Sau đó app tự điền: " + waiting_for,
                          HINT_CATEGORY)
                for key in pending:
                    self.step(job, key, STEP_WAIT, "Chờ ô hiện ra sau khi chọn ngành hàng")
                self.report(job, JOB_NEED_CATEGORY,
                            "Hãy chọn Ngành hàng trong tab này. App sẽ tự điền: " + waiting_for)
                asked = True
            await asyncio.sleep(opts.poll_sec)
        category = await filler.category_text()
        if asked and not pending:
            self.step(job, "category", STEP_OK, "Đã chọn" + (f": {category}" if category else
                                                            " (các ô bán hàng đã hiện ra)"))
        elif not asked:
            if cat_state == "ok" and category and not category_matches(category, p.category):
                problems += 1
                self.step(job, "category", STEP_WARN,
                          f"Ngành hàng đã bị đổi thành \"{category}\" (sản phẩm lưu: {p.category})", HINT_CATEGORY,
                          await self.screenshot(page, job, "category"))
            elif cat_state in ("ok", "failed"):
                pass  # đã báo ở bước chọn ngành hàng
            elif category:
                self.step(job, "category", STEP_OK,
                          f"Shopee tự gợi ý ngành hàng theo tên: {category}. Kiểm tra lại cho đúng trước khi Lưu. "
                          "Lưu xong app sẽ nhớ ngành hàng này cho sản phẩm")
            else:
                self.step(job, "category", STEP_WAIT, "Nhớ chọn đúng Ngành hàng trước khi Lưu", HINT_CATEGORY)

        # Thông tin chi tiết: Thương hiệu, Xuất xứ, Hạn sử dụng, tổ chức chịu trách nhiệm sản xuất.
        detail = dict(p.attributes or {})
        if not detail.get("Thương hiệu"):
            detail["Thương hiệu"] = opts.brand
        for key, label in ATTRIBUTE_STEPS:
            value = (detail.get(label) or "").strip()
            if not value:
                note = ("Chưa nhập Thương hiệu (trong sản phẩm và ô Thương hiệu chung) - bạn tự chọn"
                        if key == "brand" else "Chưa nhập trong sản phẩm - bạn tự chọn trên Shopee nếu cần")
                self.step(job, key, STEP_SKIP, note)
                continue
            self.step(job, key, STEP_RUNNING, f"Đang chọn \"{value}\"")
            if key == "brand":
                status, msg = await filler.select_brand(value)
            else:
                status, msg = await filler.select_attribute(label, value)
            if status == "ok":
                self.step(job, key, STEP_OK, msg)
            elif status == "absent":
                self.step(job, key, STEP_SKIP, msg)
            else:
                problems += 1
                self.step(job, key, STEP_WARN, msg, HINT_BRAND if key == "brand" else HINT_ATTR.format(label=label),
                          await self.screenshot(page, job, key))

        # Chứng từ sản phẩm: chỉ làm khi phần mềm có đủ số chứng từ và tệp.
        cert_files = [f for f in (p.cert_files or []) if Path(f).is_file()]
        if not p.cert_number and not p.cert_files:
            self.step(job, "certificate", STEP_SKIP, "Sản phẩm chưa có số chứng từ / tài liệu")
        elif not p.cert_number or not cert_files:
            problems += 1
            self.step(job, "certificate", STEP_WARN,
                      "Thiếu " + ("số chứng từ" if not p.cert_number else "tệp tài liệu (không thấy tệp trên máy)")
                      + " - app không mở popup Chứng từ", HINT_CERT)
        else:
            self.step(job, "certificate", STEP_RUNNING, f"Đang điền chứng từ số {p.cert_number}")
            status, msg = await filler.fill_certificate(p.cert_number, cert_files)
            if status == "ok":
                self.step(job, "certificate", STEP_OK, msg)
            elif status == "absent":
                self.step(job, "certificate", STEP_SKIP, msg)
            else:
                problems += 1
                self.step(job, "certificate", STEP_WARN, msg, HINT_CERT,
                          await self.screenshot(page, job, "certificate"))

        attrs = await filler.required_attributes()
        attrs_missing = bool(attrs and any(a.get("empty") for a in attrs))
        if attrs is None:
            self.step(job, "attributes", STEP_SKIP, "Không thấy khối thuộc tính trên trang")
        else:
            empty = [a["name"] for a in attrs if a.get("empty")]
            names = ", ".join(a["name"] for a in attrs)
            if empty:
                self.step(job, "attributes", STEP_WAIT,
                          "Còn trống (bắt buộc): " + ", ".join(empty), HINT_ATTRS)
            elif attrs:
                self.step(job, "attributes", STEP_OK, "Các ô bắt buộc đã có giá trị: " + names)
            else:
                self.step(job, "attributes", STEP_OK, "Ngành hàng này không có thuộc tính bắt buộc")

        note = f" ({problems} mục cần kiểm tra - xem Theo dõi đăng)" if problems else ""
        marker = cfg["new_product_url_marker"]
        clicked_at = None
        if opts.auto_save and problems == 0 and not attrs_missing:
            if await filler.click_save(opts.save_mode):
                clicked_at = loop.time()
                self.step(job, "save", STEP_RUNNING, "Đã bấm Lưu, đang chờ Shopee xử lý")
                self.report(job, JOB_FILLED, "Đã bấm Lưu, đang chờ Shopee xử lý")
            else:
                shot = await self.screenshot(page, job, "save")
                self.step(job, "save", STEP_WAIT, "Không thấy nút Lưu để tự bấm", HINT_SAVE, shot)
                self.report(job, JOB_FILLED, "Không thấy nút Lưu - hãy tự bấm")
        else:
            why = ""
            if opts.auto_save and problems:
                why = " (không tự bấm vì còn mục cần kiểm tra)"
            elif opts.auto_save and attrs_missing:
                why = " (không tự bấm vì còn thuộc tính bắt buộc trống)"
            self.step(job, "save", STEP_WAIT, "Chờ bạn kiểm tra rồi bấm Lưu" + why, HINT_SAVE)
            self.report(job, JOB_FILLED,
                        "Kiểm tra lại ngành hàng, thuộc tính bắt buộc (thương hiệu...) rồi bấm Lưu" + note)

        # Theo dõi: trang rời khỏi form thêm sản phẩm = đã lưu.
        watch_deadline = loop.time() + opts.watch_minutes * 60
        warned_reject = False
        last_cat = category   # ngành hàng lúc bấm Lưu (đọc liên tục khi còn ở form)
        while True:
            if page.is_closed():
                self.step(job, "save", STEP_ERROR, "Tab đã đóng mà chưa thấy lưu sản phẩm",
                          "Nếu chưa lưu: chọn lượt này và bấm \"Đăng lại\".")
                self.report(job, JOB_CLOSED, "Tab đã đóng mà chưa thấy lưu sản phẩm")
                break
            if marker in page.url:
                try:
                    last_cat = await filler.category_text() or last_cat
                except Exception:  # noqa: BLE001
                    pass
            if marker not in page.url:
                if last_cat:
                    self.learn(job, "category", last_cat)
                if not asked and not category:
                    self.step(job, "category", STEP_OK, "Đã chọn (Shopee đã nhận sản phẩm)"
                              + (f": {last_cat}" if last_cat else ""))
                if attrs_missing:
                    self.step(job, "attributes", STEP_OK, "Đã điền (Shopee đã nhận sản phẩm)")
                self.step(job, "save", STEP_OK, "Shopee đã nhận sản phẩm (trang đã chuyển khỏi form)")
                self.report(job, JOB_SAVED, "Trang đã chuyển khỏi form (Shopee đã nhận sản phẩm)" + note)
                break
            if job in self._cancelled:
                self.step(job, "save", STEP_SKIP, "Ngừng theo dõi (tab vẫn mở)")
                self.report(job, JOB_CANCELLED, "Ngừng theo dõi (tab vẫn mở)")
                break
            if clicked_at is not None and not warned_reject and loop.time() - clicked_at > 20:
                warned_reject = True
                shot = await self.screenshot(page, job, "save")
                self.step(job, "save", STEP_WARN, "Đã bấm Lưu 20 giây nhưng trang vẫn ở form", HINT_SAVE_REJECTED, shot)
                self.report(job, JOB_FILLED, "Shopee chưa nhận khi bấm Lưu - xem Theo dõi đăng")
            if loop.time() > watch_deadline:
                self.step(job, "save", STEP_WARN, "Ngừng theo dõi sau thời gian chờ", "Kiểm tra tab Shopee.")
                self.report(job, JOB_FILLED, "Ngừng theo dõi sau thời gian chờ - hãy kiểm tra tab")
                break
            await asyncio.sleep(opts.poll_sec)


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
