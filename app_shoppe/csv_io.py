"""Nhập/xuất danh sách profile bằng file CSV (mở được bằng Excel)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from pathlib import Path

from .db import DEFAULT_START_URL, Profile
from .proxy import ProxyFormatError, parse_proxy

COLUMNS = ["ten_shop", "nhom", "nhan_vien", "proxy", "trang_dau", "ghi_chu"]

# Cho phép tiêu đề có dấu / tiếng Anh.
_ALIASES = {
    "ten_shop": {"ten_shop", "tên shop", "ten shop", "name", "shop"},
    "nhom": {"nhom", "nhóm", "group"},
    "nhan_vien": {"nhan_vien", "nhân viên", "nhan vien", "staff"},
    "proxy": {"proxy"},
    "trang_dau": {"trang_dau", "trang đầu", "trang dau", "start_url", "url"},
    "ghi_chu": {"ghi_chu", "ghi chú", "ghi chu", "note"},
}


@dataclass
class ImportResult:
    profiles: list[Profile] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _normalize_header(name: str) -> str | None:
    key = name.strip().lower().lstrip("﻿")
    for col, aliases in _ALIASES.items():
        if key in aliases:
            return col
    return None


def read_csv(path: Path | str) -> ImportResult:
    result = ImportResult()
    text = Path(path).read_text(encoding="utf-8-sig")
    if not text.strip():
        result.errors.append("File trống.")
        return result
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = list(reader)
    header = [_normalize_header(h) for h in rows[0]]
    if "ten_shop" not in header:
        result.errors.append(
            "Không thấy cột 'ten_shop'. Dòng đầu phải là tiêu đề: " + ", ".join(COLUMNS)
        )
        return result
    for line_no, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue
        values = {col: (row[i].strip() if i < len(row) else "") for i, col in enumerate(header) if col}
        name = values.get("ten_shop", "")
        if not name:
            result.errors.append(f"Dòng {line_no}: thiếu tên shop")
            continue
        try:
            proxy = parse_proxy(values.get("proxy", ""))
        except ProxyFormatError as exc:
            result.errors.append(f"Dòng {line_no} ({name}): {exc}")
            continue
        result.profiles.append(
            Profile(
                name=name,
                group_name=values.get("nhom", ""),
                staff=values.get("nhan_vien", ""),
                proxy=proxy,
                start_url=values.get("trang_dau", "") or DEFAULT_START_URL,
                note=values.get("ghi_chu", ""),
            )
        )
    return result


def write_csv(path: Path | str, profiles: list[Profile], include_password: bool) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        for p in profiles:
            if p.proxy is None:
                proxy_text = ""
            elif include_password:
                proxy_text = p.proxy.to_text()
            else:
                proxy_text = f"{p.proxy.scheme}://{p.proxy.address}"
            writer.writerow([p.name, p.group_name, p.staff, proxy_text, p.start_url, p.note])


def write_template(path: Path | str) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(COLUMNS)
        writer.writerow(["Shop mẫu 1", "Mỹ phẩm", "Lan", "1.2.3.4:8080:user:pass", DEFAULT_START_URL, ""])
        writer.writerow(["Shop mẫu 2", "Gia dụng", "Hùng", "http://user:pass@5.6.7.8:3128", "", "ghi chú"])
