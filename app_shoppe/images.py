"""Chuẩn bị ảnh sản phẩm trước khi đăng.

Mỗi lượt đăng dùng đúng 9 ảnh:
  - Ảnh 1 (ảnh đại diện): lấy ngẫu nhiên trong thư mục ảnh đại diện của sản phẩm.
  - Ảnh 2-9: lấy ngẫu nhiên 8 ảnh khác nhau trong thư mục ảnh sản phẩm.
Mỗi ảnh được cắt vuông 1:1 (giữ phần giữa), gắn khung của shop (PNG trong suốt)
và lưu JPG không quá 2 MB.
"""

from __future__ import annotations

import io
import random
from dataclasses import dataclass, field
from pathlib import Path

from . import paths
from .products import list_images

TOTAL_IMAGES = 9
GALLERY_IMAGES = TOTAL_IMAGES - 1
MAX_BYTES = 2 * 1024 * 1024
MAX_SIDE = 1200      # cạnh lớn nhất của ảnh đăng
MIN_SIDE = 800       # ảnh nhỏ hơn sẽ được phóng lên cho rõ khi gắn khung
JPEG_QUALITIES = (92, 88, 84, 80, 75, 70, 65, 60)


class ImageError(Exception):
    pass


@dataclass
class ImagePlan:
    cover: str                       # ảnh đại diện (nguồn)
    gallery: list[str]               # 8 ảnh còn lại (nguồn)
    frame: str = ""                  # khung PNG của shop, rỗng = không khung
    from_library: bool = False       # ảnh tải từ Kho sản phẩm (tên file trên máy không có ý nghĩa)

    @property
    def sources(self) -> list[str]:
        return [self.cover, *self.gallery]


@dataclass
class ProcessedImage:
    source: str
    path: str
    side: int
    bytes: int
    quality: int


@dataclass
class PrepareResult:
    images: list[ProcessedImage] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def paths(self) -> list[str]:
        return [i.path for i in self.images]


# ------------------------------------------------------------------ chọn ảnh
def gallery_candidates(gallery_folder: str, cover: str | None = None) -> list[Path]:
    cover_path = Path(cover).resolve() if cover else None
    return [p for p in list_images(gallery_folder) if cover_path is None or p.resolve() != cover_path]


def pick_images(cover_folder: str, gallery_folder: str, rng: random.Random | None = None,
                frame: str = "") -> ImagePlan:
    """Chọn ngẫu nhiên 1 ảnh đại diện + 8 ảnh khác. Báo lỗi nếu không đủ ảnh."""
    rng = rng or random.Random()
    covers = list_images(cover_folder)
    if not covers:
        raise ImageError(f"Thư mục ảnh đại diện không có ảnh .jpg/.png: {cover_folder or '(chưa chọn)'}")
    cover = rng.choice(covers)
    pool = gallery_candidates(gallery_folder, str(cover))
    if len(pool) < GALLERY_IMAGES:
        raise ImageError(
            f"Thư mục ảnh sản phẩm cần ít nhất {GALLERY_IMAGES} ảnh khác ảnh đại diện, hiện có {len(pool)}: "
            f"{gallery_folder or '(chưa chọn)'}")
    gallery = rng.sample(pool, GALLERY_IMAGES)
    return ImagePlan(str(cover), [str(p) for p in gallery], frame)


# ------------------------------------------------------------------ khung
def frame_file(stored: str) -> str:
    """Đường dẫn khung lưu trong profile: tương đối (trong thư mục data) hoặc tuyệt đối."""
    if not stored:
        return ""
    p = Path(stored)
    return str(p if p.is_absolute() else paths.data_dir() / p)


def store_frame(src: str) -> str:
    """Chép file khung vào data/frames để không mất khi file gốc bị xóa/di chuyển. Trả về đường dẫn tương đối."""
    import shutil

    src_p = Path(src)
    folder = paths.data_dir() / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        if src_p.resolve().parent == folder.resolve():
            return f"frames/{src_p.name}"
    except OSError:
        pass
    dest = folder / src_p.name
    n = 1
    while dest.exists():
        if dest.read_bytes() == src_p.read_bytes():
            return f"frames/{dest.name}"
        n += 1
        dest = folder / f"{src_p.stem}_{n}{src_p.suffix}"
    shutil.copyfile(src_p, dest)
    return f"frames/{dest.name}"


def frame_problems(frame_path: str) -> tuple[list[str], list[str]]:
    """Kiểm tra file khung. Trả về (lỗi, lưu ý)."""
    from PIL import Image

    errors: list[str] = []
    warns: list[str] = []
    if not frame_path:
        return errors, warns
    p = Path(frame_path)
    if not p.is_file():
        return [f"Không thấy file khung: {frame_path}"], warns
    try:
        with Image.open(p) as im:
            im.load()
            w, h = im.size
            has_alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
            if has_alpha:
                alpha = im.convert("RGBA").getchannel("A")
                lo, _hi = alpha.getextrema()
                if lo == 255:
                    has_alpha = False
    except Exception as exc:  # noqa: BLE001
        return [f"File khung không phải ảnh hợp lệ: {exc}"], warns
    if not has_alpha:
        warns.append("Khung không có vùng trong suốt nên sẽ che kín ảnh sản phẩm. Hãy dùng file PNG có nền trong suốt.")
    if abs(w - h) > max(w, h) * 0.02:
        warns.append(f"Khung không vuông ({w}x{h}) nên sẽ bị kéo giãn thành hình vuông.")
    if max(w, h) < 500:
        warns.append(f"Khung nhỏ ({w}x{h}), phóng to lên có thể bị mờ. Nên dùng khung từ 1000x1000.")
    return errors, warns


def _load_frame(frame_path: str, side: int):
    from PIL import Image

    with Image.open(frame_path) as im:
        frame = im.convert("RGBA")
    if frame.size != (side, side):
        frame = frame.resize((side, side), Image.LANCZOS)
    return frame


# ------------------------------------------------------------------ xử lý một ảnh
def square_image(src: str, max_side: int = MAX_SIDE):
    """Mở ảnh, xoay đúng chiều, cắt vuông phần giữa, đưa về cạnh trong [MIN_SIDE, max_side]."""
    from PIL import Image, ImageOps

    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            im.load()
    except Exception as exc:  # noqa: BLE001
        raise ImageError(f"Không mở được ảnh {Path(src).name}: {exc}") from exc
    if im.mode in ("RGBA", "LA", "P"):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        im = bg
    else:
        im = im.convert("RGB")
    w, h = im.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    im = im.crop((left, top, left + side, top + side))
    target = max(MIN_SIDE, min(side, max_side))
    if target != side:
        im = im.resize((target, target), Image.LANCZOS)
    return im, side


def save_under_limit(im, dest: Path, max_bytes: int = MAX_BYTES) -> tuple[int, int, int]:
    """Lưu JPG nhỏ hơn max_bytes: giảm chất lượng, nếu vẫn lớn thì thu nhỏ ảnh. Trả về (cạnh, byte, chất lượng)."""
    from PIL import Image

    work = im
    while True:
        for q in JPEG_QUALITIES:
            buf = io.BytesIO()
            work.save(buf, "JPEG", quality=q, optimize=True, progressive=True)
            data = buf.getvalue()
            if len(data) <= max_bytes:
                dest.write_bytes(data)
                return work.size[0], len(data), q
        side = int(work.size[0] * 0.85)
        if side < 300:
            raise ImageError(f"Không nén được ảnh xuống dưới {max_bytes // 1024} KB")
        work = work.resize((side, side), Image.LANCZOS)


def process_image(src: str, dest: Path, frame_path: str = "", max_bytes: int = MAX_BYTES,
                  max_side: int = MAX_SIDE) -> ProcessedImage:
    im, original_side = square_image(src, max_side)
    if frame_path:
        frame = _load_frame(frame_path, im.size[0])
        im = im.convert("RGBA")
        im.alpha_composite(frame)
        im = im.convert("RGB")
    side, size, q = save_under_limit(im, dest, max_bytes)
    return ProcessedImage(src, str(dest), side, size, q)


def prepare_images(plan: ImagePlan, out_dir: Path, max_bytes: int = MAX_BYTES) -> PrepareResult:
    """Xử lý đủ 9 ảnh của một lượt đăng vào out_dir (01_dai_dien.jpg, 02.jpg ... 09.jpg)."""
    if len(plan.sources) != TOTAL_IMAGES:
        raise ImageError(f"Cần đúng {TOTAL_IMAGES} ảnh, đang có {len(plan.sources)}")
    errs, warns = frame_problems(plan.frame)
    if errs:
        raise ImageError("; ".join(errs))
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink(missing_ok=True)
    result = PrepareResult(warnings=list(warns))
    for i, src in enumerate(plan.sources, start=1):
        name = "01_dai_dien.jpg" if i == 1 else f"{i:02d}.jpg"
        result.images.append(process_image(src, out_dir / name, plan.frame, max_bytes))
    return result


def describe(result: PrepareResult, plan: ImagePlan) -> str:
    """Mô tả ngắn để hiện ở màn hình Theo dõi đăng."""
    largest = max(i.bytes for i in result.images)
    sides = sorted({i.side for i in result.images})
    frame = Path(plan.frame).name if plan.frame else "không có khung"
    if plan.from_library:
        return (f"Ảnh từ kho: 1 ảnh đại diện + {len(plan.gallery)} ảnh khác; khung: {frame}; "
                f"cắt 1:1 {'/'.join(map(str, sides))}px, ảnh lớn nhất {largest / 1024:.0f} KB")
    return (f"Ảnh đại diện: {Path(plan.cover).name} (thư mục {Path(plan.cover).parent.name}); "
            f"8 ảnh khác: {', '.join(Path(g).name for g in plan.gallery)}; khung: {frame}; "
            f"cắt 1:1 {'/'.join(map(str, sides))}px, ảnh lớn nhất {largest / 1024:.0f} KB")


# ------------------------------------------------------------------ xem thử
def preview_png(frame_path: str, src: str = "", side: int = 360) -> bytes:
    """Ảnh PNG xem thử khung trên một ảnh sản phẩm (hoặc ảnh mẫu nếu không có)."""
    from PIL import Image, ImageDraw

    if src:
        im, _ = square_image(src)
        im = im.resize((side, side), Image.LANCZOS)
    else:
        im = Image.new("RGB", (side, side), (236, 239, 241))
        draw = ImageDraw.Draw(im)
        for i in range(0, side, 24):  # nền kẻ ô để thấy rõ vùng trong suốt của khung
            for j in range(0, side, 24):
                if (i // 24 + j // 24) % 2 == 0:
                    draw.rectangle([i, j, i + 23, j + 23], fill=(207, 216, 220))
        draw.ellipse([side * 0.3, side * 0.3, side * 0.7, side * 0.7], fill=(238, 77, 45))
    if frame_path:
        frame = _load_frame(frame_path, side)
        im = im.convert("RGBA")
        im.alpha_composite(frame)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "PNG")
    return buf.getvalue()
