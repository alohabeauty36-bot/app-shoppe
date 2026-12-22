"""Tài khoản người dùng phần mềm: gọi API đăng nhập, gói Thường / VIP, nhớ phiên đăng nhập.

Không phụ thuộc giao diện. Các API xem docs/API.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
import platform
import sys
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

from . import __version__, secret
from .device_key import DeviceKey

log = logging.getLogger(__name__)

PLAN_STANDARD = "standard"
PLAN_VIP = "vip"
PLAN_ADMIN = "admin"      # chủ phần mềm: dùng mọi chức năng, không giới hạn
FULL_PLANS = {PLAN_VIP, PLAN_ADMIN}
PLAN_NAMES = {PLAN_STANDARD: "Thường", PLAN_VIP: "VIP", PLAN_ADMIN: "Quản trị"}
TIMEOUT = (8, 25)
SESSION_KEY = "account_session"
USERNAME_KEY = "account_username"
DEFAULT_OFFLINE_HOURS = 24
CLOCK_SLACK = timedelta(minutes=10)

# Mã lỗi làm mất quyền dùng app (khác với lỗi mạng / lỗi máy chủ tạm thời)
BLOCKING_CODES = {"TOKEN_INVALID", "ACCOUNT_LOCKED", "ACCOUNT_EXPIRED", "DEVICE_LIMIT", "APP_OUTDATED",
                  "INVALID_CREDENTIALS", "SIGNATURE_INVALID"}
# Không gọi được nhưng không phải mất quyền: dùng tạm như khi mất mạng
TEMPORARY_CODES = {"IP_BLOCKED", "CLOCK_SKEW", "REQUEST_REPLAYED"}
MESSAGES = {
    "INVALID_CREDENTIALS": "Sai tên đăng nhập hoặc mật khẩu.",
    "TOKEN_INVALID": "Phiên đăng nhập đã hết hiệu lực. Hãy đăng nhập lại.",
    "ACCOUNT_LOCKED": "Tài khoản đang bị khóa. Liên hệ người bán phần mềm.",
    "ACCOUNT_EXPIRED": "Tài khoản đã hết hạn. Liên hệ người bán phần mềm để gia hạn.",
    "DEVICE_LIMIT": "Tài khoản đã dùng đủ số máy cho phép. Liên hệ người bán để đổi máy.",
    "APP_OUTDATED": "Bản phần mềm này đã cũ. Hãy cài bản mới để tiếp tục.",
    "SIGNATURE_INVALID": "Máy này chưa được xác nhận. Hãy đăng nhập lại.",
    "RATE_LIMITED": "Thử quá nhiều lần. Chờ vài phút rồi thử lại.",
    "PLAN_REQUIRED": "Chức năng này cần gói VIP.",
    "NOT_FOUND": "Không tìm thấy dữ liệu trên máy chủ.",
    "SHOP_LIMIT": "Shop này vượt số shop của gói. Liên hệ người bán để đổi shop hoặc nâng gói.",
    "VIP_ONLY": "Ảnh, video này chỉ dành cho gói VIP. Liên hệ người bán để nâng gói.",
}
_STATUS_CODES = {401: "TOKEN_INVALID", 404: "NOT_FOUND", 426: "APP_OUTDATED", 429: "RATE_LIMITED"}


class ApiError(Exception):
    """Lỗi gọi API, thông báo đã viết cho người dùng.

    temporary=True: mất mạng / máy chủ lỗi, thử lại sau, không được coi là mất quyền.
    """

    def __init__(self, code: str, message: str = "", temporary: bool = False, url: str = ""):
        super().__init__(message or MESSAGES.get(code, "Máy chủ báo lỗi."))
        self.code = code
        self.temporary = temporary
        self.url = url      # APP_OUTDATED: chỗ tải bản mới

    @property
    def blocking(self) -> bool:
        return not self.temporary and self.code in BLOCKING_CODES


# ====================================================================== gói
def _limit(value, default: int | None) -> int | None:
    """Số nguyên >= 0; null = không giới hạn; thiếu hoặc sai kiểu = mặc định của gói."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


@dataclass(frozen=True)
class Limits:
    """Giới hạn theo gói. None = không giới hạn."""
    max_shops: int | None = None
    max_images: int | None = None       # ảnh trong Kho mỗi sản phẩm, tính cả ảnh đại diện
    max_videos: int | None = None
    multi_content: bool = True          # nhiều tên / mô tả cho một sản phẩm

    @classmethod
    def for_plan(cls, plan: str) -> Limits:
        return UNLIMITED if plan in FULL_PLANS else STANDARD

    @classmethod
    def from_dict(cls, d, plan: str) -> Limits:
        base = cls.for_plan(plan)
        if not isinstance(d, dict):
            return base

        def get(key: str, default):
            if key in d and d[key] is None:
                return None
            return _limit(d.get(key), default)

        multi = d.get("multi_content")
        return cls(get("max_shops", base.max_shops), get("max_images", base.max_images),
                   get("max_videos", base.max_videos), multi if isinstance(multi, bool) else base.multi_content)

    def to_dict(self) -> dict:
        return {"max_shops": self.max_shops, "max_images": self.max_images, "max_videos": self.max_videos,
                "multi_content": self.multi_content}


UNLIMITED = Limits()
STANDARD = Limits(max_shops=3, max_images=9, max_videos=2, multi_content=False)


def parse_iso(text) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Account:
    id: str = ""
    username: str = ""
    full_name: str = ""
    plan: str = PLAN_STANDARD
    plan_name: str = ""
    expires_at: datetime | None = None      # None = không có hạn
    limits: Limits = field(default_factory=lambda: STANDARD)
    offline_hours: int = DEFAULT_OFFLINE_HOURS

    @classmethod
    def from_dict(cls, d) -> Account:
        if not isinstance(d, dict) or not d.get("username"):
            raise ApiError("BAD_RESPONSE", "Máy chủ trả thông tin tài khoản không đúng định dạng.", temporary=True)
        plan = str(d.get("plan") or PLAN_STANDARD).lower()
        expires = None
        if d.get("expires_at"):
            expires = parse_iso(d["expires_at"])
            if expires is None:
                raise ApiError("BAD_RESPONSE", "Máy chủ trả ngày hết hạn không đúng định dạng.", temporary=True)
        return cls(id=str(d.get("id") or ""), username=str(d["username"]), full_name=str(d.get("full_name") or ""),
                   plan=plan, plan_name=str(d.get("plan_name") or PLAN_NAMES.get(plan, plan)),
                   expires_at=expires, limits=Limits.from_dict(d.get("limits"), plan),
                   offline_hours=_limit(d.get("offline_hours"), DEFAULT_OFFLINE_HOURS))

    def to_dict(self) -> dict:
        return {"id": self.id, "username": self.username, "full_name": self.full_name, "plan": self.plan,
                "plan_name": self.plan_name, "limits": self.limits.to_dict(), "offline_hours": self.offline_hours,
                "expires_at": self.expires_at.isoformat() if self.expires_at else None}

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    def expired(self, now: datetime | None = None) -> bool:
        return self.expires_at is not None and (now or utcnow()) >= self.expires_at

    def days_left(self, now: datetime | None = None) -> int | None:
        if self.expires_at is None:
            return None
        return max(0, (self.expires_at - (now or utcnow())).days)

    def expiry_text(self) -> str:
        if self.expires_at is None:
            return "không có hạn"
        days = self.days_left()
        day = self.expires_at.astimezone().strftime("%d/%m/%Y")
        if self.expired():
            return f"đã hết hạn {day}"
        return f"còn {days} ngày ({day})" if days else f"hết hạn trong hôm nay ({day})"


def parse_renew(d) -> dict | None:
    """Phần "renew" của /me (docs/API.md mục 2): cách tự gia hạn bằng chuyển khoản. Thiếu hoặc sai thì None."""
    if not isinstance(d, dict):
        return None
    text = {k: str(d.get(k) or "").strip()[:100] for k in ("code", "bank", "account_no", "account_name")}
    prices = [{"months": p["months"], "amount": p["amount"]} for p in d.get("prices") or []
              if isinstance(p, dict) and isinstance(p.get("months"), int) and isinstance(p.get("amount"), int)
              and p["months"] > 0 and p["amount"] > 0]
    return {**text, "prices": prices} if all(text.values()) and prices else None


def parse_library(d) -> dict | None:
    """Phần "library" của /me: phiên bản kho để báo kho có thay đổi. Sai kiểu thì None."""
    if isinstance(d, dict) and isinstance(d.get("version"), str) and d["version"] and isinstance(d.get("count"), int):
        return {"version": d["version"][:64], "count": max(0, d["count"])}
    return None


def money(n: int) -> str:
    return f"{n:,}".replace(",", ".") + "đ"


def renew_lines(info: dict | None) -> list[str]:
    """Các dòng hướng dẫn chuyển khoản để hiện trong app."""
    if not info:
        return []
    prices = ", ".join(f"{p['months']} tháng {money(p['amount'])}" for p in info["prices"])
    return [f"Ngân hàng: {info['bank']}", f"Số tài khoản: {info['account_no']}", f"Chủ tài khoản: {info['account_name']}",
            f"Nội dung chuyển khoản: {info['code']}", f"Số tiền: {prices}"]


# ====================================================================== máy
def _machine_guid() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                return str(winreg.QueryValueEx(key, "MachineGuid")[0])
        except OSError:
            return ""
    return ""


def device_id(db) -> str:
    """Mã máy ổn định: băm MachineGuid của Windows, không gửi mã gốc. Không đọc được thì tự tạo và lưu lại."""
    raw = _machine_guid()
    if not raw:
        raw = db.get_setting("device_seed")
        if not raw:
            raw = uuid.uuid4().hex
            db.set_setting("device_seed", raw)
    return hashlib.sha256(f"app-shoppe:{raw}".encode()).hexdigest()[:32]


def short_device_id(value: str) -> str:
    """Mã máy rút gọn để đọc qua điện thoại: ABCD-1234."""
    v = value[:8].upper()
    return f"{v[:4]}-{v[4:]}"


# ====================================================================== gọi API
class ApiClient:
    def __init__(self, base_url: str, token: str = "", session: requests.Session | None = None,
                 key: DeviceKey | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.key = key or DeviceKey()       # khóa ký; không truyền thì chỉ dùng được cho phiên đăng nhập bằng client này
        self._clock_offset = 0.0            # chênh lệch với giờ máy chủ, khi đồng hồ máy khách sai
        self.config: dict | None = None     # phần "config" máy chủ trả gần nhất (remote_config.py)
        self.renew: dict | None = None      # cách tự gia hạn bằng chuyển khoản, None = người bán chưa bật
        self.library: dict | None = None    # phiên bản kho {"version", "count"}, None = máy chủ cũ chưa gửi
        self._failures: deque[dict] = deque(maxlen=50)  # lượt gọi không tới được máy chủ, báo lại khi có mạng
        self._session = session

    def request(self, method: str, path: str, body: dict | None = None, params: dict | None = None,
                auth: bool = True) -> dict:
        try:
            return self._request(method, path, body, params, auth)
        except ApiError as exc:
            # Đồng hồ máy khách sai thì đã chỉnh theo giờ máy chủ; gói tin bị mạng gửi lặp thì ký lại. Thử thêm một lần
            if exc.code in ("CLOCK_SKEW", "REQUEST_REPLAYED"):
                return self._request(method, path, body, params, auth)
            raise

    def _request(self, method: str, path: str, body: dict | None, params: dict | None, auth: bool) -> dict:
        headers = {"Accept": "application/json", "User-Agent": f"AppShoppe/{__version__}",
                   "X-App-Version": __version__}
        if auth:
            if not self.token:
                raise ApiError("TOKEN_INVALID")
            headers["Authorization"] = f"Bearer {self.token}"
        # Tự ghép địa chỉ và nội dung để phần ký đúng từng byte với phần gửi đi
        query = urlencode(params) if params else ""
        raw = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        if body is not None:
            headers["Content-Type"] = "application/json"
        headers.update(self.key.headers(method, path, query, raw, self._clock_offset))
        url = self.base_url + path + (f"?{query}" if query else "")
        send = (self._session or requests).request
        started = time.monotonic()

        def failed(code: str, message: str = "", status: int = 0) -> None:
            self._failures.append({"at": time.monotonic(), "method": method, "path": path, "code": code[:40],
                                   "status": status, "message": message[:300],
                                   "ms": int((time.monotonic() - started) * 1000)})

        try:
            # Không đi theo chuyển hướng: mật khẩu, mã phiên không được gửi sang địa chỉ khác
            resp = send(method, url, data=raw or None, headers=headers, timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as exc:
            log.warning("API %s %s: %s", method, path, exc.__class__.__name__)
            failed("OFFLINE", exc.__class__.__name__)
            raise ApiError("OFFLINE", "Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.",
                           temporary=True) from exc
        if resp.status_code == 204:
            return {}
        try:
            data = resp.json()
        except ValueError:
            data = None
        if resp.status_code >= 400:
            if not (isinstance(data, dict) and isinstance(data.get("error"), dict)):
                # Hosting trả trang lỗi trước khi tới phần mềm máy chủ, nên máy chủ không biết lượt này
                log.warning("API %s %s: HTTP %s không phải của máy chủ", method, path, resp.status_code)
                failed(f"HTTP_{resp.status_code}", status=resp.status_code)
            error = self._error(resp.status_code, data)
            if error.code == "CLOCK_SKEW":
                server = data["error"].get("server_time")
                self._clock_offset = server - time.time() if isinstance(server, int) else 0.0
            raise error
        if not isinstance(data, dict):
            failed("BAD_RESPONSE", "Trả lời không phải JSON", resp.status_code)
            raise ApiError("BAD_RESPONSE", "Máy chủ trả dữ liệu không đúng định dạng.", temporary=True)
        return data

    def download(self, path: str) -> requests.Response:
        """GET có chữ ký, trả luồng để ghi dần ra file (ảnh, video kho VIP, docs/API.md mục 5).

        Nhớ đóng Response (dùng with). Máy chủ báo lỗi thì thành ApiError như request().
        """
        if not self.token:
            raise ApiError("TOKEN_INVALID")
        for attempt in range(2):
            headers = {"User-Agent": f"AppShoppe/{__version__}", "X-App-Version": __version__,
                       "Authorization": f"Bearer {self.token}"}
            headers.update(self.key.headers("GET", path, "", b"", self._clock_offset))
            try:
                resp = (self._session or requests).request("GET", self.base_url + path, headers=headers, timeout=TIMEOUT,
                                                           allow_redirects=False, stream=True)
            except requests.RequestException as exc:
                log.warning("API GET %s: %s", path, exc.__class__.__name__)
                raise ApiError("OFFLINE", "Không kết nối được máy chủ. Kiểm tra mạng rồi thử lại.",
                               temporary=True) from exc
            if resp.status_code < 300:
                return resp
            try:
                data = resp.json()
            except ValueError:
                data = None
            resp.close()
            error = self._error(resp.status_code, data)
            if error.code == "CLOCK_SKEW":
                server = data["error"].get("server_time")
                self._clock_offset = server - time.time() if isinstance(server, int) else 0.0
            if attempt == 0 and error.code in ("CLOCK_SKEW", "REQUEST_REPLAYED"):
                continue
            raise error
        raise AssertionError("không tới được đây")

    @staticmethod
    def _error(status: int, data) -> ApiError:
        err = data.get("error") if isinstance(data, dict) else None
        err = err if isinstance(err, dict) else {}
        code = str(err.get("code") or "")
        if status >= 500 or status == 429:
            return ApiError(code or _STATUS_CODES.get(status, "SERVER_ERROR"),
                            str(err.get("message") or "") or MESSAGES.get(_STATUS_CODES.get(status, ""), "")
                            or f"Máy chủ đang lỗi ({status}). Thử lại sau ít phút.", temporary=True)
        code = code or _STATUS_CODES.get(status, f"HTTP_{status}")
        message = str(err.get("message") or "") or MESSAGES.get(code, f"Máy chủ từ chối yêu cầu ({status}).")
        return ApiError(code, message, temporary=code in TEMPORARY_CODES, url=str(err.get("url") or ""))

    # ---------------------------------------------------------------- tài khoản
    def login(self, username: str, password: str, device: str) -> Account:
        data = self.request("POST", "/auth/login", auth=False, body={
            "username": username, "password": password, "device_id": device,
            "device_name": platform.node()[:60], "app_version": __version__,
            "public_key": self.key.public})
        token = data.get("token")
        if not isinstance(token, str) or not token:
            raise ApiError("BAD_RESPONSE", "Máy chủ không trả mã phiên đăng nhập (token).", temporary=True)
        account = Account.from_dict(data.get("account"))
        self.token = token
        self.config = data.get("config")
        self.renew = parse_renew(data.get("renew"))
        self.library = parse_library(data.get("library"))
        return account

    def me(self) -> Account:
        data = self.request("GET", "/me")
        account = Account.from_dict(data.get("account"))
        self.config = data.get("config")
        self.renew = parse_renew(data.get("renew"))
        self.library = parse_library(data.get("library"))
        return account

    def logout(self) -> None:
        self.request("POST", "/auth/logout")

    def has_failures(self) -> bool:
        return bool(self._failures)

    def report_failures(self) -> None:
        """Báo cho người bán các lượt gọi vừa hỏng (API nào, lỗi gì, lúc nào). Không gửi được thì bỏ qua."""
        rows = []
        while self._failures:
            rows.append(self._failures.popleft())
        if not rows:
            return
        now = time.monotonic()
        errors = [{**{k: v for k, v in r.items() if k != "at"}, "ago": min(604800, int(now - r["at"]))} for r in rows]
        try:
            self.request("POST", "/app/errors", body={"errors": errors})
        except ApiError as exc:
            self._failures.clear()      # máy chủ bản cũ không có API này, hoặc vừa mất mạng lại
            if exc.temporary:
                self._failures.extend(rows)

    # ---------------------------------------------------------------- shop, lượt đăng (docs/API.md mục 8, 9)
    def register_shop(self, key: str, name: str) -> dict:
        """Khai shop sắp đăng. Vượt số shop của gói: ApiError SHOP_LIMIT."""
        return self.request("POST", "/shops", body={"key": key, "name": name[:100]})

    def report_posts(self, posts: list[dict]) -> int:
        """Gửi kết quả các lượt đăng (tối đa 50). Trả về số lượt máy chủ ghi mới."""
        data = self.request("POST", "/posts", body={"posts": posts})
        saved = data.get("saved")
        return saved if isinstance(saved, int) else 0

    def posts_since(self, since: int) -> tuple[list[dict], int, bool]:
        """Lượt đăng của mọi máy trong tài khoản, sau mốc ``since``: (danh sách, mốc mới, còn nữa không)."""
        data = self.request("GET", "/posts", params={"since": since})
        items = [x for x in data.get("items") or [] if isinstance(x, dict)]
        nxt = data.get("next")
        return items, nxt if isinstance(nxt, int) and nxt >= since else since, data.get("more") is True

    def latest_app(self) -> dict:
        return self.request("GET", "/app/latest", auth=False)


# ====================================================================== nhớ phiên đăng nhập
@dataclass
class StoredSession:
    token: str
    account: Account
    verified_at: datetime       # lần cuối máy chủ xác nhận tài khoản còn dùng được

    def offline_problem(self, now: datetime | None = None) -> str:
        """Lý do không cho dùng tạm khi mất mạng; '' = cho dùng."""
        now = now or utcnow()
        if now < self.verified_at - CLOCK_SLACK:
            return "Đồng hồ máy tính đang sai. Chỉnh lại giờ hoặc kết nối mạng để kiểm tra tài khoản."
        if self.account.expired(now):
            return MESSAGES["ACCOUNT_EXPIRED"]
        if now - self.verified_at > timedelta(hours=self.account.offline_hours):
            return (f"Đã quá {self.account.offline_hours} giờ chưa kiểm tra được tài khoản. "
                    "Hãy kết nối mạng rồi thử lại.")
        return ""


def save_session(db, session: StoredSession) -> None:
    text = json.dumps({"token": session.token, "account": session.account.to_dict(),
                       "verified_at": session.verified_at.isoformat()}, ensure_ascii=False)
    db.set_setting(SESSION_KEY, secret.encrypt(text))


def load_session(db) -> StoredSession | None:
    stored = db.get_setting(SESSION_KEY)
    if not stored:
        return None
    try:
        d = json.loads(secret.decrypt(stored))
        verified = parse_iso(d["verified_at"])
        if not d["token"] or verified is None:
            return None
        return StoredSession(d["token"], Account.from_dict(d["account"]), verified)
    except (secret.SecretError, ValueError, KeyError, TypeError, ApiError):
        log.warning("Phiên đăng nhập đã lưu không đọc được, cần đăng nhập lại")
        return None


def clear_session(db) -> None:
    db.set_setting(SESSION_KEY, "")
