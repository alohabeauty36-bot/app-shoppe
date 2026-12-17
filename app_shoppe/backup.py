"""Sao lưu database và thư mục profile ra file .zip.

Bỏ qua các thư mục cache của Chrome cho nhẹ. Lưu ý: cookie đăng nhập của Chrome
trên Windows được mã hóa theo tài khoản Windows, nên bản sao lưu chỉ khôi phục
được đăng nhập trên chính máy/tài khoản đó.
"""

from __future__ import annotations

import os
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from .db import Database

SKIP_DIRS = {
    "Cache", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache", "DawnCache",
    "DawnGraphiteCache", "DawnWebGPUCache", "GraphiteDawnCache", "CacheStorage",
    "ScriptCache", "Crashpad", "component_crx_cache", "extensions_crx_cache",
    "Safe Browsing", "OptimizationGuidePredictionModels", "optimization_guide_model_store",
    "BrowserMetrics", "Crash Reports",
}
SKIP_FILES = {"SingletonLock", "SingletonCookie", "SingletonSocket", "lockfile", "LOCK"}


def backup(db: Database, profiles_root: Path, folders: list[str], dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = dest_dir / f"backup_{stamp}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = Path(tmp) / "app.db"
        db.backup_to(db_copy)
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(db_copy, "app.db")
            # Khung ảnh của các shop (data/frames) và cấu hình form.
            data_root = profiles_root.parent
            frames = data_root / "frames"
            if frames.is_dir():
                for f in frames.iterdir():
                    if f.is_file():
                        zf.write(f, f"frames/{f.name}")
            form_cfg = data_root / "shopee_form.json"
            if form_cfg.is_file():
                zf.write(form_cfg, "shopee_form.json")
            for folder in folders:
                root = profiles_root / folder
                if not root.is_dir():
                    continue
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
                    for name in filenames:
                        if name in SKIP_FILES:
                            continue
                        full = Path(dirpath) / name
                        arc = Path("profiles") / full.relative_to(profiles_root)
                        try:
                            zf.write(full, arc.as_posix())
                        except (PermissionError, OSError):
                            # File đang bị khóa (trình duyệt đang mở) -> bỏ qua.
                            continue
    return zip_path
