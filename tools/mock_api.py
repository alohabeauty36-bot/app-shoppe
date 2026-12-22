"""Máy chủ giả lập theo đúng docs/API.md, để chạy thử app khi chưa có API thật.

Cách nhanh trên Windows: bấm đúp CHAY_THU.bat. Hoặc tự chạy:
    python tools/mock_api.py                                  (cửa sổ 1)
    set APP_SHOPPE_API=http://127.0.0.1:8787/v1 && python run.py   (cửa sổ 2, Windows cmd)

Tài khoản mẫu, mật khẩu đều là "demo1234":
    thuong   gói Thường (3 shop, 9 ảnh, 2 video, 1 bộ tên)
    vip      gói VIP
    hethan   đã hết hạn
    khoa     bị khóa

Thêm tài khoản của riêng bạn (hỏi mật khẩu, chỉ lưu dạng băm trong data/tai_khoan_thu.json, không lên GitHub):
    python tools/mock_api.py --add-admin ten@gmail.com

Chỉ dùng để chạy thử: chạy trên máy này, dữ liệu mẫu nằm trong bộ nhớ.
Ảnh là ô màu có số; video là file MP4 rỗng chỉ đủ để app đọc được độ dài, đừng đăng lên shop thật.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))     # dùng chung app_shoppe/device_key.py

PASSWORD = "demo1234"
VIP_IMAGES = 2                  # ảnh kho VIP thêm cho mỗi sản phẩm, cùng 1 video
VIP_APP_VERSION = "0.23.0"      # app từ bản này mới tải được file VIP qua máy chủ


def _version(text: str) -> tuple[int, ...]:
    try:
        return tuple(int(x) for x in text.split("."))
    except ValueError:
        return ()
PLANS = {
    "standard": {"name": "Thường", "limits": {"max_shops": 3, "max_images": 9, "max_videos": 2,
                                              "multi_content": False}},
    "vip": {"name": "VIP", "limits": {"max_shops": None, "max_images": None, "max_videos": None,
                                      "multi_content": True}},
    "admin": {"name": "Quản trị", "limits": {"max_shops": None, "max_images": None, "max_videos": None,
                                             "multi_content": True}},
}


def hash_password(password: str, salt: str = "") -> str:
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.scrypt(password.encode(), salt=salt.encode(), n=2 ** 14, r=8, p=1).hex()


def check_password(password: str, stored: str) -> bool:
    return hmac.compare_digest(hash_password(password, stored.split("$")[0]), stored)


def accounts_file() -> Path:
    return Path(os.environ.get("APP_SHOPPE_DATA") or ROOT / "data") / "tai_khoan_thu.json"


def load_own(path: Path) -> dict:
    """Tài khoản tự thêm và các phiên của chúng: {"accounts": {...}, "tokens": {mã băm: [tên, mã máy]}}."""
    try:
        d = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"accounts": dict(d.get("accounts") or {}), "tokens": dict(d.get("tokens") or {})}


def save_own(path: Path, own: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(own, ensure_ascii=False, indent=1), "utf-8")


def add_admin(username: str, password: str, path: Path | None = None) -> None:
    path = path or accounts_file()
    own = load_own(path)
    name = username.strip().lower()
    own["accounts"][name] = {"id": "admin", "full_name": "Quản trị viên", "plan": "admin", "expires_at": None,
                             "locked": False, "max_devices": None, "password_hash": hash_password(password)}
    own["tokens"] = {k: v for k, v in own["tokens"].items() if v[0] != name}    # đổi mật khẩu: bỏ phiên cũ
    save_own(path, own)


def token_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _in_days(n: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=n)).isoformat(timespec="seconds")


def default_state() -> dict:
    def account(i, name, plan, days, locked=False, max_devices=1):
        return {"id": f"tk{i}", "full_name": name, "plan": plan, "expires_at": _in_days(days), "locked": locked,
                "max_devices": max_devices, "devices": set(), "shops": []}

    def product(pid, line, names, covers, images, videos, price):
        return {"id": pid, "product_line": line, "covers": covers, "images": images, "videos": videos,
                "price": price, "stock": 100, "sku": pid.upper(), "weight": "100 g", "size": "10 x 15 x 5",
                "ingredients": "Hoa cúc, cỏ ngọt", "pack_spec": "30 gói x 3 gam", "brand": "Trà Mộc Tâm",
                "origin": "Việt Nam", "shelf_life": "12 tháng", "maker_name": "Công ty Mẫu",
                "maker_address": "Hà Nội", "category": "", "batch": {"id": "2026-12", "name": "Đợt tháng 12/2026"},
                "contents": [{"name": n, "description": f"{n}.\n\nThơm nhẹ, dễ uống, hợp pha nóng hoặc lạnh.\n"
                                                        f"Nội dung chuẩn SEO số {i}."}
                             for i, n in enumerate(names, start=1)]}

    return {
        "accounts": {
            "thuong": account(1, "Nguyễn Văn An", "standard", 25),
            "vip": account(2, "Trần Thị Bình", "vip", 200, max_devices=3),
            "hethan": account(3, "Lê Hết Hạn", "standard", -3),
            "khoa": account(4, "Phạm Bị Khóa", "vip", 90, locked=True),
        },
        "tokens": {},       # token -> (tên đăng nhập, mã máy, khóa công khai của máy)
        "nonces": set(),
        "clock": time.time,
        "products": [
            product("tra-hoa-cuc", "Trà", ["Trà hoa cúc Mộc Tâm hộp 30 gói",
                                           "Trà thảo mộc hoa cúc cỏ ngọt Mộc Tâm 30 túi lọc",
                                           "Hộp 30 gói trà hoa cúc sấy Mộc Tâm thơm nhẹ",
                                           "Trà cúc túi lọc Mộc Tâm hộp giấy 30 gói x 3g"], 4, 24, 5, 125000),
            product("tra-gung", "Trà", ["Trà gừng mật ong Mộc Tâm hộp 20 gói",
                                        "Trà gừng túi lọc Mộc Tâm làm ấm bụng 20 gói"], 2, 15, 2, 99000),
            product("ngu-coc-hat-sen", "Ngũ cốc", ["Ngũ cốc hạt sen Mộc Tâm hộp 500g"], 1, 12, 0, 189000),
        ],
        # Cài đặt người bán đặt từ trang quản trị (docs/API.md, mục 2). Thử: thêm vào "settings", vd
        # "post_pace_per_day": {"value": 5, "locked": True}
        "reported": [],     # lỗi gọi API app báo lại
        "posts": [],        # lượt đăng app báo lại (docs/API.md mục 9), mỗi dòng có thêm "username", "device"
        "config": {"version": "thu", "settings": {}, "form": {}, "contact": "",
                   # Thông báo của người bán (docs/API.md mục 2). Thử: [{"id": 1, "text": "Bảo trì tối nay", "level": "warn"}]
                   "notices": []},
        # Tự gia hạn bằng chuyển khoản (docs/API.md mục 2, renew). Thử: đặt {"bank": "Vietcombank", ...}
        "renew": None,
        "app": {"version": "0.0.1", "url": "", "sha256": "", "notes": [], "published_at": _in_days(0)},
    }


def make_image(text: str) -> bytes:
    from PIL import Image, ImageDraw

    seed = sum(map(ord, text))
    im = Image.new("RGB", (900, 1000), (120 + seed * 37 % 110, 120 + seed * 53 % 110, 120 + seed * 71 % 110))
    ImageDraw.Draw(im).text((60, 430), text, fill="white", font_size=64)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def make_video(seconds: int = 20) -> bytes:
    def box(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", 8 + len(body)) + kind + body

    mvhd = bytes(4) + struct.pack(">IIII", 0, 0, 1000, seconds * 1000) + bytes(80)
    return box(b"ftyp", b"isom\0\0\x02\0isomiso2mp41") + box(b"mdat", bytes(1024)) + box(b"moov", box(b"mvhd", mvhd))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def state(self) -> dict:
        return self.server.state

    def log_message(self, fmt, *args) -> None:
        if self.server.verbose:
            super().log_message(fmt, *args)

    # ---------------------------------------------------------------- trả lời
    def _send(self, status: int, body: bytes, kind: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def ok(self, data: dict) -> None:
        self._send(200, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def fail(self, status: int, code: str, message: str = "", **extra) -> None:
        body = {"error": {"code": code, "message": message, **extra}}
        self._send(status, json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _problem(self, acc: dict) -> bool:
        if acc["locked"]:
            self.fail(403, "ACCOUNT_LOCKED", "Tài khoản đang bị khóa. Liên hệ người bán phần mềm.")
        elif acc["expires_at"] and datetime.fromisoformat(acc["expires_at"]) <= datetime.now(timezone.utc):
            self.fail(403, "ACCOUNT_EXPIRED", "Tài khoản đã hết hạn. Liên hệ người bán phần mềm để gia hạn.")
        else:
            return False
        return True

    def signed(self, public: str, raw: bytes = b"") -> bool:
        """Kiểm tra chữ ký như máy chủ thật (docs/API.md, mục Bảo mật)."""
        from app_shoppe import device_key

        url, h = urlparse(self.path), self.headers
        when, nonce = h.get("X-Timestamp", ""), h.get("X-Nonce", "")
        if not h.get("X-Signature") or not public:
            self.fail(426, "APP_OUTDATED", "Bản app này chưa có lớp bảo mật mới. Hãy cài bản mới rồi đăng nhập lại.")
        elif not when.isdigit() or abs(self.state["clock"]() - int(when)) > 300:
            self.fail(401, "CLOCK_SKEW", "Đồng hồ máy tính đang sai giờ.", server_time=int(self.state["clock"]()))
        elif not device_key.verify(public, h["X-Signature"], device_key.message(
                self.command, url.path.removeprefix("/v1"), url.query, when, nonce, raw)):
            self.fail(401, "SIGNATURE_INVALID", "Máy này chưa được xác nhận. Hãy đăng nhập lại.")
        elif nonce in self.state["nonces"]:
            self.fail(401, "REQUEST_REPLAYED", "Lượt gọi này đã được dùng. Hãy thử lại.")
        else:
            self.state["nonces"].add(nonce)
            return True
        return False

    def account(self, raw: bytes = b"") -> dict | None:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        name, _device, public = (*self.state["tokens"].get(token_key(token), ()), "", "", "")[:3]
        acc = self.state["accounts"].get(name)
        if acc is None:
            self.fail(401, "TOKEN_INVALID")
            return None
        if not self.signed(public, raw):
            return None
        return None if self._problem(acc) else {**acc, "username": name}

    def public(self, username: str, acc: dict) -> dict:
        plan = PLANS[acc["plan"]]
        return {"id": acc["id"], "username": username, "full_name": acc["full_name"], "plan": acc["plan"],
                "plan_name": plan["name"], "expires_at": acc["expires_at"], "limits": plan["limits"],
                "offline_hours": 24}

    # ---------------------------------------------------------------- API
    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        path = urlparse(self.path).path
        if path == "/v1/auth/logout":
            self.state["tokens"].pop(token_key(self.headers.get("Authorization", "").removeprefix("Bearer ")), None)
            self.server.save_tokens()
            self._send(204, b"", "application/json")
            return
        if path == "/v1/app/errors":
            if self.account(raw) is not None:
                self.state["reported"] += json.loads(raw)["errors"]
                self._send(204, b"", "application/json")
            return
        if path == "/v1/shops":
            if (acc := self.account(raw)) is not None:
                self.shop(acc, json.loads(raw))
            return
        if path == "/v1/posts":
            if (acc := self.account(raw)) is not None:
                self.save_posts(acc, json.loads(raw).get("posts") or [])
            return
        if path != "/v1/auth/login":
            self.fail(404, "NOT_FOUND")
            return
        try:
            body = json.loads(raw)
        except ValueError:
            self.fail(400, "BAD_REQUEST", "Dữ liệu gửi lên không phải JSON")
            return
        public = str(body.get("public_key") or "")
        if not self.signed(public, raw):
            return
        name = str(body.get("username", "")).strip().lower()
        acc = self.state["accounts"].get(name)
        password = str(body.get("password") or "")
        if acc is None or not (check_password(password, acc["password_hash"]) if "password_hash" in acc
                               else password == PASSWORD):
            self.fail(401, "INVALID_CREDENTIALS", "Sai tên đăng nhập hoặc mật khẩu.")
            return
        if self._problem(acc):
            return
        device = str(body.get("device_id", ""))
        if acc["max_devices"] and device not in acc["devices"] and len(acc["devices"]) >= acc["max_devices"]:
            self.fail(403, "DEVICE_LIMIT", f"Tài khoản đã dùng đủ {acc['max_devices']} máy. "
                                           "Liên hệ người bán để đổi máy.")
            return
        acc["devices"].add(device)
        token = secrets.token_urlsafe(32)
        self.state["tokens"][token_key(token)] = (name, device, public)
        self.server.save_tokens()
        self.ok({"token": token, "account": self.public(name, acc), "config": self.state["config"], "library": self.library(), **self.renew(acc)})

    def do_GET(self) -> None:  # noqa: N802
        url = urlparse(self.path)
        path = url.path
        if path == "/v1/app/latest":
            self.ok(self.state["app"])
            return
        if m := re.fullmatch(r"/files/([\w-]+)\.(jpg|mp4)", path):     # thay cho Google Drive
            if m[2] == "mp4":
                self._send(200, make_video(), "video/mp4")
            else:
                self._send(200, make_image(m[1]), "image/jpeg")
            return
        acc = self.account()
        if acc is None:
            return
        limits = PLANS[acc["plan"]]["limits"]
        if path == "/v1/me":
            self.ok({"account": self.public(acc["username"], acc), "config": self.state["config"], "library": self.library(), **self.renew(acc)})
        elif path == "/v1/products":
            qs = parse_qs(url.query)
            page, per = int(qs.get("page", ["1"])[0]), int(qs.get("per_page", ["100"])[0])
            rows = self.state["products"]
            self.ok({"page": page, "total_pages": max(1, -(-len(rows) // per)),
                     "items": [self.product(p, limits, acc) for p in rows[(page - 1) * per:page * per]]})
        elif path == "/v1/posts":
            since = int(parse_qs(url.query).get("since", ["0"])[0])
            rows = [p for p in self.state["posts"] if p["username"] == acc["username"] and p["id"] > since
                    and p["status"] in ("posted", "exists")][:500]
            self.ok({"items": [{k: v for k, v in p.items() if k not in ("username", "device", "ref")} for p in rows],
                     "next": rows[-1]["id"] if rows else since, "more": False})
        elif m := re.fullmatch(r"/v1/products/([\w.-]+)/media", path):
            p = next((p for p in self.state["products"] if p["id"] == m[1]), None)
            if p is None:
                self.fail(404, "NOT_FOUND")
                return
            shop = parse_qs(url.query).get("shop", [""])[0]
            if shop and shop not in self.state["accounts"][acc["username"]]["shops"]:
                self.fail(409, "SHOP_UNKNOWN", "Shop này chưa được khai với máy chủ.")
                return
            n = self.counts(p, limits)
            host = f"http://127.0.0.1:{self.server.server_port}/files"
            out = {kind: [{"id": f"{p['id']}-{kind}-{i}", "name": f"{kind}-{i}.{ext}",
                           "url": f"{host}/{p['id']}-{kind}-{i}.{ext}"} for i in range(1, n[kind] + 1)]
                   for kind, ext in (("covers", "jpg"), ("images", "jpg"), ("videos", "mp4"))}
            if self.sees_vip(acc):      # kho VIP: file riêng tư, tải qua máy chủ (docs/API.md mục 5)
                for kind, ext, count in (("images", "jpg", VIP_IMAGES), ("videos", "mp4", 1)):
                    out[kind] += [{"id": f"vip-{kind}-{i}", "name": f"vip-{i}.{ext}", "private": True,
                                   "url": f"/products/{p['id']}/media/vip-{kind}-{i}/file"} for i in range(1, count + 1)]
            self.ok(out)
        elif m := re.fullmatch(r"/v1/products/([\w.-]+)/media/([\w.-]+)/file", path):
            if acc["plan"] not in ("vip", "admin"):
                self.fail(409, "VIP_ONLY", "Ảnh, video này chỉ dành cho gói VIP.")
            elif not any(p["id"] == m[1] for p in self.state["products"]) or not re.fullmatch(r"vip-(images|videos)-\d+", m[2]):
                self.fail(404, "NOT_FOUND", "File này không còn trong kho VIP. Hãy bấm Đồng bộ kho.")
            elif m[2].startswith("vip-videos"):
                self._send(200, make_video(), "video/mp4")
            else:
                self._send(200, make_image(f"{m[1]}-{m[2]}"), "image/jpeg")
        else:
            self.fail(404, "NOT_FOUND")

    def sees_vip(self, acc: dict) -> bool:
        version = self.headers.get("X-App-Version", "")
        return acc["plan"] in ("vip", "admin") and _version(version) >= _version(VIP_APP_VERSION)

    def library(self) -> dict:
        """Phiên bản kho (docs/API.md mục 2): đổi khi danh sách sản phẩm đổi."""
        text = json.dumps(self.state["products"], sort_keys=True, ensure_ascii=False, default=str)
        return {"version": hashlib.sha256(text.encode()).hexdigest()[:16], "count": len(self.state["products"])}

    def renew(self, acc: dict) -> dict:
        info = self.state["renew"]
        return {"renew": {**info, "code": f"GH{acc['id']}"}} if info and acc["plan"] != "admin" else {}

    def shop(self, acc: dict, body: dict) -> None:
        """Khai shop: gói Thường tối đa 3 shop, tính chung mọi máy (docs/API.md mục 8)."""
        key, shops = str(body.get("key") or ""), self.state["accounts"][acc["username"]]["shops"]
        cap = PLANS[acc["plan"]]["limits"]["max_shops"]
        if not re.fullmatch(r"[\w-]{1,40}", key):
            self.fail(422, "INVALID_INPUT", "Mã shop không đúng.")
            return
        if key not in shops:
            if cap is not None and len(shops) >= cap:
                self.fail(409, "SHOP_LIMIT", f"Gói {PLANS[acc['plan']]['name']} đăng được trên {cap} shop, tài khoản "
                                             f"đã dùng: {', '.join(shops)}. Liên hệ người bán để đổi shop.", max_shops=cap)
                return
            shops.append(key)
        self.ok({"shop": {"key": key, "name": str(body.get("name") or "")}, "used": len(shops), "max_shops": cap})

    def save_posts(self, acc: dict, posts: list) -> None:
        device = self.state["tokens"].get(token_key(self.headers.get("Authorization", "").removeprefix("Bearer ")),
                                          ("", ""))[1]
        seen = {(p["username"], p["device"], p["ref"]) for p in self.state["posts"]}
        saved = 0
        for p in posts[:50]:
            if (acc["username"], device, p["ref"]) in seen:
                continue
            self.state["posts"].append({"id": len(self.state["posts"]) + 1, "username": acc["username"], "device": device,
                                        "ref": p["ref"], "shop": p.get("shop") or "", "product_id": p.get("product_id"),
                                        "name": p.get("name") or "", "status": p["status"],
                                        "message": p.get("message") or "", "at": _in_days(0)})
            saved += 1
        self.ok({"saved": saved})

    @staticmethod
    def counts(p: dict, limits: dict) -> dict:
        """Số ảnh, video tài khoản được thấy: gói Thường chỉ 1 ảnh đại diện + 8 ảnh, 2 video."""
        cap, vids = limits["max_images"], limits["max_videos"]
        covers = p["covers"] if cap is None else min(1, p["covers"])
        return {"covers": covers, "images": p["images"] if cap is None else min(cap - covers, p["images"]),
                "videos": p["videos"] if vids is None else min(vids, p["videos"])}

    def product(self, p: dict, limits: dict, acc: dict) -> dict:
        out = {k: v for k, v in p.items() if k not in ("covers", "images", "videos")}
        if not limits["multi_content"]:
            out["contents"] = p["contents"][:1]
        counts = self.counts(p, limits)
        if self.sees_vip(acc):
            counts = {**counts, "images": counts["images"] + VIP_IMAGES, "videos": counts["videos"] + 1}
        return {**out, "media_counts": counts}


class MockServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, verbose: bool, own_path: Path | None):
        super().__init__(("127.0.0.1", port), Handler)
        self.verbose, self.own_path = verbose, own_path
        self.state = default_state()
        if own_path:
            own = load_own(own_path)
            self.state["accounts"].update({k: {**v, "devices": set()} for k, v in own["accounts"].items()})
            self.state["tokens"].update({k: tuple(v) for k, v in own["tokens"].items()})

    def save_tokens(self) -> None:
        """Nhớ phiên của tài khoản tự thêm, để lần mở sau không phải đăng nhập lại."""
        if not self.own_path:
            return
        own = load_own(self.own_path)
        if own["accounts"]:
            own["tokens"] = {k: list(v) for k, v in self.state["tokens"].items() if v[0] in own["accounts"]}
            save_own(self.own_path, own)


def create_server(port: int = 8787, verbose: bool = False, own_path: Path | None = None) -> MockServer:
    return MockServer(port, verbose, own_path)


def start_background(port: int = 0, own_path: Path | None = None) -> tuple[MockServer, str]:
    """Chạy ở luồng nền. Trả về (máy chủ, địa chỉ API)."""
    server = create_server(port, own_path=own_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/v1"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Máy chủ giả lập API cho App Shoppe")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--add-admin", metavar="EMAIL", help="tạo (hoặc đổi mật khẩu) tài khoản quản trị để chạy thử")
    ap.add_argument("--with-app", action="store_true", help="mở luôn App Shoppe nối vào máy chủ này, đóng app thì dừng")
    args = ap.parse_args()
    if args.add_admin:
        pw = getpass.getpass("Mật khẩu: ")
        if not pw or pw != getpass.getpass("Gõ lại mật khẩu: "):
            sys.exit("Mật khẩu trống hoặc hai lần gõ không giống nhau. Chưa tạo tài khoản.")
        add_admin(args.add_admin, pw)
        print(f"Đã tạo tài khoản quản trị {args.add_admin.strip().lower()}")
        sys.exit(0)
    if args.with_app:
        _, api = start_background(0, accounts_file())
        sys.exit(subprocess.call([sys.executable, str(ROOT / "run.py")], env={**os.environ, "APP_SHOPPE_API": api}))
    srv = create_server(args.port, verbose=True, own_path=accounts_file())
    print(f"API giả lập: http://127.0.0.1:{args.port}/v1  (Ctrl+C để dừng)")
    print(f"Tài khoản mẫu: {', '.join(srv.state['accounts'])} - mật khẩu: {PASSWORD}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
