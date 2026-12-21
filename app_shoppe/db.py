"""Lưu danh sách profile và cài đặt bằng SQLite."""

from __future__ import annotations

import sqlite3
import threading
import time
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
    frame_path      TEXT NOT NULL DEFAULT '',
    shop_key        TEXT NOT NULL DEFAULT '',   -- mã người dùng Shopee đọc từ cookie lúc đăng (khai với máy chủ)
    shop_ok         TEXT NOT NULL DEFAULT '',   -- lần cuối máy chủ cho đăng shop có mã shop_key, '' = chưa
    created_at      TEXT NOT NULL,
    last_opened_at  TEXT NOT NULL DEFAULT '',
    check_ok        INTEGER,            -- NULL: chưa kiểm tra, 1: sống, 0: lỗi
    check_ip        TEXT NOT NULL DEFAULT '',
    check_country   TEXT NOT NULL DEFAULT '',
    check_latency   INTEGER NOT NULL DEFAULT 0,
    check_error     TEXT NOT NULL DEFAULT '',
    check_at        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS products (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    description   TEXT NOT NULL DEFAULT '',
    ingredients   TEXT NOT NULL DEFAULT '',
    pack_spec     TEXT NOT NULL DEFAULT '',
    image_folder  TEXT NOT NULL DEFAULT '',
    weight_text   TEXT NOT NULL DEFAULT '',
    size_text     TEXT NOT NULL DEFAULT '',
    price         INTEGER,
    stock         INTEGER,
    sku           TEXT NOT NULL DEFAULT '',
    cover_folder  TEXT NOT NULL DEFAULT '',
    brand         TEXT NOT NULL DEFAULT '',
    origin        TEXT NOT NULL DEFAULT '',
    shelf_life    TEXT NOT NULL DEFAULT '',
    maker_name    TEXT NOT NULL DEFAULT '',
    maker_address TEXT NOT NULL DEFAULT '',
    cert_number   TEXT NOT NULL DEFAULT '',
    cert_files    TEXT NOT NULL DEFAULT '',
    video_folder  TEXT NOT NULL DEFAULT '',
    product_line  TEXT NOT NULL DEFAULT '',
    category      TEXT NOT NULL DEFAULT '',
    remote_id     TEXT NOT NULL DEFAULT '',   -- mã trong Kho sản phẩm dùng chung, '' = tự nhập
    remote_data   TEXT NOT NULL DEFAULT '',   -- dữ liệu riêng của kho (JSON)
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS post_jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id    INTEGER NOT NULL,
    profile_id    INTEGER NOT NULL,
    product_name  TEXT NOT NULL DEFAULT '',
    profile_name  TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL,
    message       TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    scheduled_at  TEXT NOT NULL DEFAULT '',   -- giờ dự kiến chạy (đăng theo nhịp), '' = chạy ngay
    started_at    TEXT NOT NULL DEFAULT '',   -- giờ bắt đầu chạy thật ('' = chưa chạy)
    options       TEXT NOT NULL DEFAULT '',   -- tùy chọn đăng (JSON) để chạy lượt theo lịch sau này
    batch         TEXT NOT NULL DEFAULT ''    -- mã đợt đăng (mỗi lần bấm Bắt đầu đăng): báo Telegram khi cả đợt xong
);
CREATE INDEX IF NOT EXISTS idx_post_jobs_pp ON post_jobs(product_id, profile_id);
CREATE TABLE IF NOT EXISTS post_steps (
    job_id      INTEGER NOT NULL,
    key         TEXT NOT NULL,
    seq         INTEGER NOT NULL,
    title       TEXT NOT NULL,
    status      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    hint        TEXT NOT NULL DEFAULT '',
    screenshot  TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL,
    PRIMARY KEY (job_id, key)
);
-- Nhật ký: sản phẩm nào đã có trên shop nào (giữ lại cả khi xóa lịch sử lượt đăng)
CREATE TABLE IF NOT EXISTS shop_posts (
    product_id    INTEGER NOT NULL,
    profile_id    INTEGER NOT NULL,
    product_name  TEXT NOT NULL DEFAULT '',
    profile_name  TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL,       -- posted: app đã đăng | exists: shop có sẵn (kiểm tra theo tên)
    job_id        INTEGER,
    note          TEXT NOT NULL DEFAULT '',
    at            TEXT NOT NULL,
    PRIMARY KEY (product_id, profile_id)
);
-- Giờ bắt đầu các lượt đã chạy trên từng shop: tính hạn mức "tối đa N lượt / shop / ngày" của đăng theo nhịp
-- (giữ lại cả khi xóa lịch sử lượt đăng; lượt thấy shop có sẵn sản phẩm, không đăng, thì bỏ ra)
CREATE TABLE IF NOT EXISTS job_starts (
    job_id      INTEGER PRIMARY KEY,
    profile_id  INTEGER NOT NULL,
    at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_job_starts_profile ON job_starts(profile_id, at);
-- Sức khỏe shop: kết quả lần kiểm tra trên Shopee gần nhất của từng shop
CREATE TABLE IF NOT EXISTS shop_health (
    profile_id   INTEGER PRIMARY KEY,
    at           TEXT NOT NULL,
    logged_in    INTEGER,            -- 1 / 0 / NULL (không xác định)
    live         INTEGER,
    violation    INTEGER,
    reviewing    INTEGER,
    unpublished  INTEGER,
    penalty      INTEGER,            -- điểm Sao Quả Tạ
    detail       TEXT NOT NULL DEFAULT '',
    screenshot   TEXT NOT NULL DEFAULT '',
    debug_file   TEXT NOT NULL DEFAULT ''
);
-- Kết quả lượt đăng chờ gửi cho máy chủ (docs/API.md mục 9). Gửi xong thì xóa; mất mạng thì giữ lại gửi sau
CREATE TABLE IF NOT EXISTS post_reports (
    ref          TEXT PRIMARY KEY,   -- mã lượt + giờ chạy: mỗi lần chạy một dòng, gửi lại không bị đếm hai lần
    shop         TEXT NOT NULL DEFAULT '',
    product_remote TEXT NOT NULL DEFAULT '',
    name         TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL,      -- posted | exists | failed
    message      TEXT NOT NULL DEFAULT '',
    at           REAL NOT NULL       -- giờ Unix lúc có kết quả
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
    "post_default_price": "",
    "post_default_stock": "",
    "post_brand": "Trà Mộc Tâm",    # thương hiệu chọn trên Shopee, rỗng = không chọn
    "post_auto_save": "0",          # tự bấm nút lưu sau khi điền đủ
    "post_save_mode": "show",       # show: Lưu & Hiển thị | hide: Lưu & Ẩn
    "post_tabs_per_profile": "3",   # số tab đăng cùng lúc trên một profile
    "auto_check_update": "1",       # tự kiểm tra bản mới khi mở app
    "post_check_existing": "1",     # trước khi đăng: tìm tên trong danh sách sản phẩm của shop
    # Đăng theo nhịp: tối đa N lượt / shop / ngày, nghỉ ngẫu nhiên giữa 2 lượt, chỉ chạy trong khung giờ
    "post_pace": "1",
    "post_pace_per_day": "10",
    "post_pace_gap_min": "3",
    "post_pace_gap_max": "8",
    "post_pace_start": "08:00",
    "post_pace_end": "22:00",
    # Nội dung khác nhau giữa các shop: mẫu {a|b}, đảo dòng gạch đầu dòng, giá chênh ±% (0 = giữ nguyên)
    "post_var_spin": "1",
    "post_var_shuffle": "1",
    "post_var_price_pct": "0",
    "post_var_price_round": "1000",
    # Báo qua Telegram (Cài đặt → Telegram); token, proxy được mã hóa trước khi lưu
    "tg_enabled": "0",
    "tg_token": "",
    "tg_chat_id": "",
    "tg_proxy": "",
    "tg_on_batch": "1",
    "tg_on_problem": "1",
    "tg_on_health": "1",
    "tg_daily": "0",
    "tg_daily_time": "21:00",
    "tg_daily_last": "",
}

# Trạng thái lượt đăng
JOB_WAITING = "Chờ"
JOB_OPENING = "Đang mở profile"
JOB_FILLING = "Đang điền"
JOB_NEED_CATEGORY = "Chờ chọn ngành hàng"
JOB_FILLED = "Đã điền - chờ bấm Lưu"
JOB_SAVED = "Đã lưu"
JOB_EXISTS = "Đã có trên shop"
JOB_ERROR = "Lỗi"
JOB_CLOSED = "Đã đóng tab"
JOB_CANCELLED = "Đã hủy"
JOB_SCHEDULED = "Chờ đến giờ"   # đăng theo nhịp: chưa tới giờ chạy (vẫn giữ khi tắt / mở lại app)
SHOP_POSTED = "posted"
SHOP_EXISTS = "exists"
SHOP_STATUS_TEXT = {SHOP_POSTED: "Đã đăng", SHOP_EXISTS: "Có sẵn trên shop"}
# Trạng thái lượt -> kết quả gửi máy chủ (docs/API.md mục 9). Đóng tab, hủy: không gửi
LOG_FILE = "nhat_ky_dang.csv"
REPORT_STATUS = {JOB_SAVED: "posted", JOB_EXISTS: "exists", JOB_ERROR: "failed"}
JOB_ACTIVE = (JOB_WAITING, JOB_OPENING, JOB_FILLING, JOB_NEED_CATEGORY, JOB_FILLED)
JOB_UNFINISHED = JOB_ACTIVE + (JOB_SCHEDULED,)   # không xóa khi "Xóa lịch sử đã xong"

# Các bước của một lượt đăng (hiện trên màn hình Theo dõi đăng)
STEP_DEFS = [
    ("exists", "Kiểm tra shop đã có sản phẩm cùng tên chưa"),
    ("open", "Mở trang thêm sản phẩm"),
    ("login", "Kiểm tra đăng nhập Shopee"),
    ("form", "Tìm form thêm sản phẩm"),
    ("prepare", "Chuẩn bị 9 ảnh (cắt 1:1, khung, ≤2MB)"),
    ("images", "Tải 9 ảnh lên Shopee"),
    ("name", "Điền tên sản phẩm"),
    ("next", "Bấm Tiếp theo (sang bước 2)"),
    ("description", "Điền mô tả"),
    ("video", "Tải video (ngẫu nhiên 1 video)"),
    ("category", "Ngành hàng (app chọn theo sản phẩm / Shopee gợi ý / bạn chọn)"),
    ("brand", "Thương hiệu"),
    ("origin", "Xuất xứ"),
    ("shelf_life", "Hạn sử dụng"),
    ("maker_name", "Tên tổ chức chịu trách nhiệm sản xuất"),
    ("maker_address", "Địa chỉ tổ chức chịu trách nhiệm sản xuất"),
    ("certificate", "Chứng từ sản phẩm"),
    ("attributes", "Thuộc tính bắt buộc (bạn điền)"),
    ("price", "Điền giá"),
    ("stock", "Điền kho hàng"),
    ("weight", "Điền cân nặng"),
    ("dimensions", "Điền kích thước"),
    ("sku", "Điền SKU"),
    ("save", "Lưu sản phẩm"),
]
STEP_PENDING = "Chưa làm"
STEP_RUNNING = "Đang làm"
STEP_OK = "Xong"
STEP_WARN = "Cần kiểm tra"
STEP_ERROR = "Lỗi"
STEP_WAIT = "Chờ bạn"
STEP_SKIP = "Bỏ qua"
STEP_PROBLEMS = (STEP_WARN, STEP_ERROR)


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
    frame_path: str = ""   # khung ảnh của shop (PNG trong suốt), đường dẫn trong data/ hoặc tuyệt đối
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
        self.locked_settings: frozenset[str] = frozenset()     # mục người bán bắt buộc (remote_config.py)
        self.report_posts = False       # có tài khoản phần mềm: giữ kết quả lượt đăng để gửi máy chủ
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Thêm cột mới vào database tạo từ bản cũ."""
        for table, column, ddl in (
            ("products", "cover_folder", "TEXT NOT NULL DEFAULT ''"),
            ("products", "brand", "TEXT NOT NULL DEFAULT ''"),
            ("products", "origin", "TEXT NOT NULL DEFAULT ''"),
            ("products", "shelf_life", "TEXT NOT NULL DEFAULT ''"),
            ("products", "maker_name", "TEXT NOT NULL DEFAULT ''"),
            ("products", "maker_address", "TEXT NOT NULL DEFAULT ''"),
            ("products", "cert_number", "TEXT NOT NULL DEFAULT ''"),
            ("products", "cert_files", "TEXT NOT NULL DEFAULT ''"),
            ("products", "video_folder", "TEXT NOT NULL DEFAULT ''"),
            ("products", "product_line", "TEXT NOT NULL DEFAULT ''"),
            ("products", "category", "TEXT NOT NULL DEFAULT ''"),
            ("products", "remote_id", "TEXT NOT NULL DEFAULT ''"),
            ("products", "remote_data", "TEXT NOT NULL DEFAULT ''"),
            ("profiles", "frame_path", "TEXT NOT NULL DEFAULT ''"),
            ("profiles", "shop_key", "TEXT NOT NULL DEFAULT ''"),
            ("profiles", "shop_ok", "TEXT NOT NULL DEFAULT ''"),
            ("post_jobs", "scheduled_at", "TEXT NOT NULL DEFAULT ''"),
            ("post_jobs", "started_at", "TEXT NOT NULL DEFAULT ''"),
            ("post_jobs", "options", "TEXT NOT NULL DEFAULT ''"),
            ("post_jobs", "batch", "TEXT NOT NULL DEFAULT ''"),
        ):
            cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        # Lượt đăng của bản cũ: coi như bắt đầu chạy lúc tạo (để tính hạn mức mỗi ngày)
        self.conn.execute("UPDATE post_jobs SET started_at=created_at WHERE started_at='' AND scheduled_at='' "
                          "AND status<>?", (JOB_SCHEDULED,))
        self.conn.execute("INSERT OR IGNORE INTO job_starts (job_id, profile_id, at) SELECT id, profile_id, started_at "
                          "FROM post_jobs WHERE started_at<>'' AND status<>?", (JOB_EXISTS,))
        # Bản cũ chỉ nhớ trong lịch sử lượt đăng: chép các lượt "Đã lưu" sang nhật ký theo shop (1 lần)
        if not self.conn.execute("SELECT 1 FROM settings WHERE key='shop_posts_migrated'").fetchone():
            self.conn.execute(
                "INSERT OR IGNORE INTO shop_posts (product_id, profile_id, product_name, profile_name, status, "
                "job_id, at) SELECT product_id, profile_id, product_name, profile_name, 'posted', MAX(id), "
                "MAX(updated_at) FROM post_jobs WHERE status=? GROUP BY product_id, profile_id", (JOB_SAVED,))
            self.conn.execute("INSERT INTO settings(key, value) VALUES('shop_posts_migrated', '1')")
        # Sản phẩm cũ chưa có Dòng sản phẩm: đoán theo tên (Trà / Cà phê / Ngũ cốc / Khác)
        from .products import guess_product_line

        rows = self.conn.execute("SELECT id, name FROM products WHERE product_line=''").fetchall()
        for row in rows:
            self.conn.execute("UPDATE products SET product_line=? WHERE id=?",
                              (guess_product_line(row["name"]), row["id"]))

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
            frame_path=row["frame_path"],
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
            note=profile.note, frame_path=profile.frame_path, created_at=now_text(),
            **self._proxy_columns(profile.proxy),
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
            note=profile.note, frame_path=profile.frame_path, **self._proxy_columns(profile.proxy),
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

    # ---------------- sản phẩm ----------------
    _PRODUCT_COLS = ("name", "description", "ingredients", "pack_spec", "image_folder",
                     "weight_text", "size_text", "price", "stock", "sku", "cover_folder",
                     "brand", "origin", "shelf_life", "maker_name", "maker_address", "cert_number", "cert_files", "video_folder",
                     "product_line", "category", "remote_id", "remote_data")

    def _row_to_product(self, row: sqlite3.Row):
        from .products import Product

        return Product(id=row["id"], created_at=row["created_at"],
                       **{c: row[c] for c in self._PRODUCT_COLS})

    def list_products(self):
        with self._lock:
            rows = self.conn.execute("SELECT * FROM products ORDER BY id").fetchall()
        return [self._row_to_product(r) for r in rows]

    def get_product(self, product_id: int):
        with self._lock:
            row = self.conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
        return self._row_to_product(row) if row else None

    def add_product(self, product):
        values = {c: getattr(product, c) for c in self._PRODUCT_COLS}
        values["created_at"] = now_text()
        with self._lock:
            cur = self.conn.execute(
                f"INSERT INTO products ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                tuple(values.values()),
            )
            self.conn.commit()
            new_id = cur.lastrowid
        return self.get_product(new_id)

    def update_product(self, product):
        values = {c: getattr(product, c) for c in self._PRODUCT_COLS}
        with self._lock:
            self.conn.execute(
                f"UPDATE products SET {', '.join(f'{k}=?' for k in values)} WHERE id=?",
                (*values.values(), product.id),
            )
            self.conn.commit()
        return self.get_product(product.id)

    def delete_product(self, product_id: int) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM products WHERE id=?", (product_id,))
            self.conn.commit()

    # ---------------- lượt đăng ----------------
    def create_job(self, product_id: int, profile_id: int, product_name: str, profile_name: str,
                   scheduled_at: str = "", options: str = "", message: str = "", batch: str = "") -> int:
        """Tạo lượt đăng. Có scheduled_at: lượt "Chờ đến giờ", chưa chạy."""
        t = now_text()
        status = JOB_SCHEDULED if scheduled_at else JOB_WAITING
        with self._lock:
            cur = self.conn.execute(
                "INSERT INTO post_jobs (product_id, profile_id, product_name, profile_name, status, "
                "message, created_at, updated_at, scheduled_at, started_at, options, batch) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (product_id, profile_id, product_name, profile_name, status, message, t, t, scheduled_at,
                 "" if scheduled_at else t, options, batch),
            )
            if not scheduled_at:
                self.conn.execute("INSERT OR REPLACE INTO job_starts (job_id, profile_id, at) VALUES (?, ?, ?)",
                                  (cur.lastrowid, profile_id, t))
            self.conn.commit()
            return cur.lastrowid

    # ---------------- đăng theo nhịp ----------------
    def due_scheduled_jobs(self, now: str) -> list[sqlite3.Row]:
        """Lượt "Chờ đến giờ" đã tới giờ chạy, sớm nhất trước."""
        with self._lock:
            return self.conn.execute(
                "SELECT * FROM post_jobs WHERE status=? AND scheduled_at<=? ORDER BY scheduled_at, id",
                (JOB_SCHEDULED, now)).fetchall()

    def scheduled_jobs(self, profile_id: int | None = None) -> list[sqlite3.Row]:
        sql = "SELECT * FROM post_jobs WHERE status=?"
        args: tuple = (JOB_SCHEDULED,)
        if profile_id is not None:
            sql += " AND profile_id=?"
            args += (profile_id,)
        with self._lock:
            return self.conn.execute(sql + " ORDER BY scheduled_at, id", args).fetchall()

    def scheduled_pairs(self) -> set[tuple[int, int]]:
        """(sản phẩm, profile) đang có lượt "Chờ đến giờ"."""
        return {(r["product_id"], r["profile_id"]) for r in self.scheduled_jobs()}

    def reschedule_job(self, job_id: int, scheduled_at: str, message: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE post_jobs SET scheduled_at=?, message=?, updated_at=? WHERE id=? AND status=?",
                              (scheduled_at, message, now_text(), job_id, JOB_SCHEDULED))
            self.conn.commit()

    def set_job_product_name(self, job_id: int, name: str) -> None:
        """Nội dung kho đổi sau khi xếp lịch: ghi lại đúng tên sắp đăng."""
        with self._lock:
            self.conn.execute("UPDATE post_jobs SET product_name=? WHERE id=?", (name, job_id))
            self.conn.commit()

    def batch_jobs(self, batch: str) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute("SELECT * FROM post_jobs WHERE batch=? ORDER BY id", (batch,)).fetchall()

    def day_counts(self, day: str) -> dict[int, tuple[int, int]]:
        """Theo shop: (số lượt đã lưu, số lượt lỗi) cập nhật trong ngày ``day`` (YYYY-MM-DD)."""
        with self._lock:
            rows = self.conn.execute(
                "SELECT profile_id, SUM(status=?), SUM(status=?) FROM post_jobs WHERE substr(updated_at,1,10)=? "
                "GROUP BY profile_id", (JOB_SAVED, JOB_ERROR, day)).fetchall()
        return {r[0]: (r[1] or 0, r[2] or 0) for r in rows}

    # ---------------- sức khỏe shop ----------------
    def save_health(self, profile_id: int, scan) -> None:
        """Lưu kết quả health.HealthScan của shop (ghi đè lần trước)."""
        c = scan.counts or {}
        logged = None if scan.logged_in is None else int(bool(scan.logged_in))
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO shop_health (profile_id, at, logged_in, live, violation, reviewing, "
                "unpublished, penalty, detail, screenshot, debug_file) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (profile_id, scan.at or now_text(), logged, c.get("live"), c.get("violation"), c.get("reviewing"),
                 c.get("unpublished"), scan.penalty, scan.detail, scan.screenshot, scan.debug_file))
            self.conn.commit()

    def health_rows(self) -> dict[int, dict]:
        with self._lock:
            return {r["profile_id"]: dict(r) for r in self.conn.execute("SELECT * FROM shop_health").fetchall()}

    def shop_activity(self, since: str) -> dict[int, dict]:
        """Theo shop: số lượt lưu / lỗi từ ``since``, lần lưu gần nhất, lỗi đăng nhập gần nhất, số lượt chờ."""
        out: dict[int, dict] = {}
        with self._lock:
            for r in self.conn.execute(
                    "SELECT profile_id, SUM(status=? AND updated_at>=?) AS saved, SUM(status=? AND updated_at>=?) "
                    "AS errors, MAX(CASE WHEN status=? THEN updated_at END) AS last_saved, SUM(status=?) AS sched "
                    "FROM post_jobs GROUP BY profile_id",
                    (JOB_SAVED, since, JOB_ERROR, since, JOB_SAVED, JOB_SCHEDULED)).fetchall():
                out[r["profile_id"]] = {"saved_24h": r["saved"] or 0, "errors_24h": r["errors"] or 0,
                                        "last_saved": r["last_saved"] or "", "scheduled": r["sched"] or 0,
                                        "last_login_error": ""}
            # shop_posts giữ lần lưu kể cả khi đã xóa lịch sử lượt đăng
            for r in self.conn.execute("SELECT profile_id, MAX(at) AS at FROM shop_posts WHERE status='posted' "
                                       "GROUP BY profile_id").fetchall():
                d = out.setdefault(r["profile_id"], {"saved_24h": 0, "errors_24h": 0, "last_saved": "",
                                                     "scheduled": 0, "last_login_error": ""})
                d["last_saved"] = max(d["last_saved"], r["at"] or "")
            for r in self.conn.execute(
                    "SELECT j.profile_id, MAX(s.updated_at) AS at FROM post_steps s JOIN post_jobs j ON j.id=s.job_id "
                    "WHERE s.key='login' AND s.status=? GROUP BY j.profile_id", (STEP_ERROR,)).fetchall():
                if r["profile_id"] in out:
                    out[r["profile_id"]]["last_login_error"] = r["at"] or ""
        return out

    def set_job_schedule(self, job_id: int, scheduled_at: str, options: str, message: str) -> None:
        with self._lock:
            self.conn.execute("UPDATE post_jobs SET scheduled_at=?, options=?, message=?, updated_at=? "
                              "WHERE id=? AND status=?", (scheduled_at, options, message, now_text(), job_id,
                                                          JOB_SCHEDULED))
            self.conn.commit()

    def mark_started(self, job_id: int, message: str = "") -> None:
        """Lượt theo lịch bắt đầu chạy."""
        t = now_text()
        with self._lock:
            self.conn.execute("UPDATE post_jobs SET status=?, message=?, started_at=?, updated_at=? WHERE id=?",
                              (JOB_WAITING, message, t, t, job_id))
            self.conn.execute("INSERT OR REPLACE INTO job_starts (job_id, profile_id, at) "
                              "SELECT id, profile_id, ? FROM post_jobs WHERE id=?", (t, job_id))
            self.conn.commit()

    def started_times(self, profile_id: int, since: str = "") -> list[str]:
        """Giờ bắt đầu các lượt đã chạy trên shop (không tính lượt thấy shop có sẵn, không đăng)."""
        with self._lock:
            rows = self.conn.execute("SELECT at FROM job_starts WHERE profile_id=? AND at>=? ORDER BY at",
                                     (profile_id, since)).fetchall()
        return [r[0] for r in rows]

    def update_job(self, job_id: int, status: str, message: str = "") -> None:
        with self._lock:
            self.conn.execute("UPDATE post_jobs SET status=?, message=?, updated_at=? WHERE id=?",
                              (status, message, now_text(), job_id))
            if status == JOB_EXISTS:   # shop có sẵn, không đăng: không tính vào hạn mức mỗi ngày
                self.conn.execute("DELETE FROM job_starts WHERE job_id=?", (job_id,))
            self.conn.commit()
        if status in (JOB_SAVED, JOB_EXISTS):
            row = self.get_job(job_id)
            if row is not None:
                self.record_shop_post(row["product_id"], row["profile_id"], row["product_name"],
                                      row["profile_name"], SHOP_POSTED if status == JOB_SAVED else SHOP_EXISTS,
                                      job_id, message)
        if self.report_posts and status in REPORT_STATUS:
            self.queue_post_report(job_id, REPORT_STATUS[status], message)

    # ---------------- báo lượt đăng cho máy chủ, shop đã khai ----------------
    def queue_post_report(self, job_id: int, status: str, message: str = "") -> None:
        with self._lock:
            row = self.conn.execute(
                "SELECT j.id, j.product_name, j.started_at, j.created_at, p.remote_id, f.shop_key FROM post_jobs j "
                "LEFT JOIN products p ON p.id=j.product_id LEFT JOIN profiles f ON f.id=j.profile_id WHERE j.id=?",
                (job_id,)).fetchone()
            if row is None:
                return
            # Mỗi lần chạy (kể cả Đăng lại) một mã riêng; cùng một lần chạy thì kết quả đầu tiên được giữ
            run = "".join(ch for ch in (row["started_at"] or row["created_at"]) if ch.isdigit())
            self.conn.execute(
                "INSERT OR IGNORE INTO post_reports (ref, shop, product_remote, name, status, message, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (f"{job_id}.{run}", row["shop_key"] or "", row["remote_id"] or "", row["product_name"] or "",
                 status, message[:300], time.time()))
            self.conn.commit()

    def pending_post_reports(self, limit: int = 50) -> list[sqlite3.Row]:
        with self._lock:
            # Máy chủ chỉ nhận lượt trong 30 ngày
            self.conn.execute("DELETE FROM post_reports WHERE at<?", (time.time() - 29 * 86400,))
            return self.conn.execute("SELECT * FROM post_reports ORDER BY at LIMIT ?", (limit,)).fetchall()

    def drop_post_reports(self, refs: list[str]) -> None:
        with self._lock:
            self.conn.executemany("DELETE FROM post_reports WHERE ref=?", [(r,) for r in refs])
            self.conn.commit()

    def drop_all_post_reports(self) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM post_reports")
            self.conn.commit()

    def reset_shop_marks(self) -> None:
        """Bỏ dấu "máy chủ đã cho đăng" của mọi shop (đổi tài khoản phần mềm)."""
        with self._lock:
            self.conn.execute("UPDATE profiles SET shop_ok=''")
            self.conn.commit()

    def set_profile_shop(self, profile_id: int, key: str, ok: bool) -> None:
        """Mã shop Shopee của profile; ok = máy chủ vừa cho đăng shop này."""
        with self._lock:
            self.conn.execute("UPDATE profiles SET shop_key=?, shop_ok=? WHERE id=?",
                              (key, now_text() if ok else "", profile_id))
            self.conn.commit()

    def profile_shop(self, profile_id: int) -> tuple[str, str]:
        """(mã shop, lần cuối máy chủ cho đăng)."""
        with self._lock:
            row = self.conn.execute("SELECT shop_key, shop_ok FROM profiles WHERE id=?", (profile_id,)).fetchone()
        return (row["shop_key"], row["shop_ok"]) if row else ("", "")

    def any_allowed_shop(self) -> str:
        """Mã một shop máy chủ đã cho đăng gần nhất, '' = chưa có (dùng khi xem thử ảnh kho)."""
        with self._lock:
            row = self.conn.execute("SELECT shop_key FROM profiles WHERE shop_key<>'' AND shop_ok<>'' "
                                    "ORDER BY shop_ok DESC LIMIT 1").fetchone()
        return row["shop_key"] if row else ""

    def merge_remote_posts(self, items: list[dict]) -> int:
        """Lượt đăng từ máy khác cùng tài khoản: đánh dấu sản phẩm kho đã có trên shop (theo mã shop). Trả về số dòng mới."""
        with self._lock:
            profiles: dict[str, list[sqlite3.Row]] = {}
            for r in self.conn.execute("SELECT id, name, shop_key FROM profiles WHERE shop_key<>''"):
                profiles.setdefault(r["shop_key"], []).append(r)
            products = {r["remote_id"]: r for r in self.conn.execute("SELECT id, name, remote_id FROM products "
                                                                         "WHERE remote_id<>''")}
            have = {(r[0], r[1]) for r in self.conn.execute("SELECT product_id, profile_id FROM shop_posts")}
        added = 0
        for item in items:
            product = products.get(str(item.get("product_id") or ""))
            status = SHOP_POSTED if item.get("status") == "posted" else SHOP_EXISTS
            for profile in profiles.get(str(item.get("shop") or ""), []) if product else []:
                if (product["id"], profile["id"]) in have:
                    continue
                have.add((product["id"], profile["id"]))
                self.record_shop_post(product["id"], profile["id"], str(item.get("name") or product["name"]),
                                      profile["name"], status, None, "Đăng từ máy khác cùng tài khoản")
                added += 1
        return added

    # ---------------- nhật ký sản phẩm trên từng shop ----------------
    def log_path(self) -> Path | None:
        if self.path in ("", ":memory:"):
            return None
        return Path(self.path).parent / LOG_FILE

    def record_shop_post(self, product_id: int, profile_id: int, product_name: str, profile_name: str,
                         status: str, job_id: int | None = None, note: str = "") -> None:
        """Ghi nhận sản phẩm đã có trên shop (vào database và file nhật ký CSV)."""
        t = now_text()
        with self._lock:
            self.conn.execute(
                "INSERT INTO shop_posts (product_id, profile_id, product_name, profile_name, status, job_id, note, at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(product_id, profile_id) DO UPDATE SET "
                "product_name=excluded.product_name, profile_name=excluded.profile_name, status=excluded.status, "
                "job_id=excluded.job_id, note=excluded.note, at=excluded.at",
                (product_id, profile_id, product_name, profile_name, status, job_id, note[:300], t))
            self.conn.commit()
        self._append_log(t, profile_name, product_name, SHOP_STATUS_TEXT.get(status, status), job_id, note)

    def _append_log(self, at: str, shop: str, product: str, status: str, job_id, note: str) -> None:
        path = self.log_path()
        if path is None:
            return
        import csv

        try:
            new = not path.exists()
            with path.open("a", newline="", encoding="utf-8-sig" if new else "utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["Thời gian", "Shop", "Sản phẩm", "Trạng thái", "Mã lượt", "Ghi chú"])
                w.writerow([at, shop, product, status, job_id or "", note])
        except OSError:
            pass

    def shop_posts(self) -> dict[tuple[int, int], sqlite3.Row]:
        """(sản phẩm, profile) -> dòng nhật ký."""
        with self._lock:
            rows = self.conn.execute("SELECT * FROM shop_posts").fetchall()
        return {(r["product_id"], r["profile_id"]): r for r in rows}

    def remove_shop_post(self, product_id: int, profile_id: int) -> None:
        """Bỏ ghi nhận (vd đã xóa sản phẩm trên Shopee, muốn đăng lại)."""
        with self._lock:
            row = self.conn.execute("SELECT * FROM shop_posts WHERE product_id=? AND profile_id=?",
                                    (product_id, profile_id)).fetchone()
            self.conn.execute("DELETE FROM shop_posts WHERE product_id=? AND profile_id=?", (product_id, profile_id))
            self.conn.commit()
        if row is not None:
            self._append_log(now_text(), row["profile_name"], row["product_name"], "Bỏ đánh dấu (coi như chưa đăng)",
                             row["job_id"], "")

    # ---------------- các bước của lượt đăng ----------------
    def init_steps(self, job_id: int) -> None:
        t = now_text()
        with self._lock:
            self.conn.executemany(
                "INSERT OR IGNORE INTO post_steps (job_id, key, seq, title, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                [(job_id, key, i, title, STEP_PENDING, t) for i, (key, title) in enumerate(STEP_DEFS)],
            )
            self.conn.commit()

    def set_step(self, job_id: int, key: str, status: str, detail: str = "", hint: str = "",
                 screenshot: str = "") -> None:
        titles = dict(STEP_DEFS)
        seq = [k for k, _ in STEP_DEFS].index(key) if key in titles else 99
        with self._lock:
            self.conn.execute(
                "INSERT INTO post_steps (job_id, key, seq, title, status, detail, hint, screenshot, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(job_id, key) DO UPDATE SET status=excluded.status, "
                "detail=excluded.detail, hint=excluded.hint, "
                "screenshot=CASE WHEN excluded.screenshot<>'' THEN excluded.screenshot ELSE post_steps.screenshot END, "
                "updated_at=excluded.updated_at",
                (job_id, key, seq, titles.get(key, key), status, detail, hint, screenshot, now_text()),
            )
            self.conn.commit()

    def list_steps(self, job_id: int) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute("SELECT * FROM post_steps WHERE job_id=? ORDER BY seq", (job_id,)).fetchall()

    def problem_counts(self) -> dict[int, int]:
        """job_id -> số bước đang lỗi / cần kiểm tra."""
        with self._lock:
            rows = self.conn.execute(
                f"SELECT job_id, COUNT(*) FROM post_steps WHERE status IN ({', '.join('?' * len(STEP_PROBLEMS))}) "
                "GROUP BY job_id", STEP_PROBLEMS,
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    def list_jobs(self, limit: int = 1000) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute("SELECT * FROM post_jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def get_job(self, job_id: int) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute("SELECT * FROM post_jobs WHERE id=?", (job_id,)).fetchone()

    def saved_pairs(self) -> set[tuple[int, int]]:
        """Các cặp (sản phẩm, profile) đã có trên shop: app đã đăng, hoặc kiểm tra thấy shop có sẵn."""
        with self._lock:
            rows = self.conn.execute("SELECT product_id, profile_id FROM shop_posts").fetchall()
        return {(r[0], r[1]) for r in rows}

    def interrupt_active_jobs(self) -> None:
        """Khi mở lại app: lượt đăng dở dang lần trước không còn chạy nữa."""
        with self._lock:
            self.conn.execute(
                f"UPDATE post_steps SET status=?, detail='App đã tắt' WHERE status IN (?, ?, ?) AND job_id IN "
                f"(SELECT id FROM post_jobs WHERE status IN ({', '.join('?' * len(JOB_ACTIVE))}))",
                (STEP_SKIP, STEP_RUNNING, STEP_WAIT, STEP_PENDING, *JOB_ACTIVE),
            )
            self.conn.execute(
                f"UPDATE post_jobs SET status=?, message='App đã tắt khi đang đăng', updated_at=? "
                f"WHERE status IN ({', '.join('?' * len(JOB_ACTIVE))})",
                (JOB_CANCELLED, now_text(), *JOB_ACTIVE),
            )
            self.conn.commit()

    def clear_finished_jobs(self) -> list[str]:
        """Xóa lượt đã xong (giữ lượt đang chạy / chờ đến giờ). Trả về ảnh chụp của các lượt đó để xóa file.

        Giờ bắt đầu các lượt (bảng job_starts, để tính hạn mức mỗi ngày) vẫn giữ, chỉ bỏ phần cũ hơn 30 ngày.
        """
        from datetime import timedelta

        old = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
        keep = JOB_UNFINISHED
        marks = ", ".join("?" * len(keep))
        with self._lock:
            shots = [r[0] for r in self.conn.execute(
                f"SELECT screenshot FROM post_steps WHERE screenshot<>'' AND job_id IN "
                f"(SELECT id FROM post_jobs WHERE status NOT IN ({marks}))", keep).fetchall()]
            self.conn.execute(
                f"DELETE FROM post_steps WHERE job_id IN (SELECT id FROM post_jobs WHERE status NOT IN ({marks}))",
                keep)
            self.conn.execute(f"DELETE FROM post_jobs WHERE status NOT IN ({marks})", keep)
            self.conn.execute("DELETE FROM job_starts WHERE at<?", (old,))
            self.conn.commit()
        return shots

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
        if key in self.locked_settings:
            return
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
