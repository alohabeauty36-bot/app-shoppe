"""Kho sản phẩm dùng chung: người bán phần mềm đưa sản phẩm lên, tài khoản được chia sẻ thì thấy trong app.

- Đồng bộ: lấy danh sách sản phẩm (tên, mô tả, giá...) từ API về database trên máy.
- Ảnh, video nằm trên Google Drive (hoặc chỗ khác có link tải): chỉ tải khi đăng, lưu tạm trong
  data/media_cache để shop sau dùng lại.
Các API xem docs/API.md.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from . import __version__, config, paths
from .account import ApiClient, ApiError, Limits
from .images import GALLERY_IMAGES, ImageError, ImagePlan
from .products import (
    VIDEO_MAX_BYTES, Product, check_video, guess_product_line, normalize_category, normalize_product_line, parse_int,
)

log = logging.getLogger(__name__)

PER_PAGE = 100
MAX_PAGES = 500
IMAGE_MAX_BYTES = 30 * 1024 * 1024
CACHE_MAX_BYTES = 3 * 1024 ** 3
CACHE_KEEP_SEC = 2 * 3600       # không dọn file vừa dùng
TRIES = 3
TIMEOUT = (10, 60)
VIDEO_TRIES = 3

Progress = Callable[[str], None]


class MediaError(ImageError):
    """Không tải được ảnh / video từ kho."""


class Cancelled(Exception):
    pass


# ====================================================================== đồng bộ danh sách
@dataclass
class SyncResult:
    added: int = 0
    updated: int = 0
    removed: int = 0
    skipped: int = 0        # dòng máy chủ trả thiếu mã hoặc tên

    def text(self) -> str:
        parts = [f"{self.added} sản phẩm mới", f"{self.updated} cập nhật"]
        if self.removed:
            parts.append(f"{self.removed} không còn trong kho")
        if self.skipped:
            parts.append(f"{self.skipped} bỏ qua vì thiếu dữ liệu")
        return "Đồng bộ kho: " + ", ".join(parts)


def fetch_products(client: ApiClient) -> list[dict]:
    items: list[dict] = []
    page = 1
    while page <= MAX_PAGES:
        data = client.request("GET", "/products", params={"page": page, "per_page": PER_PAGE})
        rows = data.get("items")
        if not isinstance(rows, list):
            raise ApiError("BAD_RESPONSE", "Máy chủ trả danh sách sản phẩm không đúng định dạng.", temporary=True)
        items += [r for r in rows if isinstance(r, dict)]
        total = data.get("total_pages")
        if not rows or not isinstance(total, int) or page >= total:
            break
        page += 1
    return items


def _s(value) -> str:
    return "" if value is None else str(value).strip()


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def to_product(item: dict, limits: Limits) -> Product | None:
    """Một sản phẩm máy chủ trả về -> Product trên máy. Thiếu mã / tên thì trả None."""
    contents = []
    for c in item.get("contents") or []:
        if isinstance(c, dict) and _s(c.get("name")):
            contents.append({"name": _s(c["name"]), "description": _s(c.get("description"))})
    if not limits.multi_content:
        contents = contents[:1]
    remote_id = _s(item.get("id"))
    if not remote_id or not contents:
        return None
    counts = item.get("media_counts") if isinstance(item.get("media_counts"), dict) else {}
    batch = item.get("batch") if isinstance(item.get("batch"), dict) else {}
    name = contents[0]["name"]
    return Product(
        name=name, description=contents[0]["description"], ingredients=_s(item.get("ingredients")),
        pack_spec=_s(item.get("pack_spec")), weight_text=_s(item.get("weight")), size_text=_s(item.get("size")),
        price=parse_int(item.get("price")), stock=parse_int(item.get("stock")), sku=_s(item.get("sku")),
        brand=_s(item.get("brand")), origin=_s(item.get("origin")), shelf_life=_s(item.get("shelf_life")),
        maker_name=_s(item.get("maker_name")), maker_address=_s(item.get("maker_address")),
        product_line=normalize_product_line(_s(item.get("product_line"))) or guess_product_line(name),
        category=normalize_category(item.get("category")), remote_id=remote_id,
        remote_data=json.dumps({
            "contents": contents, "batch": _s(batch.get("name")),
            "covers": _count(counts.get("covers")), "images": _count(counts.get("images")),
            "videos": _count(counts.get("videos")),
        }, ensure_ascii=False))


# Người dùng sửa được trên máy: đồng bộ chỉ điền khi đang trống
LOCAL_FIELDS = ("price", "stock", "sku", "category")


SEEN_KEY = "library_seen"       # phiên bản kho lúc đồng bộ gần nhất
LATER_KEY = "library_later"     # phiên bản kho khách bấm "Để sau"


def local_count(db) -> int:
    """Số sản phẩm kho trên máy còn trong kho (chưa bị người bán gỡ)."""
    return sum(1 for p in db.list_products() if p.remote_id and not p.remote_info().get("removed"))


def change_notice(db, info: dict | None) -> str:
    """Câu báo kho có thay đổi so với lần đồng bộ trước, '' = không cần báo.

    info: phần "library" của /me. Máy chưa ghi phiên bản (vừa lên bản mới) mà số sản phẩm khớp thì coi như đã đồng bộ.
    """
    if not info:
        return ""
    seen = db.get_setting(SEEN_KEY)
    have = local_count(db)
    if not seen and have and have == info["count"]:
        db.set_setting(SEEN_KEY, info["version"])
        return ""
    if info["version"] in (seen, db.get_setting(LATER_KEY)):
        return ""
    new = info["count"] - have
    return f"Kho có {new} sản phẩm mới." if new > 0 else "Kho sản phẩm vừa được cập nhật (sản phẩm, tên hoặc ảnh)."


def sync(db, items: list[dict], limits: Limits) -> SyncResult:
    """Ghi danh sách kho vào database. Sản phẩm không còn trong kho được giữ lại nhưng không đăng được."""
    res = SyncResult()
    have = {p.remote_id: p for p in db.list_products() if p.remote_id}
    seen: set[str] = set()
    for item in items:
        new = to_product(item, limits)
        if new is None:
            res.skipped += 1
            continue
        if new.remote_id in seen:
            continue
        seen.add(new.remote_id)
        old = have.get(new.remote_id)
        if old is None:
            db.add_product(new)
            res.added += 1
            continue
        new.id, new.created_at = old.id, old.created_at
        for key in LOCAL_FIELDS:
            if getattr(old, key) not in (None, ""):
                setattr(new, key, getattr(old, key))
        if new != old:
            db.update_product(new)
            res.updated += 1
    for rid, old in have.items():
        info = old.remote_info()
        if rid not in seen and not info.get("removed"):
            old.remote_data = json.dumps({**info, "removed": True}, ensure_ascii=False)
            db.update_product(old)
            res.removed += 1
    return res


# ====================================================================== link tải
_PRIVATE_PATH = re.compile(r"/products/[A-Za-z0-9._-]{1,100}/media/[A-Za-z0-9._-]{1,100}/file")

_DRIVE_HOSTS = {"drive.google.com", "docs.google.com", "drive.usercontent.google.com"}


def direct_url(url: str) -> str:
    """Link chia sẻ Google Drive -> link tải thẳng. Link khác giữ nguyên."""
    u = urlparse(url)
    if (u.hostname or "").lower() not in _DRIVE_HOSTS:
        return url
    qs = parse_qs(u.query)
    m = re.search(r"/d/([A-Za-z0-9_-]+)", u.path)
    if "/folders/" in u.path:
        raise MediaError("Link Google Drive là thư mục, máy chủ phải trả link của từng file")
    file_id = m.group(1) if m else (qs.get("id") or [""])[0]
    if not file_id:
        raise MediaError("Link Google Drive không có mã file")
    params = {"id": file_id, "export": "download", "confirm": "t"}
    if qs.get("resourcekey"):
        params["resourcekey"] = qs["resourcekey"][0]
    return "https://drive.usercontent.google.com/download?" + urlencode(params)


@dataclass(frozen=True)
class MediaItem:
    id: str
    url: str
    name: str = ""
    private: bool = False       # kho VIP: url là đường dẫn trên máy chủ, tải bằng lượt gọi có chữ ký

    @property
    def label(self) -> str:
        return self.name or self.id


@dataclass
class MediaSet:
    covers: list[MediaItem] = field(default_factory=list)
    images: list[MediaItem] = field(default_factory=list)
    videos: list[MediaItem] = field(default_factory=list)


def _items(rows) -> list[MediaItem]:
    out, seen = [], set()
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict) or not _s(r.get("url")):
            continue
        private = r.get("private") is True
        if private and not _PRIVATE_PATH.fullmatch(_s(r["url"])):
            continue        # chỉ tải file kho VIP từ đúng máy chủ đã đăng nhập, không gửi token đi nơi khác
        item = MediaItem(_s(r.get("id")) or _s(r["url"]), _s(r["url"]), _s(r.get("name")), private)
        if item.id not in seen:
            seen.add(item.id)
            out.append(item)
    return out


def parse_media(data: dict, limits: Limits) -> MediaSet:
    """Danh sách ảnh / video, cắt theo gói (máy chủ đã cắt, app cắt lại cho chắc)."""
    covers, images, videos = (_items(data.get(k)) for k in ("covers", "images", "videos"))
    if limits.max_images is not None:
        covers = covers[:1]
        cover_ids = {c.id for c in covers}
        images = [i for i in images if i.id not in cover_ids][:max(0, limits.max_images - len(covers))]
    if limits.max_videos is not None:
        videos = videos[:limits.max_videos]
    return MediaSet(covers, images, videos)


def cache_dir() -> Path:
    path = paths.data_dir() / "media_cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def fetch_media(client: ApiClient, remote_id: str, limits: Limits, shop: str = "") -> MediaSet:
    """Hỏi máy chủ link ảnh, video của sản phẩm. Mất mạng tới máy chủ thì dùng danh sách lần trước.

    shop: mã Shopee của shop sắp đăng (docs/API.md mục 5, 8); máy chủ chỉ trả link cho shop được đăng.
    """
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", remote_id):
        raise MediaError(f"Mã sản phẩm trong kho không hợp lệ: {remote_id[:60]}")
    saved = cache_dir() / ("ds_" + hashlib.sha1(remote_id.encode()).hexdigest() + ".json")
    try:
        data = client.request("GET", f"/products/{remote_id}/media", params={"shop": shop} if shop else None)
    except ApiError as exc:
        if not exc.temporary or not saved.is_file():
            raise MediaError(f"Không lấy được danh sách ảnh từ kho: {exc}") from exc
        try:
            data = json.loads(saved.read_text("utf-8"))
        except (OSError, ValueError) as bad:
            raise MediaError(f"Không lấy được danh sách ảnh từ kho: {exc}") from bad
    else:
        try:
            saved.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        except OSError:
            log.warning("Không lưu được danh sách ảnh của %s", remote_id)
    return parse_media(data, limits)


# ====================================================================== tải file
def _sniff(head: bytes) -> str:
    """Đuôi file theo nội dung thật, '' = không nhận ra."""
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[4:8] == b"ftyp":
        return ".mp4"
    return ""


def _cached(key: str) -> Path | None:
    for p in cache_dir().glob(key + ".*"):
        if p.suffix != ".part" and p.stat().st_size:
            os.utime(p)
            return p
    return None


def download(item: MediaItem, kind: str, cancelled: Callable[[], bool] = lambda: False,
             session: requests.Session | None = None, client: ApiClient | None = None) -> Path:
    """Tải một ảnh ("image") hoặc video ("video") về bộ nhớ tạm, trả về đường dẫn.

    File kho VIP (item.private) tải qua máy chủ bằng ``client``; file thường tải thẳng từ nơi chứa.
    """
    key = hashlib.sha1(f"{item.id}|{item.url}".encode()).hexdigest()
    have = _cached(key)
    if have:
        return have
    if item.private:
        if client is None:
            raise MediaError(f"{item.label} thuộc kho VIP, phải tải qua máy chủ")
        opener = lambda: client.download(item.url)        # noqa: E731
    else:
        url = direct_url(item.url)
        if not config.is_safe_url(url):
            raise MediaError(f"Link tải {item.label} phải là https")
        opener = lambda: (session or requests).get(       # noqa: E731
            url, stream=True, timeout=TIMEOUT, headers={"User-Agent": f"AppShoppe/{__version__}"})
    error: Exception | None = None
    for attempt in range(TRIES):
        if cancelled():
            raise Cancelled
        if attempt:
            time.sleep(1.5 * attempt)
        try:
            return _download_once(opener, item, kind, key, cancelled)
        except requests.RequestException as exc:
            error = exc
            log.warning("Tải %s lỗi (%s), lần %d", item.label, exc.__class__.__name__, attempt + 1)
        except ApiError as exc:
            if not exc.temporary:
                raise MediaError(f"Không tải được {item.label}: {exc}") from exc
            error = exc
            log.warning("Tải %s qua máy chủ lỗi (%s), lần %d", item.label, exc.code, attempt + 1)
    raise MediaError(f"Không tải được {item.label}: mất kết nối tới nơi chứa ảnh") from error


def _download_once(opener: Callable[[], requests.Response], item: MediaItem, kind: str, key: str, cancelled) -> Path:
    limit = VIDEO_MAX_BYTES if kind == "video" else IMAGE_MAX_BYTES
    part = cache_dir() / f"{key}.{uuid.uuid4().hex[:8]}.part"
    try:
        with opener() as resp:
            if resp.status_code >= 500:
                raise requests.HTTPError(f"HTTP {resp.status_code}")
            if resp.status_code in (401, 403, 404):
                raise MediaError(f"Không tải được {item.label}: file đã bị xóa hoặc chưa chia sẻ "
                                 "\"Bất kỳ ai có đường liên kết\"")
            if resp.status_code >= 400:
                raise MediaError(f"Không tải được {item.label} (HTTP {resp.status_code})")
            if "text/html" in resp.headers.get("Content-Type", "").lower():
                raise MediaError(f"Không tải được {item.label}: Google Drive trả về trang web thay vì file "
                                 "(chưa chia sẻ công khai, hoặc hôm nay đã quá lượt tải)")
            done, head = 0, b""
            with open(part, "wb") as fh:
                for chunk in resp.iter_content(128 * 1024):
                    if cancelled():
                        raise Cancelled
                    if len(head) < 16:
                        head += chunk[:16]
                    done += len(chunk)
                    if done > limit:
                        raise MediaError(f"{item.label} nặng quá {limit // 1024 // 1024}MB")
                    fh.write(chunk)
        ext = _sniff(head)
        if (kind == "video") != (ext == ".mp4") or not ext:
            raise MediaError(f"{item.label} không phải " + ("video MP4" if kind == "video" else "ảnh JPG/PNG/WEBP"))
        dest = cache_dir() / (key + ext)
        try:
            os.replace(part, dest)
        except PermissionError:     # Windows: lượt khác vừa tải xong và đang đọc file này
            if not dest.is_file():
                raise
        return dest
    finally:
        part.unlink(missing_ok=True)


def prune_cache(max_bytes: int = CACHE_MAX_BYTES) -> int:
    """Dọn bớt ảnh / video tải về, file lâu không dùng xóa trước. Trả về số file đã xóa."""
    files = []
    for p in cache_dir().iterdir():
        try:
            st = p.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, p))
    total = sum(f[1] for f in files)
    now, removed = time.time(), 0
    for mtime, size, p in sorted(files, key=lambda f: f[0]):
        if total <= max_bytes or now - mtime < CACHE_KEEP_SEC:
            break
        try:
            p.unlink()
        except OSError:
            continue
        total -= size
        removed += 1
    return removed


# ====================================================================== chuẩn bị cho một lượt đăng
@dataclass
class CloudMedia:
    plan: ImagePlan
    video: str = ""
    video_note: str = ""        # kho có video nhưng không dùng được cái nào


def _take(pool: list[MediaItem], need: int, cancelled, on_done, client: ApiClient | None = None) -> list[Path]:
    """Tải đủ ``need`` ảnh theo thứ tự trong pool; ảnh lỗi thì lấy ảnh kế tiếp."""
    got: list[Path] = []
    last: Exception | None = None
    rest = list(pool)
    with ThreadPoolExecutor(max_workers=4) as ex:
        while len(got) < need and rest:
            take, rest = rest[:need - len(got)], rest[need - len(got):]
            for fut in [ex.submit(download, item, "image", cancelled, client=client) for item in take]:
                try:
                    got.append(fut.result())
                    on_done(len(got))
                except MediaError as exc:
                    last = exc
                    log.warning("Bỏ qua một ảnh trong kho: %s", exc)
    if len(got) < need:
        raise MediaError(str(last) if last else "Kho không đủ ảnh")
    return got


def prepare(client: ApiClient, product: Product, limits: Limits, frame: str = "",
            progress: Progress = lambda _: None, cancelled: Callable[[], bool] = lambda: False,
            rng: random.Random | None = None, with_video: bool = True, shop: str = "") -> CloudMedia:
    """Chọn ngẫu nhiên 1 ảnh đại diện + 8 ảnh + 1 video trong kho rồi tải về máy."""
    rng = rng or random.Random()
    progress("Đang lấy danh sách ảnh từ kho")
    media = fetch_media(client, product.remote_id, limits, shop)
    if not media.covers:
        raise MediaError("Sản phẩm trong kho chưa có ảnh đại diện")
    covers = rng.sample(media.covers, len(media.covers))
    total = 1 + GALLERY_IMAGES
    progress(f"Đang tải ảnh từ kho (0/{total})")
    cover = _take(covers, 1, cancelled, lambda n: progress(f"Đang tải ảnh từ kho (1/{total})"), client)[0]
    pool = [i for i in media.images if hashlib.sha1(f"{i.id}|{i.url}".encode()).hexdigest() != cover.stem]
    if len(pool) < GALLERY_IMAGES:
        raise MediaError(f"Sản phẩm trong kho có {len(pool)} ảnh ngoài ảnh đại diện, cần ít nhất {GALLERY_IMAGES}")
    gallery = _take(rng.sample(pool, len(pool)), GALLERY_IMAGES, cancelled,
                    lambda n: progress(f"Đang tải ảnh từ kho ({n + 1}/{total})"), client)
    out = CloudMedia(ImagePlan(str(cover), [str(p) for p in gallery], frame, from_library=True))
    if with_video and media.videos:
        reasons = []
        for item in rng.sample(media.videos, min(VIDEO_TRIES, len(media.videos))):
            progress(f"Đang tải video từ kho: {item.label}")
            try:
                path = download(item, "video", cancelled, client=client)
                reason = check_video(path)
            except MediaError as exc:
                reason = str(exc)
            if not reason:
                out.video = str(path)
                break
            reasons.append(reason if item.label in reason else f"{item.label}: {reason}")
        if not out.video:
            out.video_note = "Không dùng được video trong kho: " + "; ".join(reasons)
    return out
