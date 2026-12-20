"""Học cách điền form từ file ghi thao tác của extension Chrome.

Extension xuất file JSON gồm các ô bạn đã gán nhãn (Tên sản phẩm, Giá...) kèm chữ
nhãn thật và selector CSS trên trang Shopee. Hàm ở đây cập nhật
``data/shopee_form.json`` theo đó: thêm chữ nhãn thật vào đầu danh sách nhãn,
dùng selector nếu ổn định, ghi lại đường dẫn trang thêm sản phẩm và chữ trên nút Lưu.
"""

from __future__ import annotations

import copy
import json
import shutil
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import paths
from .shopee_poster import config_path, load_config

FORMAT = "app-shoppe-recording"
TEXT_FIELDS = {"name": "Tên sản phẩm", "description": "Mô tả", "price": "Giá", "stock": "Kho hàng",
               "weight": "Cân nặng", "sku": "SKU"}
DIMS = {"dim_rong": "rong", "dim_dai": "dai", "dim_cao": "cao"}


class RecordingError(ValueError):
    pass


def load_recording(path: Path | str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RecordingError(f"Không đọc được file: {exc}") from exc
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise RecordingError("Không phải file ghi thao tác của extension App Shoppe.")
    if not isinstance(data.get("tags"), dict):
        raise RecordingError("File không có ô nào được gán nhãn.")
    return data


def _prepend(items: list, value: str) -> list:
    value = (value or "").strip()
    if not value:
        return list(items)
    return [value] + [i for i in items if i != value]


def _short_label(label: str) -> str:
    # Nhãn dài kiểu "Kích thước đóng gói (Phí vận chuyển...)": giữ nguyên, app so khớp cả câu.
    return (label or "").strip()


def apply_recording(rec: dict, cfg: dict) -> tuple[dict, list[str], list[str]]:
    """Trả về (cấu hình mới, các dòng 'đã học', các mục còn thiếu)."""
    cfg = copy.deepcopy(cfg)
    tags: dict = rec.get("tags") or {}
    learned: list[str] = []
    missing: list[str] = []

    for key, title in TEXT_FIELDS.items():
        d = tags.get(key)
        spec = cfg["fields"][key]
        if not d:
            if key != "sku":
                missing.append(title)
            continue
        label = _short_label(d.get("label", ""))
        spec["labels"] = _prepend(spec.get("labels", []), label)
        if d.get("stable") and d.get("selector"):
            spec["selector"] = d["selector"]
        how = f"selector {spec['selector']}" if spec.get("selector") else "theo nhãn"
        learned.append(f"{title}: nhãn \"{label or '(không có)'}\", {how}")

    dims = {short: tags.get(tag) for tag, short in DIMS.items()}
    spec = cfg["fields"]["dimensions"]
    if any(dims.values()):
        first = next(d for d in dims.values() if d)
        spec["labels"] = _prepend(spec.get("labels", []), _short_label(first.get("label", "")))
        if all(d and d.get("stable") and d.get("selector") for d in dims.values()):
            spec["selectors"] = {k: d["selector"] for k, d in dims.items()}
            learned.append("Kích thước: 3 ô Rộng/Dài/Cao theo selector")
        else:
            order = sorted((d.get("group_index", 0), k) for k, d in dims.items() if d)
            if len(order) == 3:
                spec["order"] = [k for _, k in order]
            learned.append(f"Kích thước: nhãn \"{first.get('label', '')}\", thứ tự {spec.get('order')}")
        for k, d in dims.items():
            if not d:
                missing.append(f"Kích thước - {k}")
    else:
        missing.append("Kích thước")

    img = tags.get("images")
    if img:
        ispec = cfg["images"]
        ispec["labels"] = _prepend(ispec.get("labels", []), _short_label(img.get("label", "")))
        if img.get("stable") and img.get("selector"):
            ispec["selector"] = img["selector"]
        learned.append(f"Ảnh: {ispec.get('selector') or 'theo nhãn ' + repr(img.get('label', ''))}")
    else:
        missing.append("Ảnh sản phẩm")

    for tag, mode in (("save_show", "show"), ("save_hide", "hide")):
        d = tags.get(tag)
        if d and d.get("text"):
            cfg["save_buttons"][mode] = _prepend(cfg["save_buttons"].get(mode, []), d["text"])
            learned.append(f"Nút {d['text']}")
    if not tags.get("save_show"):
        missing.append("Nút Lưu & Hiển thị")

    cat = tags.get("category")
    if cat:
        cfg["category"] = {"label": cat.get("label", ""), "selector": cat.get("selector", ""),
                           "text": cat.get("text", "")}
        learned.append("Ô Ngành hàng (ghi nhớ cho bản sau)")

    # Trang thêm sản phẩm: lấy từ nơi các ô được gán nhãn.
    url = (tags.get("name") or {}).get("url") or rec.get("start_url") or ""
    parts = urlsplit(url)
    if parts.netloc.endswith("shopee.vn") and "/product/new" in parts.path:
        cfg["add_product_url"] = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
        learned.append(f"Trang thêm sản phẩm: {cfg['add_product_url']}")

    cfg["learned_from"] = {
        "exported_at": rec.get("exported_at", ""),
        "applied_at": datetime.now().isoformat(timespec="seconds"),
        "steps": len(rec.get("steps") or []),
    }
    return cfg, learned, missing


def learn_from_file(path: Path | str) -> tuple[list[str], list[str], Path]:
    """Áp dụng file ghi thao tác vào cấu hình. Trả về (đã học, còn thiếu, file sao lưu cấu hình cũ)."""
    rec = load_recording(path)
    current = load_config(remote=False)  # tạo file nếu chưa có; không chép phần của máy chủ vào file trên máy
    new_cfg, learned, missing = apply_recording(rec, current)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    rec_dir = paths.data_dir() / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    backup = rec_dir / f"shopee_form_truoc_khi_hoc_{stamp}.json"
    shutil.copyfile(config_path(), backup)
    shutil.copyfile(path, rec_dir / f"ghi_thao_tac_{stamp}.json")
    config_path().write_text(json.dumps(new_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return learned, missing, backup


def extension_dir() -> Path:
    return paths.app_dir() / "chrome-extension"
