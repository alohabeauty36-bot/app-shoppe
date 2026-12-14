"""Đọc chuỗi proxy và kiểm tra proxy còn sống hay không."""

from __future__ import annotations

import time
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

import requests

SUPPORTED_SCHEMES = ("http", "https", "socks5")

# Các địa chỉ trả về IP công khai. Thử lần lượt, cái đầu tiên trả lời được là dùng.
IP_CHECK_URLS = (
    "https://ipinfo.io/json",
    "https://api.ipify.org?format=json",
)


class ProxyFormatError(ValueError):
    pass


@dataclass(frozen=True)
class Proxy:
    scheme: str
    host: str
    port: int
    username: str = ""
    password: str = ""

    @property
    def has_auth(self) -> bool:
        return bool(self.username)

    @property
    def address(self) -> str:
        """host:port - dùng để hiển thị và so trùng."""
        return f"{self.host}:{self.port}"

    def display(self) -> str:
        auth = f"{self.username}:***@" if self.username else ""
        return f"{self.scheme}://{auth}{self.address}"

    def to_text(self) -> str:
        """Chuỗi đầy đủ (kèm mật khẩu) để sửa/xuất CSV."""
        if self.username:
            return f"{self.scheme}://{quote(self.username, safe='')}:{quote(self.password, safe='')}@{self.address}"
        return f"{self.scheme}://{self.address}"

    def playwright_proxy(self) -> dict:
        cfg: dict = {"server": f"{self.scheme}://{self.address}"}
        if self.username:
            cfg["username"] = self.username
            cfg["password"] = self.password
        return cfg

    def requests_proxies(self) -> dict:
        # socks5h: phân giải tên miền qua proxy, giống cách Chrome làm.
        scheme = "socks5h" if self.scheme == "socks5" else self.scheme
        auth = ""
        if self.username:
            auth = f"{quote(self.username, safe='')}:{quote(self.password, safe='')}@"
        url = f"{scheme}://{auth}{self.address}"
        return {"http": url, "https": url}

    def browser_problem(self) -> str | None:
        """Trả về lý do nếu Chrome không dùng được proxy này."""
        if self.scheme == "socks5" and self.has_auth:
            return (
                "Chrome không hỗ trợ proxy SOCKS5 có tên đăng nhập/mật khẩu. "
                "Hãy dùng proxy HTTP (nhà cung cấp proxy thường có cả hai loại)."
            )
        return None


def _parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError:
        raise ProxyFormatError(f"Cổng (port) không hợp lệ: {value!r}") from None
    if not 1 <= port <= 65535:
        raise ProxyFormatError(f"Cổng (port) phải từ 1 đến 65535: {port}")
    return port


def parse_proxy(text: str | None) -> Proxy | None:
    """Đọc proxy từ các dạng thường gặp. Trả về None nếu chuỗi rỗng.

    Hỗ trợ:
      host:port
      host:port:user:pass
      user:pass@host:port
      http://host:port, socks5://user:pass@host:port, http://host:port:user:pass
    """
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None

    scheme = "http"
    if "://" in text:
        scheme, _, rest = text.partition("://")
        scheme = scheme.lower().strip()
        if scheme == "socks5h":
            scheme = "socks5"
        if scheme not in SUPPORTED_SCHEMES:
            raise ProxyFormatError(
                f"Loại proxy không hỗ trợ: {scheme!r}. Chỉ dùng: {', '.join(SUPPORTED_SCHEMES)}"
            )
        text = rest.rstrip("/")

    username = password = ""
    if "@" in text:
        # user:pass@host:port  (lấy @ cuối cùng vì mật khẩu có thể chứa @)
        auth, _, hostport = text.rpartition("@")
        username, sep, password = auth.partition(":")
        if not sep:
            raise ProxyFormatError("Thiếu mật khẩu: dạng đúng là user:pass@host:port")
        username, password = unquote(username), unquote(password)
        parts = hostport.split(":")
        if len(parts) != 2:
            raise ProxyFormatError("Dạng đúng là user:pass@host:port")
        host, port_s = parts
    else:
        parts = text.split(":", 3)
        if len(parts) == 2:
            host, port_s = parts
        elif len(parts) == 4:
            host, port_s, username, password = parts
        else:
            raise ProxyFormatError(
                "Proxy không đúng dạng. Ví dụ: 1.2.3.4:8080 hoặc 1.2.3.4:8080:user:pass"
            )

    host = host.strip().strip("[]")
    if not host or " " in host:
        raise ProxyFormatError("Thiếu địa chỉ (host) của proxy")
    if username and not password:
        raise ProxyFormatError("Có tên đăng nhập nhưng thiếu mật khẩu proxy")
    return Proxy(scheme, host, _parse_port(port_s.strip()), username, password)


@dataclass
class ProxyCheckResult:
    ok: bool
    ip: str = ""
    country: str = ""
    latency_ms: int = 0
    error: str = ""


def _friendly_error(exc: Exception) -> str:
    text = str(exc)
    if isinstance(exc, requests.exceptions.ProxyError):
        if "407" in text:
            return "Sai tên đăng nhập/mật khẩu proxy (407)"
        return "Không kết nối được proxy"
    if isinstance(exc, requests.exceptions.ConnectTimeout) or isinstance(exc, requests.exceptions.ReadTimeout):
        return "Proxy phản hồi quá chậm (hết thời gian chờ)"
    if isinstance(exc, requests.exceptions.SSLError):
        return "Lỗi SSL qua proxy"
    if isinstance(exc, requests.exceptions.ConnectionError):
        if "SOCKS" in text or "socks" in text:
            return "Không kết nối được proxy SOCKS"
        return "Không kết nối được proxy"
    return text[:200]


def check_proxy(proxy: Proxy, timeout: float = 12.0) -> ProxyCheckResult:
    """Gửi yêu cầu HTTPS qua proxy để lấy IP thoát ra, quốc gia và độ trễ."""
    last_error = ""
    for url in IP_CHECK_URLS:
        started = time.monotonic()
        try:
            resp = requests.get(
                url,
                proxies=proxy.requests_proxies(),
                timeout=timeout,
                headers={"Accept": "application/json"},
            )
            latency = int((time.monotonic() - started) * 1000)
        except requests.RequestException as exc:
            last_error = _friendly_error(exc)
            # Lỗi do chính proxy thì thử địa chỉ khác cũng vô ích.
            if isinstance(exc, (requests.exceptions.ProxyError, requests.exceptions.ConnectTimeout)):
                break
            continue
        if resp.status_code == 407:
            return ProxyCheckResult(False, error="Sai tên đăng nhập/mật khẩu proxy (407)")
        if resp.status_code != 200:
            last_error = f"Dịch vụ kiểm tra IP trả về mã {resp.status_code}"
            continue
        try:
            data = resp.json()
        except ValueError:
            last_error = "Phản hồi kiểm tra IP không hợp lệ"
            continue
        ip = str(data.get("ip") or data.get("query") or "")
        if not ip:
            last_error = "Không đọc được IP"
            continue
        return ProxyCheckResult(True, ip=ip, country=str(data.get("country") or ""), latency_ms=latency)
    return ProxyCheckResult(False, error=last_error or "Không kiểm tra được proxy")
