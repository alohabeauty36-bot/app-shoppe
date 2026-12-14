"""Đường dẫn dữ liệu của ứng dụng.

Mặc định mọi dữ liệu nằm trong thư mục ``data`` cạnh file chạy (kiểu "portable"),
để chép cả thư mục sang chỗ khác trên cùng máy vẫn dùng được.
Có thể đổi bằng biến môi trường ``APP_SHOPPE_DATA``.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if getattr(sys, "frozen", False):  # chạy từ file .exe (PyInstaller)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    custom = os.environ.get("APP_SHOPPE_DATA")
    path = Path(custom) if custom else app_dir() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return data_dir() / "app.db"


def profiles_dir() -> Path:
    path = data_dir() / "profiles"
    path.mkdir(parents=True, exist_ok=True)
    return path


def backups_dir() -> Path:
    path = data_dir() / "backups"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_path() -> Path:
    return data_dir() / "app.log"
