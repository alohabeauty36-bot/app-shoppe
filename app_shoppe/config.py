"""Cấu hình bản thương mại: địa chỉ máy chủ tài khoản.

``API_URL`` trống: app chạy như trước, không có trang đăng nhập (dùng nội bộ).
``API_URL`` có địa chỉ: phải đăng nhập mới dùng được, app áp giới hạn theo gói và có Kho sản phẩm.
Tài liệu các API: docs/API.md. Chạy thử không cần máy chủ thật: tools/mock_api.py.
"""

from __future__ import annotations

import os
import sys
from urllib.parse import urlparse

# Điền địa chỉ API thật vào đây trước khi đóng gói .exe giao cho khách, vd "https://api.tenmien.vn/v1"
API_URL = ""

# Hiện ở trang đăng nhập và hộp thoại Tài khoản
SUPPORT_TEXT = "Chưa có tài khoản hoặc hết hạn? Liên hệ người bán phần mềm."
RENEW_TEXT = "Cần gia hạn hoặc đổi gói? Liên hệ người bán phần mềm."

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(Exception):
    pass


def is_safe_url(url: str) -> bool:
    """Chỉ dùng https; http chỉ cho máy chủ chạy thử trên chính máy này."""
    u = urlparse(url)
    return bool(u.hostname) and (u.scheme == "https" or (u.scheme == "http" and u.hostname in LOCAL_HOSTS))


def api_url() -> str:
    """Địa chỉ API, '' = chế độ nội bộ. Bản .exe chỉ dùng hằng số ở trên, không nhận biến môi trường."""
    url = API_URL
    if not getattr(sys, "frozen", False):
        url = os.environ.get("APP_SHOPPE_API", url)
    url = url.strip().rstrip("/")
    if url and not is_safe_url(url):
        raise ConfigError(f"Địa chỉ máy chủ phải bắt đầu bằng https:// : {url}")
    return url


def is_commercial() -> bool:
    return bool(api_url())
