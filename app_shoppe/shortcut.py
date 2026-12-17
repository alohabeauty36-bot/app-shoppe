"""Tạo lối tắt (shortcut) App Shoppe ngoài màn hình Desktop trên Windows."""

from __future__ import annotations

import base64
import os
import subprocess
import sys
from pathlib import Path

from . import APP_NAME, paths


def _q(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def shortcut_target() -> tuple[Path, str, Path]:
    """(file chạy, tham số, file icon)."""
    app_dir = paths.app_dir()
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable)
        return exe, "", exe
    ico = Path(__file__).resolve().parent / "assets" / "app.ico"
    run_bat = app_dir / "RUN.bat"
    if run_bat.exists():
        return run_bat, "", ico
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"
    return exe, f'"{app_dir / "run.py"}"', ico


def create_desktop_shortcut() -> str:
    """Tạo/ghi đè ``App Shoppe.lnk`` ngoài Desktop. Trả về đường dẫn file lối tắt."""
    if os.name != "nt":
        raise OSError("Chỉ tạo được lối tắt trên Windows.")
    target, args, ico = shortcut_target()
    script = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        "$desk = [Environment]::GetFolderPath('Desktop')",
        f"$lnk = Join-Path $desk {_q(APP_NAME + '.lnk')}",
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk)",
        f"$s.TargetPath = {_q(target)}",
        f"$s.Arguments = {_q(args)}",
        f"$s.WorkingDirectory = {_q(paths.app_dir())}",
        f"$s.IconLocation = {_q(str(ico) + ',0')}",
        "$s.Description = 'Quản lý nhiều shop Shopee'",
        # RUN.bat mở một cửa sổ đen trong tích tắc: thu nhỏ cho gọn.
        f"$s.WindowStyle = {7 if target.suffix.lower() == '.bat' else 1}",
        "$s.Save()",
        "Write-Output $lnk",
    ])
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    proc = subprocess.run(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand", encoded],
        capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0:
        raise OSError((proc.stderr or proc.stdout or "Không rõ lỗi").strip()[-500:])
    return proc.stdout.strip()
