"""Sản phẩm: đọc file Excel, chuẩn hóa dữ liệu và kiểm tra trước khi đăng.

File Excel (.xlsx), dữ liệu bắt đầu từ dòng 2 nếu dòng 1 là tiêu đề:
  Cột 1  Tên sản phẩm
  Cột 2  Mô tả sản phẩm
  Cột 3  Thành phần
  Cột 4  Quy cách hộp (vd: 30 gói x 3 gam)
  Cột 5  Thư mục ảnh sản phẩm (lấy ngẫu nhiên 8 ảnh, vd: D:\\Anh\\SP01)
  Cột 6  Trọng lượng 1 hộp (vd: 100 gam, 0,5 kg)
  Cột 7  Kích thước hộp rộng x dài x cao (vd: 10 x 15 x 5 cm)
Cột thêm: Giá, Kho hàng, SKU, Thư mục ảnh đại diện, Thương hiệu, Xuất xứ, Hạn sử dụng,
Tên tổ chức chịu trách nhiệm sản xuất, Địa chỉ tổ chức chịu trách nhiệm sản xuất,
Số chứng từ, Tài liệu chứng từ (tối đa 3 tệp .jpg/.png/.pdf, cách nhau bằng dấu ; hoặc 1 thư mục),
Dòng sản phẩm (Trà / Cà phê / Ngũ cốc / Khác; để trống thì app đoán theo tên),
Thư mục video (MP4, tối đa 30MB, dài 10-60 giây),
Ngành hàng Shopee (vd: Thực phẩm và đồ uống > Đồ uống > Trà; để trống thì lần đầu đăng xong app tự nhớ) -
theo thứ tự cột 8 đến 21, hoặc đặt đúng tiêu đề đó ở bất kỳ cột nào sau cột 7.
Mỗi lượt đăng dùng 9 ảnh: 1 ảnh đại diện lấy ngẫu nhiên trong thư mục ảnh đại diện
+ 8 ảnh lấy ngẫu nhiên trong thư mục ảnh sản phẩm; có thư mục video thì lấy ngẫu nhiên 1 video.
"""

from __future__ import annotations

import json
import math
import random
import re
import struct
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from . import variants
from .shop_check import norm_name

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
MAX_IMAGES = 9
GALLERY_NEED = MAX_IMAGES - 1   # 8 ảnh ngoài ảnh đại diện
NAME_MAX = 120
ATTR_MAX = 80     # Shopee cho nhập tối đa 80 ký tự khi thêm giá trị thuộc tính mới
CERT_NUMBER_MAX = 50
CERT_FILES_MAX = 3
CERT_EXTS = {".jpg", ".jpeg", ".png", ".pdf"}
# Video sản phẩm trên Shopee (quy định trên trang Thêm sản phẩm, 12/2026): 1 video MP4, tối đa 30MB, 10-60 giây
VIDEO_EXTS = {".mp4"}
VIDEO_MAX_BYTES = 30 * 1024 * 1024
VIDEO_MIN_SEC = 10
VIDEO_MAX_SEC = 60
NAME_MIN = 10
DESC_MAX = 3000

# Dòng sản phẩm: chọn đúng 1 trong các giá trị này
LINE_TEA = "Trà"
LINE_COFFEE = "Cà phê"
LINE_CEREAL = "Ngũ cốc"
LINE_OTHER = "Khác"
PRODUCT_LINES = (LINE_TEA, LINE_COFFEE, LINE_CEREAL, LINE_OTHER)


@dataclass
class Product:
    id: int | None = None
    name: str = ""
    description: str = ""
    ingredients: str = ""
    pack_spec: str = ""
    image_folder: str = ""      # thư mục ảnh sản phẩm (8 ảnh ngẫu nhiên)
    weight_text: str = ""
    size_text: str = ""
    price: int | None = None
    stock: int | None = None
    sku: str = ""
    cover_folder: str = ""      # thư mục ảnh đại diện (1 ảnh ngẫu nhiên)
    # Thông tin chi tiết trên Shopee (thuộc tính của ngành hàng)
    brand: str = ""             # Thương hiệu, trống = dùng thương hiệu chung khi đăng
    origin: str = ""            # Xuất xứ
    shelf_life: str = ""        # Hạn sử dụng, vd 12 tháng
    maker_name: str = ""        # Tên tổ chức chịu trách nhiệm sản xuất
    maker_address: str = ""     # Địa chỉ tổ chức chịu trách nhiệm sản xuất
    # Chứng từ sản phẩm (popup "Chỉnh sửa Chứng từ Sản phẩm"): số chứng từ + tối đa 3 tệp
    cert_number: str = ""
    cert_files: str = ""        # đường dẫn tệp, cách nhau bằng ";" - hoặc 1 thư mục
    video_folder: str = ""      # thư mục video: mỗi lượt đăng lấy ngẫu nhiên 1 video hợp lệ
    product_line: str = ""      # Dòng sản phẩm: Trà | Cà phê | Ngũ cốc | Khác ("" = chưa chọn)
    # Ngành hàng trên Shopee, các cấp cách nhau bằng ">" (vd "Thực phẩm và đồ uống > Đồ uống > Trà").
    # Để trống: Shopee gợi ý / bạn chọn trong tab; lưu xong lần đầu app tự nhớ cho các lần sau.
    category: str = ""
    # Sản phẩm lấy từ Kho dùng chung (library.py): mã trên máy chủ và dữ liệu riêng của kho (JSON).
    # Ảnh, video của sản phẩm này tải từ kho lúc đăng, không dùng các thư mục ở trên.
    remote_id: str = ""
    remote_data: str = ""
    source_row: int = 0
    created_at: str = ""

    @property
    def weight_grams(self) -> int | None:
        return parse_weight_grams(self.weight_text)

    @property
    def dimensions_cm(self) -> tuple[int, int, int] | None:
        return parse_dimensions_cm(self.size_text)

    def images(self) -> list[Path]:
        return list_images(self.image_folder)

    def cover_images(self) -> list[Path]:
        return list_images(self.cover_folder)

    def full_description(self) -> str:
        return compose_description(self.description, self.ingredients, self.pack_spec)

    def remote_info(self) -> dict:
        if not self.remote_data:
            return {}
        try:
            info = json.loads(self.remote_data)
        except ValueError:
            return {}
        return info if isinstance(info, dict) else {}

    def contents(self) -> list[tuple[str, str]]:
        """Các bộ (tên, mô tả đầy đủ). Sản phẩm tự nhập luôn có đúng 1 bộ; sản phẩm kho có thể có nhiều."""
        rows = self.remote_info().get("contents") if self.remote_id else None
        out = [(c["name"], compose_description(c.get("description") or "", self.ingredients, self.pack_spec))
               for c in rows or [] if isinstance(c, dict) and c.get("name")]
        return out or [(self.name, self.full_description())]

    def certificate_files(self) -> list[Path]:
        return split_cert_files(self.cert_files)

    def shopee_attributes(self, default_brand: str = "") -> dict[str, str]:
        """Giá trị điền vào phần Thông tin chi tiết, theo đúng tên ô trên Shopee."""
        return {
            "Thương hiệu": (self.brand or default_brand).strip(),
            "Xuất xứ": self.origin.strip(),
            "Hạn sử dụng": normalize_shelf_life(self.shelf_life),
            "Tên tổ chức chịu trách nhiệm sản xuất": self.maker_name.strip(),
            "Địa chỉ tổ chức chịu trách nhiệm sản xuất": self.maker_address.strip(),
        }


CATEGORY_SEP = re.compile(r"\s*[>›»]\s*")


def split_category(text) -> list[str]:
    """'Thực phẩm và đồ uống > Đồ uống > Trà' -> ['Thực phẩm và đồ uống', 'Đồ uống', 'Trà']."""
    t = unicodedata.normalize("NFC", str(text or "")).strip()
    return [re.sub(r"\s+", " ", x).strip() for x in CATEGORY_SEP.split(t) if x.strip()]


def normalize_category(text) -> str:
    """Chuẩn hóa cách viết ngành hàng: các cấp cách nhau bằng ' > '."""
    return " > ".join(split_category(text))


def category_matches(current, wanted) -> bool:
    """Ngành hàng đang chọn trên Shopee có đúng ngành hàng mong muốn không.

    So không phân biệt hoa/thường, dấu. wanted chỉ có tên cấp cuối (vd "Trà") thì chỉ so cấp cuối;
    wanted thiếu các cấp đầu thì so phần cuối (vd "Đồ uống > Trà").
    """
    want = [_plain(x) for x in split_category(wanted)]
    cur = [_plain(x) for x in split_category(current)]
    if not want or not cur:
        return False
    return cur[-len(want):] == want


def split_cert_files(text: str) -> list[Path]:
    """Tệp chứng từ: danh sách cách nhau bằng ; (hoặc xuống dòng), hoặc 1 thư mục (lấy các tệp trong đó)."""
    parts = [normalize_folder(t) for t in re.split(r"[;\n\r]+", str(text or "")) if t.strip()]
    out: list[Path] = []
    for part in parts:
        p = Path(part)
        if p.is_dir():
            out += sorted((f for f in p.iterdir() if f.is_file() and f.suffix.lower() in CERT_EXTS), key=_natural_key)
        else:
            out.append(p)
    return out


def _plain(text: str) -> str:
    """Chữ thường, bỏ dấu tiếng Việt: "Cà Phê" -> "ca phe"."""
    t = unicodedata.normalize("NFD", str(text or "")).replace("đ", "d").replace("Đ", "D")
    t = "".join(c for c in t if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"\s+", " ", t).strip()


_LINE_WORDS = {
    LINE_TEA: ("tra", "tea"),
    LINE_COFFEE: ("ca phe", "caphe", "cafe", "coffee", "cf"),
    LINE_CEREAL: ("ngu coc", "ngucoc", "cereal", "granola", "yen mach", "oat"),
    LINE_OTHER: ("khac", "other"),
}


def normalize_product_line(text: str) -> str:
    """ "tra" / "Trà" -> "Trà"; "cafe" -> "Cà phê"; "ngu coc" -> "Ngũ cốc"; không rõ -> ""."""
    t = _plain(text)
    if not t:
        return ""
    for line, words in _LINE_WORDS.items():
        if t == _plain(line) or t in words:
            return line
    return ""


def guess_product_line(name: str) -> str:
    """Đoán dòng sản phẩm theo tên; không đoán được thì là "Khác"."""
    t = f" {re.sub(r'[^a-z0-9 ]', ' ', _plain(name))} "
    for line in (LINE_COFFEE, LINE_CEREAL, LINE_TEA):  # "trà sữa cà phê" -> Cà phê trước
        if any(f" {w} " in t for w in _LINE_WORDS[line] if w != "cf"):
            return line
    return LINE_OTHER


def normalize_shelf_life(text: str) -> str:
    """ "12" / "12 thang" -> "12 tháng"; "1 năm" -> "12 tháng" (giống lựa chọn của Shopee)."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    m = re.fullmatch(r"(\d+)\s*(th[aá]ng|thg|t)?\.?", t, re.IGNORECASE)
    if m:
        return f"{int(m.group(1))} tháng"
    m = re.fullmatch(r"(\d+)\s*(n[aă]m)", t, re.IGNORECASE)
    if m:
        return f"{int(m.group(1)) * 12} tháng"
    return t


@dataclass
class Issue:
    level: str  # "error" | "warn"
    message: str
    # Ô liên quan, để giao diện đưa lỗi về đúng tab: name, description, cover, gallery,
    # weight, size, price, stock, attributes, certificate
    field: str = ""


@dataclass
class NameMatch:
    product: Product
    wording: str = ""     # cách viết giống nhau, khi chỉ trùng một phần các cách viết của mẫu {a|b}


class NameIndex:
    """Tra nhanh tên đã có trong danh sách sản phẩm.

    So như lúc kiểm tra trùng tên trên shop: không phân biệt hoa/thường, khoảng trắng thừa, kiểu gõ dấu.
    Tên có mẫu {a|b}: trùng khi hai sản phẩm có thể ra cùng một cách viết.
    """

    def __init__(self, products=()):
        self._by_name: dict[str, list[Product]] = {}
        for p in products:
            self.add(p)

    def add(self, product: Product) -> None:
        names = [w for name, _ in product.contents() for w in variants.expand(name)]
        for key in dict.fromkeys(norm_name(w) for w in names):
            if key:
                self._by_name.setdefault(key, []).append(product)

    def find(self, name: str, exclude_id: int | None = None) -> list[NameMatch]:
        found: list[NameMatch] = []
        seen: set[int] = set()
        whole = norm_name(name)
        for wording in variants.expand(name):
            for p in self._by_name.get(norm_name(wording), ()):
                if id(p) in seen or (exclude_id is not None and p.id == exclude_id):
                    continue
                seen.add(id(p))
                same = norm_name(p.name) == whole
                found.append(NameMatch(p, "" if same else re.sub(r"\s+", " ", wording).strip()))
        return found


@dataclass
class ExcelResult:
    products: list[Product] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ chuẩn hóa
def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _number(s: str) -> float | None:
    """Đọc số kiểu Việt Nam: '0,5' -> 0.5 ; '1.000' -> 1000 ; '1.5' -> 1.5."""
    s = s.strip()
    if not s:
        return None
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):  # phân cách hàng nghìn
        return float(re.sub(r"[.,]", "", s))
    s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def parse_weight_grams(value) -> int | None:
    """'100 gam' -> 100 ; '0,5kg' -> 500 ; 250 -> 250 (mặc định là gam)."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(round(value)) if value > 0 else None
    text = unicodedata.normalize("NFC", str(value)).lower().strip()
    m = re.search(r"(\d+(?:[.,]\d+)*)\s*(kg|kilogram|ký|kí|g|gr|gram|gam|mg)?\b", text)
    if not m:
        return None
    num = _number(m.group(1))
    if num is None or num <= 0:
        return None
    unit = m.group(2) or "g"
    if unit in ("kg", "kilogram", "ký", "kí"):
        num *= 1000
    elif unit == "mg":
        num /= 1000
    grams = int(round(num))
    return grams if grams > 0 else None


def parse_dimensions_cm(value) -> tuple[int, int, int] | None:
    """'10 x 15 x 5' -> (10, 15, 5) theo thứ tự rộng, dài, cao (cm, làm tròn lên).

    Hỗ trợ dấu x, X, ×, *; đơn vị cm (mặc định), mm, m.
    """
    if value is None:
        return None
    text = unicodedata.normalize("NFC", str(value)).lower().strip()
    if not text:
        return None
    unit = 1.0
    if re.search(r"\bmm\b", text):
        unit = 0.1
    elif re.search(r"\d\s*m\b", text) and not re.search(r"\bcm\b", text):
        unit = 100.0
    parts = re.split(r"\s*[x×*]\s*", re.sub(r"(cm|mm|m)\b", "", text))
    nums = [_number(p) for p in parts if p.strip()]
    if len(nums) != 3 or any(n is None or n <= 0 for n in nums):
        return None
    return tuple(max(1, math.ceil(n * unit - 1e-9)) for n in nums)  # type: ignore[return-value]


DIM_UNITS = ("cm", "mm")


def split_dimensions(value) -> tuple[str, str, str, str]:
    """'10 x 15 x 5 mm' -> ('10', '15', '5', 'mm'): tách ra 3 ô Rộng, Dài, Cao + đơn vị (cm/mm).

    Kích thước ghi bằng mét được đổi sang cm. Chuỗi không đủ 3 phần thì các phần có được
    điền lần lượt vào Rộng, Dài, Cao để không mất dữ liệu cũ.
    """
    text = unicodedata.normalize("NFC", _text(value)).strip()
    if not text:
        return "", "", "", "cm"
    low = text.lower()
    unit = "cm"
    if re.search(r"\bmm\b", low):
        unit = "mm"
    elif re.search(r"\d\s*m\b", low) and not re.search(r"\bcm\b", low):
        unit = "m"
    body = re.sub(r"\s*(cm|mm|m)\b", "", text, flags=re.I)
    parts = [p.strip() for p in re.split(r"\s*[xX×*]\s*", body)]
    if unit == "m":
        conv = []
        for p in parts:
            n = _number(p)
            conv.append(p if n is None else f"{n * 100:g}")
        parts, unit = conv, "cm"
    if len(parts) > 3:
        parts = parts[:2] + [" x ".join(parts[2:])]
    parts += [""] * (3 - len(parts))
    return parts[0], parts[1], parts[2], unit


def parse_positive_number(value) -> float | None:
    """'0,5' -> 0.5 ; '12' -> 12.0 ; '' / 'abc' / '0' -> None."""
    n = _number(_text(value))
    return n if n is not None and n > 0 else None


def compose_dimensions(rong: str, dai: str, cao: str, unit: str = "cm") -> str:
    """Ghép 3 ô Rộng, Dài, Cao thành chuỗi lưu trữ: '10 x 15 x 5' (cm) hoặc '100 x 150 x 50 mm'."""
    vals = [str(v or "").strip() for v in (rong, dai, cao)]
    if not any(vals):
        return ""
    text = " x ".join(vals)
    return f"{text} mm" if unit == "mm" else text


def parse_int(value) -> int | None:
    """'150.000đ' -> 150000 ; 150000.0 -> 150000 ; '' -> None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(round(value)) if value >= 0 else None
    digits = re.sub(r"\D", "", str(value))
    return int(digits) if digits else None


def normalize_folder(value) -> str:
    """Chuẩn hóa đường dẫn thư mục ảnh: bỏ ngoặc kép, file:///, %20..."""
    text = _text(value).strip('"').strip("'").strip()
    if text.lower().startswith("file:"):
        text = unquote(re.sub(r"^file:/*", "", text, flags=re.I))
        # file:///D:/Anh -> D:/Anh ; file:///home/x -> /home/x
        if not re.match(r"^[A-Za-z]:", text):
            text = "/" + text
    return text


def _natural_key(path: Path):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def list_images(folder: str) -> list[Path]:
    if not folder:
        return []
    p = Path(folder)
    if not p.is_dir():
        return []
    files = [f for f in p.iterdir() if f.is_file() and f.suffix.lower() in IMAGE_EXTS]
    return sorted(files, key=_natural_key)


def compose_description(description: str, ingredients: str, pack_spec: str) -> str:
    parts = [description.strip()]
    extra = []
    if ingredients.strip():
        extra.append(f"Thành phần: {ingredients.strip()}")
    if pack_spec.strip():
        extra.append(f"Quy cách: {pack_spec.strip()}")
    if extra:
        parts.append("\n".join(extra))
    return "\n\n".join(p for p in parts if p)


# ------------------------------------------------------------------ kiểm tra
# ------------------------------------------------------------------ video
def mp4_duration(path: Path | str) -> float | None:
    """Độ dài video MP4 (giây), đọc hộp moov/mvhd; không đọc được thì None."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()

            def boxes(start: int, stop: int):
                pos = start
                while pos + 8 <= stop:
                    f.seek(pos)
                    size, kind = struct.unpack(">I4s", f.read(8))
                    header = 8
                    if size == 1:
                        size = struct.unpack(">Q", f.read(8))[0]
                        header = 16
                    elif size == 0:
                        size = stop - pos
                    if size < header:
                        return
                    yield kind, pos + header, pos + size
                    pos += size

            for kind, body, stop in boxes(0, end):
                if kind != b"moov":
                    continue
                for sub, sbody, _ in boxes(body, stop):
                    if sub != b"mvhd":
                        continue
                    f.seek(sbody)
                    version = f.read(1)[0]
                    f.read(3)
                    if version == 1:
                        f.read(16)
                        timescale, duration = struct.unpack(">IQ", f.read(12))
                    else:
                        f.read(8)
                        timescale, duration = struct.unpack(">II", f.read(8))
                    return duration / timescale if timescale else None
    except (OSError, struct.error, IndexError):
        return None
    return None


def check_video(path: Path) -> str:
    """Lý do video không đăng được lên Shopee; "" = hợp lệ."""
    if path.suffix.lower() not in VIDEO_EXTS:
        return "không phải MP4"
    size = path.stat().st_size
    if size == 0:
        return "tệp rỗng"
    if size > VIDEO_MAX_BYTES:
        return f"nặng {size / 1024 / 1024:.1f}MB (tối đa 30MB)"
    seconds = mp4_duration(path)
    if seconds is None:
        return "không đọc được độ dài (tệp hỏng?)"
    if seconds < VIDEO_MIN_SEC:
        return f"dài {seconds:.1f} giây (tối thiểu {VIDEO_MIN_SEC} giây)"
    if seconds > VIDEO_MAX_SEC + 0.5:
        return f"dài {seconds:.0f} giây (tối đa {VIDEO_MAX_SEC} giây)"
    return ""


def scan_videos(folder: str) -> tuple[list[Path], list[tuple[Path, str]]]:
    """Video trong thư mục: (hợp lệ, [(không hợp lệ, lý do)]). Chỉ xét tệp video (.mp4/.mov/...)."""
    p = Path(normalize_folder(folder)) if folder else None
    if not p or not p.is_dir():
        return [], []
    good: list[Path] = []
    bad: list[tuple[Path, str]] = []
    for f in sorted(p.iterdir(), key=_natural_key):
        if not f.is_file() or f.suffix.lower() not in VIDEO_EXTS | {".mov", ".avi", ".mkv", ".wmv", ".flv", ".webm",
                                                                    ".m4v", ".3gp"}:
            continue
        reason = check_video(f)
        (bad.append((f, reason)) if reason else good.append(f))
    return good, bad


def pick_video(folder: str, rng: random.Random | None = None) -> Path | None:
    """Lấy ngẫu nhiên 1 video hợp lệ trong thư mục (mỗi lượt đăng / mỗi shop chọn lại)."""
    good, _ = scan_videos(folder)
    return (rng or random).choice(good) if good else None


def validate_video(product: Product) -> list[Issue]:
    """Video không bắt buộc: chỉ cảnh báo, không chặn đăng."""
    folder = product.video_folder.strip()
    if not folder:
        return []
    p = Path(normalize_folder(folder))
    if not p.is_dir():
        return [Issue("warn", f"Không thấy thư mục video: {folder} - sẽ đăng không có video", field="video")]
    good, bad = scan_videos(folder)
    out: list[Issue] = []
    if not good:
        out.append(Issue("warn", "Thư mục video không có video MP4 hợp lệ (≤30MB, 10-60 giây) - sẽ đăng không có video",
                         field="video"))
    if bad:
        names = ", ".join(f"{f.name} ({why})" for f, why in bad[:3]) + (" ..." if len(bad) > 3 else "")
        out.append(Issue("warn", f"{len(bad)} video sẽ bị bỏ qua: {names}", field="video"))
    return out


def validate_certificate(product: Product) -> list[Issue]:
    """Chứng từ: app chỉ bấm Xác nhận khi có đủ số chứng từ và tệp hợp lệ."""
    number = product.cert_number.strip()
    files = product.certificate_files()
    if not number and not product.cert_files.strip():
        return []
    out: list[Issue] = []
    if not number:
        out.append(Issue("warn", "Chứng từ: có tài liệu nhưng thiếu số chứng từ - app sẽ không điền chứng từ", field="certificate"))
    elif len(number) > CERT_NUMBER_MAX:
        out.append(Issue("warn", f"Số chứng từ dài {len(number)} ký tự, Shopee chỉ cho tối đa {CERT_NUMBER_MAX}",
                         field="certificate"))
    if not files:
        out.append(Issue("warn", "Chứng từ: có số chứng từ nhưng chưa có tài liệu - app sẽ không điền chứng từ",
                         field="certificate"))
    else:
        missing = [f.name for f in files if not f.is_file()]
        bad = [f.name for f in files if f.is_file() and f.suffix.lower() not in CERT_EXTS]
        if missing:
            out.append(Issue("warn", "Không thấy tệp chứng từ: " + ", ".join(missing[:3]), field="certificate"))
        if bad:
            out.append(Issue("warn", "Tệp chứng từ phải là .jpg/.png/.pdf: " + ", ".join(bad[:3]), field="certificate"))
        if len(files) > CERT_FILES_MAX:
            out.append(Issue("warn", f"Có {len(files)} tệp chứng từ, Shopee chỉ nhận {CERT_FILES_MAX} tệp đầu",
                         field="certificate"))
    return out


def validate_library(product: Product) -> list[Issue]:
    """Sản phẩm từ kho: kiểm tra số ảnh máy chủ báo và độ dài của mọi bộ tên / mô tả."""
    info = product.remote_info()
    out: list[Issue] = []
    if info.get("removed"):
        out.append(Issue("error", "Sản phẩm không còn trong kho chia sẻ cho tài khoản này", field="name"))
    covers, images = info.get("covers"), info.get("images")
    if covers == 0:
        out.append(Issue("error", "Kho chưa có ảnh đại diện cho sản phẩm này", field="cover"))
    if isinstance(images, int) and images < GALLERY_NEED:
        out.append(Issue("error", f"Kho có {images} ảnh sản phẩm, cần ít nhất {GALLERY_NEED}", field="gallery"))
    for n, (name, desc) in enumerate(product.contents()[1:], start=2):
        for label, text, limit in (("Tên", name, NAME_MAX), ("Mô tả", desc, DESC_MAX)):
            spin = variants.info(text)
            if spin.error:
                out.append(Issue("error", f"{label} thứ {n}: {spin.error}", field="name"))
            elif spin.max_len > limit:
                out.append(Issue("error", f"{label} thứ {n} dài {spin.max_len} ký tự, tối đa {limit}", field="name"))
    return out


def validate(product: Product, default_price: int | None = None,
             default_stock: int | None = None) -> list[Issue]:
    issues: list[Issue] = []
    from . import variants

    name = product.name.strip()
    ni = variants.info(name)
    many = ni.count > 1
    if not name:
        issues.append(Issue("error", "Thiếu tên sản phẩm", field="name"))
    elif ni.error:
        issues.append(Issue("error", f"Tên: {ni.error}", field="name"))
    elif ni.max_len > NAME_MAX:
        issues.append(Issue("error", (f"Cách viết dài nhất của tên dài {ni.max_len} ký tự" if many
                                      else f"Tên dài {ni.max_len} ký tự") + f" (thường tối đa {NAME_MAX})",
                            field="name"))
    elif ni.min_len < NAME_MIN:
        issues.append(Issue("warn", (f"Cách viết ngắn nhất của tên chỉ {ni.min_len} ký tự" if many
                                     else f"Tên ngắn ({ni.min_len} ký tự)"), field="name"))

    desc = product.full_description()
    di = variants.info(desc)
    if not product.description.strip():
        issues.append(Issue("error", "Thiếu mô tả sản phẩm", field="description"))
    elif di.error:
        issues.append(Issue("error", f"Mô tả / thành phần / quy cách: {di.error}", field="description"))
    elif di.max_len > DESC_MAX:
        issues.append(Issue("error", ("Cách viết dài nhất của mô tả" if di.count > 1 else "Mô tả")
                            + f" (gồm thành phần, quy cách) dài {di.max_len} ký tự, tối đa {DESC_MAX}",
                            field="description"))

    covers: list[Path] = []
    if product.remote_id:
        issues += validate_library(product)
    elif not product.cover_folder:
        issues.append(Issue("error", "Thiếu thư mục ảnh đại diện", field="cover"))
    elif not Path(product.cover_folder).is_dir():
        issues.append(Issue("error", f"Không thấy thư mục ảnh đại diện: {product.cover_folder}", field="cover"))
    else:
        covers = product.cover_images()
        if not covers:
            issues.append(Issue("error", "Thư mục ảnh đại diện không có ảnh .jpg/.png", field="cover"))

    gallery: list[Path] = []
    if product.remote_id:
        pass    # ảnh nằm trong kho, đã kiểm tra ở validate_library
    elif not product.image_folder:
        issues.append(Issue("error", "Thiếu thư mục ảnh sản phẩm", field="gallery"))
    elif not Path(product.image_folder).is_dir():
        issues.append(Issue("error", f"Không thấy thư mục ảnh sản phẩm: {product.image_folder}", field="gallery"))
    else:
        gallery = product.images()
        same = bool(covers) and Path(product.cover_folder).resolve() == Path(product.image_folder).resolve()
        usable = len(gallery) - (1 if same else 0)
        if usable < GALLERY_NEED:
            need = GALLERY_NEED + (1 if same else 0)
            issues.append(Issue("error", f"Thư mục ảnh sản phẩm có {len(gallery)} ảnh, cần ít nhất {need} "
                                         f"để đăng đủ 9 ảnh", field="gallery"))
    for label, value in product.shopee_attributes().items():
        if len(value) > ATTR_MAX:
            issues.append(Issue("warn", f"{label} dài {len(value)} ký tự, Shopee chỉ cho nhập tối đa {ATTR_MAX}",
                                field="attributes"))
    issues += validate_certificate(product)
    issues += validate_video(product)
    empty = sorted({i.name for i in covers + gallery if i.stat().st_size == 0})
    if empty:
        issues.append(Issue("error", "Ảnh rỗng: " + ", ".join(empty[:5]), field="gallery"))

    if product.weight_grams is None:
        issues.append(Issue("error", f"Không đọc được trọng lượng: {product.weight_text!r}", field="weight"))
    if product.size_text and product.dimensions_cm is None:
        issues.append(Issue("warn", f"Không đọc được kích thước: {product.size_text!r} (sẽ bỏ trống)",
                            field="size"))
    elif not product.size_text:
        issues.append(Issue("warn", "Chưa có kích thước hộp", field="size"))

    if product.price is None and not default_price:
        issues.append(Issue("warn", "Chưa có giá - bạn sẽ tự nhập trên Shopee", field="price"))
    if product.stock is None and not default_stock:
        issues.append(Issue("warn", "Chưa có số lượng kho - bạn sẽ tự nhập trên Shopee", field="stock"))
    return issues


def has_errors(issues: list[Issue]) -> bool:
    return any(i.level == "error" for i in issues)


# ------------------------------------------------------------------ Excel
_OPTIONAL_HEADERS = {
    "price": ("giá", "gia", "giá bán", "gia ban", "price"),
    "stock": ("kho", "kho hàng", "kho hang", "tồn kho", "ton kho", "số lượng", "so luong", "stock"),
    "sku": ("sku", "mã sku", "ma sku", "mã sản phẩm", "ma san pham"),
    "cover": ("thư mục ảnh đại diện", "thu muc anh dai dien", "ảnh đại diện", "anh dai dien",
              "thư mục ảnh bìa", "ảnh bìa", "anh bia", "cover"),
    "brand": ("thương hiệu", "thuong hieu", "brand"),
    "origin": ("xuất xứ", "xuat xu", "nơi sản xuất", "noi san xuat"),
    "shelf_life": ("hạn sử dụng", "han su dung", "hsd"),
    "maker_name": ("tên tổ chức chịu trách nhiệm sản xuất", "ten to chuc chiu trach nhiem san xuat",
                   "tổ chức chịu trách nhiệm sản xuất", "tên tổ chức sản xuất", "nhà sản xuất", "nha san xuat"),
    "cert_number": ("số chứng từ", "so chung tu", "số giấy phép", "so giay phep"),
    "cert_files": ("tài liệu chứng từ", "tai lieu chung tu", "tài liệu giấy phép", "tai lieu giay phep",
                   "tệp chứng từ", "chứng từ", "chung tu"),
    "maker_address": ("địa chỉ tổ chức chịu trách nhiệm sản xuất", "dia chi to chuc chiu trach nhiem san xuat",
                      "địa chỉ tổ chức sản xuất", "địa chỉ sản xuất", "địa chỉ nhà sản xuất", "dia chi san xuat"),
    "video": ("thư mục video", "thu muc video", "video", "video sản phẩm", "video san pham"),
    "category": ("ngành hàng", "nganh hang", "ngành hàng shopee", "nganh hang shopee", "danh mục",
                 "danh muc", "category"),
    "product_line": ("dòng sản phẩm", "dong san pham", "loại sản phẩm", "loai san pham", "nhóm sản phẩm",
                     "nhom san pham", "dòng", "loại"),
}
_TEXT_ATTRS = ("brand", "origin", "shelf_life", "maker_name", "maker_address", "cert_number")


def _norm_header(v) -> str:
    return unicodedata.normalize("NFC", _text(v)).lower().strip().rstrip(":")


def _looks_like_header(row) -> bool:
    first = _norm_header(row[0].value if row else "")
    return "tên" in first or "ten san pham" in first or first in ("name", "ten")


def _cell_value(cell):
    """Ô có hyperlink thì lấy địa chỉ link (cột đường dẫn thư mục)."""
    if cell is None:
        return None
    link = getattr(cell, "hyperlink", None)
    if link is not None and getattr(link, "target", None):
        return link.target
    return cell.value


def read_excel(path: Path | str) -> ExcelResult:
    from openpyxl import load_workbook

    result = ExcelResult()
    try:
        # read_only=False để đọc được hyperlink
        wb = load_workbook(str(path), data_only=True)
    except Exception as exc:  # file hỏng, sai định dạng...
        result.errors.append(f"Không mở được file Excel (.xlsx): {exc}")
        return result
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows())
    if not rows:
        result.errors.append("File Excel trống.")
        return result

    start = 0
    optional_cols = {"price": 7, "stock": 8, "sku": 9, "cover": 10,  # chỉ số 0-based mặc định
                     "brand": 11, "origin": 12, "shelf_life": 13, "maker_name": 14, "maker_address": 15,
                     "cert_number": 16, "cert_files": 17, "product_line": 18, "video": 19,
                     "category": 20}
    if _looks_like_header(rows[0]):
        start = 1
        found = {}
        for idx, cell in enumerate(rows[0]):
            if idx < 7:
                continue
            h = _norm_header(cell.value)
            for key, names in _OPTIONAL_HEADERS.items():
                if h in names and key not in found:
                    found[key] = idx
        if found:
            optional_cols = found

    def get(row, idx):
        return row[idx] if idx is not None and idx < len(row) else None

    for r_index, row in enumerate(rows[start:], start=start + 1):
        values = [_cell_value(c) for c in row]
        if not any(_text(v) for v in values):
            continue
        name = _text(values[0] if values else "")
        if not name:
            result.errors.append(f"Dòng {r_index}: thiếu tên sản phẩm, bỏ qua")
            continue
        p = Product(
            name=name,
            description=_text(values[1] if len(values) > 1 else ""),
            ingredients=_text(values[2] if len(values) > 2 else ""),
            pack_spec=_text(values[3] if len(values) > 3 else ""),
            image_folder=normalize_folder(values[4] if len(values) > 4 else ""),
            weight_text=_text(values[5] if len(values) > 5 else ""),
            size_text=_text(values[6] if len(values) > 6 else ""),
            source_row=r_index,
        )
        price_cell = get(row, optional_cols.get("price"))
        stock_cell = get(row, optional_cols.get("stock"))
        sku_cell = get(row, optional_cols.get("sku"))
        p.price = parse_int(price_cell.value) if price_cell is not None else None
        p.stock = parse_int(stock_cell.value) if stock_cell is not None else None
        p.sku = _text(sku_cell.value) if sku_cell is not None else ""
        cover_cell = get(row, optional_cols.get("cover"))
        p.cover_folder = normalize_folder(_cell_value(cover_cell)) if cover_cell is not None else ""
        for key in _TEXT_ATTRS:
            cell = get(row, optional_cols.get(key))
            setattr(p, key, _text(cell.value) if cell is not None else "")
        cert_cell = get(row, optional_cols.get("cert_files"))
        if cert_cell is not None:
            link = _cell_value(cert_cell)
            p.cert_files = "; ".join(normalize_folder(x) for x in re.split(r"[;\n\r]+", _text(link)) if x.strip())
        video_cell = get(row, optional_cols.get("video"))
        p.video_folder = normalize_folder(_cell_value(video_cell)) if video_cell is not None else ""
        cat_cell = get(row, optional_cols.get("category"))
        p.category = normalize_category(cat_cell.value) if cat_cell is not None else ""
        line_cell = get(row, optional_cols.get("product_line"))
        line_text = _text(line_cell.value) if line_cell is not None else ""
        p.product_line = normalize_product_line(line_text) or guess_product_line(name)
        if line_text and not normalize_product_line(line_text):
            result.errors.append(f"Dòng {r_index}: dòng sản phẩm {line_text!r} không rõ "
                                 f"(chọn Trà / Cà phê / Ngũ cốc / Khác), app đặt là {p.product_line}")
        result.products.append(p)
    return result


def write_template(path: Path | str) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "San pham"
    headers = ["Tên sản phẩm", "Mô tả sản phẩm", "Thành phần", "Quy cách hộp",
               "Thư mục ảnh sản phẩm (8 ảnh)", "Trọng lượng 1 hộp", "Kích thước hộp (rộng x dài x cao)",
               "Giá", "Kho hàng", "SKU", "Thư mục ảnh đại diện", "Thương hiệu", "Xuất xứ", "Hạn sử dụng",
               "Tên tổ chức chịu trách nhiệm sản xuất", "Địa chỉ tổ chức chịu trách nhiệm sản xuất",
               "Số chứng từ", "Tài liệu chứng từ", "Dòng sản phẩm", "Thư mục video", "Ngành hàng"]
    ws.append(headers)
    ws.append([
        "Trà thảo mộc ABC hộp 30 gói x 3g",
        "Trà thảo mộc ABC giúp thư giãn, dễ ngủ. Pha 1 gói với 150ml nước nóng, ủ 5 phút.",
        "Hoa cúc, cỏ ngọt, lá sen",
        "30 gói x 3 gam",
        r"D:\Anh san pham\Tra ABC\Anh khac",
        "100 gam",
        "10 x 15 x 5",
        125000, 50, "TRA-ABC-30",
        r"D:\Anh san pham\Tra ABC\Anh dai dien",
        "Trà Mộc Tâm", "Việt Nam", "12 tháng",
        "Công ty ABC", "Số 1 đường ABC, Quận 1, TP. Hồ Chí Minh",
        "HD-0012345", r"D:\Chung tu\Tra ABC\hoa_don.pdf; D:\Chung tu\Tra ABC\giay_phep.jpg",
        LINE_TEA,
        r"D:\Video san pham\Tra ABC",
        "Thực phẩm và đồ uống > Đồ uống > Trà",
    ])
    widths = [40, 60, 30, 18, 38, 16, 26, 12, 10, 14, 38, 18, 14, 14, 34, 44, 16, 50, 16, 34, 44]
    for i, w in enumerate(widths):
        ws.column_dimensions[chr(ord("A") + i)].width = w  # tối đa 21 cột (A-U)
    # Ô Dòng sản phẩm: danh sách chọn 1 trong 4 giá trị
    from openpyxl.worksheet.datavalidation import DataValidation

    dv = DataValidation(type="list", formula1='"' + ",".join(PRODUCT_LINES) + '"', allow_blank=True,
                        showErrorMessage=True, errorTitle="Dòng sản phẩm",
                        error="Chọn 1 trong: " + ", ".join(PRODUCT_LINES))
    ws.add_data_validation(dv)
    dv.add("S2:S1000")
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for cell in ws[2]:
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(str(path))
