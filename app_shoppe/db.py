"""Lưu danh sách profile và cài đặt bằng SQLite."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import secret
from .proxy import Proxy

DEFAULT_START_URL = "https://banhang.shopee.vn/"

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    group_name      TEXT NOT NULL DEFAULT '',
    staff           TEXT NOT NULL DEFAULT '',
    proxy_scheme    TEXT NOT NULL DEFAULT '',
    proxy_host      TEXT NOT NULL DEFAULT '',
    proxy_port      INTEGER NOT NULL DEFAULT 0,
    proxy_user      TEXT NOT NULL DEFAULT '',
    proxy_pass_enc  TEXT NOT NULL DEFAULT '',
    start_url       TEXT NOT NULL DEFAULT '',
    note            TEXT NOT NULL DEFAULT '',
    folder          TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    last_opened_at  TEXT NOT NULL DEFAULT '',
    check_ok        INTEGER,            -- NULL: chưa kiểm tra, 1: sống, 0: lỗi
    check_ip        TEXT NOT NULL DEFAULT '',
    check_country   TEXT NOT NULL DEFAULT '',
    check_latency   INTEGER NOT NULL DEFAULT 0,
    check_error     TEXT NOT NULL DEFAULT '',
    check_at        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "browser_channel": "chrome",   # chrome | msedge | chromium
    "open_delay_sec": "3",          # giãn cách khi mở nhiều profile
    "check_workers": "8",           # số proxy kiểm tra cùng lúc
    "check_before_open": "1",       # kiểm tra proxy trước khi mở
}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Profile:
    id: int | None = None
    name: str = ""
    group_name: str = ""
    staff: str = ""
    proxy: Proxy | None = None
    start_url: str = DEFAULT_START_URL
    note: str = ""
    folder: str = ""
    created_at: str = ""
    last_opened_at: str = ""
    check_ok: bool | None = None
    check_ip: str = ""
    check_country: str = ""
    check_latency: int = 0
    check_error: str = ""
    check_at: str = ""
    proxy_error: str = field(default="", compare=False)  # lỗi giải mã mật khẩu, nếu có


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        with self._lock:
            self.conn.close()

    # ---------------- profiles ----------------
    def _row_to_profile(self, row: sqlite3.Row) -> Profile:
        proxy = None
        proxy_error = ""
        if row["proxy_host"]:
            try:
                password = secret.decrypt(row["proxy_pass_enc"])
            except secret.SecretError as exc:
                password = ""
                proxy_error = str(exc)
            proxy = Proxy(row["proxy_scheme"] or "http", row["proxy_host"], row["proxy_port"],
                          row["proxy_user"], password)
        return Profile(
            id=row["id"], name=row["name"], group_name=row["group_name"], staff=row["staff"],
            proxy=proxy, start_url=row["start_url"], note=row["note"], folder=row["folder"],
            created_at=row["created_at"], last_opened_at=row["last_opened_at"],
            check_ok=None if row["check_ok"] is None else bool(row["check_ok"]),
            check_ip=row["check_ip"], check_country=row["check_country"],
            check_latency=row["check_latency"], check_error=row["check_error"],
            check_at=row["check_at"], proxy_error=proxy_error,
        )

    @staticmethod
    def _proxy_columns(proxy: Proxy | None) -> dict:
        if proxy is None:
            return dict(proxy_scheme="", proxy_host="", proxy_port=0, proxy_user="", proxy_pass_enc="")
        return dict(
            proxy_scheme=proxy.scheme, proxy_host=proxy.host, proxy_port=proxy.port,
            proxy_user=proxy.username, proxy_pass_enc=secret.encrypt(proxy.password),
        )

    def list_profiles(self) -> list[Profile]:
        with self._lock:
            rows = self.conn.execute("SELECT * FROM profiles ORDER BY id").fetchall()
        return [self._row_to_profile(r) for r in rows]

    def get_profile(self, profile_id: int) -> Profile | None:
        with self._lock:
            row = self.conn.execute("SELECT * FROM profiles WHERE id=?", (profile_id,)).fetchone()
        return self._row_to_profile(row) if row else None

    def add_profile(self, profile: Profile) -> Profile:
        cols = dict(
            name=profile.name.strip(), group_name=profile.group_name.strip(),
            staff=profile.staff.strip(), start_url=profile.start_url.strip(),
            note=profile.note, created_at=now_text(), **self._proxy_columns(profile.proxy),
        )
        with self._lock:
            cur = self.conn.execute(
                f"INSERT INTO profiles ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                tuple(cols.values()),
            )
            new_id = cur.lastrowid
            self.conn.execute("UPDATE profiles SET folder=? WHERE id=?", (f"profile_{new_id:04d}", new_id))
            self.conn.commit()
        return self.get_profile(new_id)

    def update_profile(self, profile: Profile) -> Profile:
        old = self.get_profile(profile.id)
        cols = dict(
            name=profile.name.strip(), group_name=profile.group_name.strip(),
            staff=profile.staff.strip(), start_url=profile.start_url.strip(),
            note=profile.note, **self._proxy_columns(profile.proxy),
        )
        # Đổi proxy thì kết quả kiểm tra cũ không còn đúng.
        if old is not None and old.proxy != profile.proxy:
            cols.update(check_ok=None, check_ip="", check_country="", check_latency=0,
                        check_error="", check_at="")
        with self._lock:
            self.conn.execute(
                f"UPDATE profiles SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?",
                (*cols.values(), profile.id),
            )
            self.conn.commit()
        return self.get_profile(profile.id)

    def delete_profile(self, profile_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM profiles WHERE id=?", (profile_id,))
            self.conn.commit()

    def save_check_result(self, profile_id: int, ok: bool, ip: str, country: str,
                          latency_ms: int, error: str) -> None:
        with self._lock:
            self.conn.execute(
                "UPDATE profiles SET check_ok=?, check_ip=?, check_country=?, check_latency=?, "
                "check_error=?, check_at=? WHERE id=?",
                (1 if ok else 0, ip, country, latency_ms, error, now_text(), profile_id),
            )
            self.conn.commit()

    def mark_opened(self, profile_id: int) -> None:
        with self._lock:
            self.conn.execute("UPDATE profiles SET last_opened_at=? WHERE id=?", (now_text(), profile_id))
            self.conn.commit()

    def groups(self) -> list[str]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT DISTINCT group_name FROM profiles WHERE group_name<>'' ORDER BY group_name"
            ).fetchall()
        return [r[0] for r in rows]

    def staff_names(self) -> list[str]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT DISTINCT staff FROM profiles WHERE staff<>'' ORDER BY staff"
            ).fetchall()
        return [r[0] for r in rows]

    # ---------------- settings ----------------
    def get_setting(self, key: str) -> str:
        with self._lock:
            row = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else DEFAULT_SETTINGS.get(key, "")

    def get_int_setting(self, key: str, minimum: int = 0) -> int:
        try:
            return max(minimum, int(self.get_setting(key)))
        except ValueError:
            return max(minimum, int(DEFAULT_SETTINGS.get(key, "0")))

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
            self.conn.commit()

    def backup_to(self, dest: Path) -> None:
        """Sao chép database đang mở ra file khác một cách an toàn."""
        with self._lock:
            target = sqlite3.connect(str(dest))
            try:
                self.conn.backup(target)
            finally:
                target.close()


def find_duplicate_proxies(profiles: list[Profile]) -> dict[str, list[int]]:
    """Proxy (host:port + user) nào đang dùng cho từ 2 profile trở lên."""
    seen: dict[str, list[int]] = {}
    for p in profiles:
        if p.proxy is None:
            continue
        key = f"{p.proxy.host.lower()}:{p.proxy.port}|{p.proxy.username}"
        seen.setdefault(key, []).append(p.id)
    return {k: ids for k, ids in seen.items() if len(ids) > 1}


def duplicate_ip_ids(profiles: list[Profile]) -> dict[str, list[int]]:
    """IP thoát ra (lần kiểm tra gần nhất) trùng giữa các profile."""
    seen: dict[str, list[int]] = {}
    for p in profiles:
        if p.check_ok and p.check_ip:
            seen.setdefault(p.check_ip, []).append(p.id)
    return {ip: ids for ip, ids in seen.items() if len(ids) > 1}
