"""Máy chủ giả lập theo đúng docs/API.md, để chạy thử app khi chưa có API thật.

    python tools/mock_api.py                                  (cửa sổ 1)
    set APP_SHOPPE_API=http://127.0.0.1:8787/v1 && python run.py   (cửa sổ 2, Windows cmd)

Tài khoản mẫu, mật khẩu đều là "demo1234":
    thuong   gói Thường (3 shop, 9 ảnh, 2 video, 1 bộ tên)
    vip      gói VIP
    hethan   đã hết hạn
    khoa     bị khóa

Chỉ dùng để chạy thử: chạy trên máy này, dữ liệu trong bộ nhớ, mật khẩu không mã hóa.
Ảnh là ô màu có số; video là file MP4 rỗng chỉ đủ để app đọc được độ dài, đừng đăng lên shop thật.
"""

from __future__ import annotations

import argparse
import io
import json
import re
import secrets
import struct
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PASSWORD = "demo1234"
PLANS = {
    "standard": {"name": "Thường", "limits": {"max_shops": 3, "max_images": 9, "max_videos": 2,
                                              "multi_content": False}},
    "vip": {"name": "VIP", "limits": {"max_shops": None, "max_images": None, "max_videos": None,
                                      "multi_content": True}},
}


def _in_days(n: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=n)).isoformat(timespec="seconds")


def default_state() -> dict:
    def account(i, name, plan, days, locked=False, max_devices=1):
        return {"id": f"tk{i}", "full_name": name, "plan": plan, "expires_at": _in_days(days), "locked": locked,
                "max_devices": max_devices, "devices": set()}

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
        "tokens": {},       # token -> (tên đăng nhập, mã máy)
        "products": [
            product("tra-hoa-cuc", "Trà", ["Trà hoa cúc Mộc Tâm hộp 30 gói",
                                           "Trà thảo mộc hoa cúc cỏ ngọt Mộc Tâm 30 túi lọc",
                                           "Hộp 30 gói trà hoa cúc sấy Mộc Tâm thơm nhẹ",
                                           "Trà cúc túi lọc Mộc Tâm hộp giấy 30 gói x 3g"], 4, 24, 5, 125000),
            product("tra-gung", "Trà", ["Trà gừng mật ong Mộc Tâm hộp 20 gói",
                                        "Trà gừng túi lọc Mộc Tâm làm ấm bụng 20 gói"], 2, 15, 2, 99000),
            product("ngu-coc-hat-sen", "Ngũ cốc", ["Ngũ cốc hạt sen Mộc Tâm hộp 500g"], 1, 12, 0, 189000),
        ],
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
        elif datetime.fromisoformat(acc["expires_at"]) <= datetime.now(timezone.utc):
            self.fail(403, "ACCOUNT_EXPIRED", "Tài khoản đã hết hạn. Liên hệ người bán phần mềm để gia hạn.")
        else:
            return False
        return True

    def account(self) -> dict | None:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        name = self.state["tokens"].get(token, ("",))[0]
        acc = self.state["accounts"].get(name)
        if acc is None:
            self.fail(401, "TOKEN_INVALID")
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
            self.state["tokens"].pop(self.headers.get("Authorization", "").removeprefix("Bearer "), None)
            self._send(204, b"", "application/json")
            return
        if path != "/v1/auth/login":
            self.fail(404, "NOT_FOUND")
            return
        try:
            body = json.loads(raw)
        except ValueError:
            self.fail(400, "BAD_REQUEST", "Dữ liệu gửi lên không phải JSON")
            return
        name = str(body.get("username", "")).strip().lower()
        acc = self.state["accounts"].get(name)
        if acc is None or body.get("password") != PASSWORD:
            self.fail(401, "INVALID_CREDENTIALS", "Sai tên đăng nhập hoặc mật khẩu.")
            return
        if self._problem(acc):
            return
        device = str(body.get("device_id", ""))
        if device not in acc["devices"] and len(acc["devices"]) >= acc["max_devices"]:
            self.fail(403, "DEVICE_LIMIT", f"Tài khoản đã dùng đủ {acc['max_devices']} máy. "
                                           "Liên hệ người bán để đổi máy.")
            return
        acc["devices"].add(device)
        token = secrets.token_urlsafe(32)
        self.state["tokens"][token] = (name, device)
        self.ok({"token": token, "account": self.public(name, acc)})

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
            self.ok({"account": self.public(acc["username"], acc)})
        elif path == "/v1/products":
            qs = parse_qs(url.query)
            page, per = int(qs.get("page", ["1"])[0]), int(qs.get("per_page", ["100"])[0])
            rows = self.state["products"]
            self.ok({"page": page, "total_pages": max(1, -(-len(rows) // per)),
                     "items": [self.product(p, limits) for p in rows[(page - 1) * per:page * per]]})
        elif m := re.fullmatch(r"/v1/products/([\w.-]+)/media", path):
            p = next((p for p in self.state["products"] if p["id"] == m[1]), None)
            if p is None:
                self.fail(404, "NOT_FOUND")
                return
            n = self.counts(p, limits)
            host = f"http://127.0.0.1:{self.server.server_port}/files"
            self.ok({kind: [{"id": f"{p['id']}-{kind}-{i}", "name": f"{kind}-{i}.{ext}",
                             "url": f"{host}/{p['id']}-{kind}-{i}.{ext}"} for i in range(1, n[kind] + 1)]
                     for kind, ext in (("covers", "jpg"), ("images", "jpg"), ("videos", "mp4"))})
        else:
            self.fail(404, "NOT_FOUND")

    @staticmethod
    def counts(p: dict, limits: dict) -> dict:
        """Số ảnh, video tài khoản được thấy: gói Thường chỉ 1 ảnh đại diện + 8 ảnh, 2 video."""
        cap, vids = limits["max_images"], limits["max_videos"]
        covers = p["covers"] if cap is None else min(1, p["covers"])
        return {"covers": covers, "images": p["images"] if cap is None else min(cap - covers, p["images"]),
                "videos": p["videos"] if vids is None else min(vids, p["videos"])}

    def product(self, p: dict, limits: dict) -> dict:
        out = {k: v for k, v in p.items() if k not in ("covers", "images", "videos")}
        if not limits["multi_content"]:
            out["contents"] = p["contents"][:1]
        return {**out, "media_counts": self.counts(p, limits)}


def create_server(port: int = 8787, verbose: bool = False) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    server.state = default_state()
    server.verbose = verbose
    return server


def start_background(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    """Chạy ở luồng nền (dùng trong test). Trả về (máy chủ, địa chỉ API)."""
    server = create_server(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/v1"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Máy chủ giả lập API cho App Shoppe")
    ap.add_argument("--port", type=int, default=8787)
    args = ap.parse_args()
    srv = create_server(args.port, verbose=True)
    print(f"API giả lập: http://127.0.0.1:{args.port}/v1  (Ctrl+C để dừng)")
    print(f"Tài khoản mẫu: {', '.join(srv.state['accounts'])} - mật khẩu: {PASSWORD}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
