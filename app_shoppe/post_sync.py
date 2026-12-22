"""Shop và lượt đăng với máy chủ (docs/API.md mục 8, 9). Không phụ thuộc giao diện, chạy ở luồng nền.

- Trước mỗi lượt đăng: khai shop sắp đăng. Máy chủ giữ số shop của gói, tính chung mọi máy của tài khoản.
- Sau mỗi lượt: giữ kết quả trong bảng post_reports, gửi khi có mạng.
- Đọc lượt đăng của máy khác cùng tài khoản để đánh dấu sản phẩm đã có trên shop.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta

from .account import ApiClient, ApiError

log = logging.getLogger(__name__)

# Cookie Shopee giữ mã người dùng của tài khoản đang đăng nhập (giá trị "-" khi chưa đăng nhập)
SHOP_COOKIES = ("SPC_U", "SPC_SC_UD")
SHOP_COOKIE_URLS = ["https://shopee.vn", "https://banhang.shopee.vn"]
SINCE_KEY = "posts_since"
OWNER_KEY = "posts_owner"       # tài khoản của mốc đọc lượt đăng, dấu shop và kết quả chưa gửi
SHOP_CACHE = timedelta(hours=1)  # shop máy chủ vừa cho đăng: trong khoảng này không hỏi lại
# Máy chủ chưa lên bản có API này (404): thôi gọi một lúc. Máy chủ cũ đếm 404 là gọi sai, gọi mãi sẽ bị tự chặn IP
MISSING_KEY = "posts_api_missing"
MISSING_FOR = 6 * 3600
MISSING_CODES = {"NOT_FOUND", "HTTP_404", "HTTP_405"}
# Máy chủ chưa có API này (bản cũ) hoặc người bán đang tắt nó: không chặn khách
SKIP_CODES = {"NOT_FOUND", "API_DISABLED", "HTTP_404", "HTTP_405"}

_sync_lock = threading.Lock()


def shop_key_from_cookies(cookies: list[dict]) -> str:
    """Mã người dùng Shopee trong danh sách cookie của profile; '' = chưa đăng nhập hoặc không đọc được."""
    found = {c.get("name"): str(c.get("value") or "") for c in cookies if isinstance(c, dict)}
    for name in SHOP_COOKIES:
        value = found.get(name, "").strip()
        if re.fullmatch(r"\d{1,20}", value) and value != "0":
            return value
    return ""


def _server_missing(db) -> bool:
    try:
        return time.time() < float(db.get_setting(MISSING_KEY) or 0)
    except ValueError:
        return False


def _note_error(db, exc: ApiError) -> None:
    if exc.code in MISSING_CODES:
        db.set_setting(MISSING_KEY, str(time.time() + MISSING_FOR))


def use_account(db, account_id: str) -> None:
    """Gọi khi vào tài khoản. Máy chuyển sang tài khoản khác thì bỏ dữ liệu của tài khoản trước:
    mốc đọc lượt đăng (không thì bỏ sót lượt của tài khoản mới), dấu shop đã được cho đăng
    (không thì dùng nhầm khi mất mạng), kết quả chưa gửi (không gửi được bằng phiên của người khác)."""
    old = db.get_setting(OWNER_KEY)
    if old == account_id:
        return
    if old:
        dropped = len(db.pending_post_reports(10_000))
        db.drop_all_post_reports()
        db.reset_shop_marks()
        db.set_setting(SINCE_KEY, "0")
        log.info("Đổi tài khoản phần mềm: bỏ %d kết quả lượt đăng chưa gửi của tài khoản trước", dropped)
    db.set_setting(OWNER_KEY, account_id)


def _fresh(ok_at: str) -> bool:
    try:
        return datetime.now() - datetime.strptime(ok_at, "%Y-%m-%d %H:%M:%S") < SHOP_CACHE
    except ValueError:
        return False


def check_shop(client: ApiClient, db, profile_id: int, profile_name: str, key: str) -> str:
    """Khai shop với máy chủ. Trả về lý do không được đăng, '' = được."""
    if not key:
        return ""       # chưa đăng nhập Shopee: bước kiểm tra đăng nhập phía sau sẽ báo
    known, ok_at = db.profile_shop(profile_id)
    if known == key and _fresh(ok_at):
        return ""       # vừa được cho đăng: đăng nhiều lượt liền nhau không phải hỏi lại mỗi lượt
    if _server_missing(db):
        return ""
    try:
        client.register_shop(key, profile_name)
    except ApiError as exc:
        _note_error(db, exc)
        if exc.code == "SHOP_LIMIT":
            db.set_profile_shop(profile_id, key, ok=False)
            return str(exc)
        if exc.code in SKIP_CODES:
            return ""
        if exc.temporary:
            # Mất mạng: shop đã được cho đăng trước đây thì đăng tiếp, shop chưa khai lần nào thì chờ có mạng
            known, ok_at = db.profile_shop(profile_id)
            if known == key and ok_at:
                return ""
            return ("Chưa kiểm tra được shop này với máy chủ (" + str(exc).rstrip(".") + "). "
                    "Shop đăng lần đầu cần có mạng. Kết nối mạng rồi bấm Đăng lại.")
        return str(exc)
    db.set_profile_shop(profile_id, key, ok=True)
    return ""


def send_reports(client: ApiClient, db) -> int:
    """Gửi các kết quả lượt đăng còn giữ. Trả về số lượt đã gửi; mất mạng thì để lần sau."""
    sent = 0
    while not _server_missing(db):
        rows = db.pending_post_reports(50)
        if not rows:
            return sent
        now = time.time()
        posts = [{"ref": r["ref"], "shop": r["shop"], "product_id": r["product_remote"] or None, "name": r["name"],
                  "status": r["status"], "message": r["message"], "ago": max(0, min(2592000, int(now - r["at"])))}
                 for r in rows]
        try:
            client.report_posts(posts)
        except ApiError as exc:
            _note_error(db, exc)
            if exc.temporary or exc.code in SKIP_CODES:
                return sent         # thử lại lần sau
            if exc.code != "INVALID_INPUT":
                raise
            log.warning("Máy chủ không nhận %d kết quả lượt đăng: %s", len(rows), exc)
        db.drop_post_reports([r["ref"] for r in rows])
        sent += len(rows)
    return sent


def pull_posts(client: ApiClient, db) -> int:
    """Đọc lượt đăng của mọi máy trong tài khoản, đánh dấu vào nhật ký theo shop. Trả về số dòng mới."""
    try:
        since = int(db.get_setting(SINCE_KEY) or 0)
    except ValueError:
        since = 0
    added = 0
    for _ in range(20 if not _server_missing(db) else 0):     # tối đa 10.000 lượt mỗi lần
        try:
            items, since_new, more = client.posts_since(since)
        except ApiError as exc:
            _note_error(db, exc)
            if exc.temporary or exc.code in SKIP_CODES:
                return added
            raise
        added += db.merge_remote_posts(items)
        if since_new != since:
            since = since_new
            db.set_setting(SINCE_KEY, str(since))
        if not more:
            break
    return added


def sync(client: ApiClient, db) -> int:
    """Gửi kết quả còn giữ rồi đọc lượt đăng của máy khác. Chỉ một lượt đồng bộ chạy một lúc."""
    if not _sync_lock.acquire(blocking=False):
        return 0
    try:
        send_reports(client, db)
        return pull_posts(client, db)
    finally:
        _sync_lock.release()
