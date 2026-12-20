"""Nội dung khác nhau cho từng shop.

- Mẫu {a|b|c} trong tên, mô tả, thành phần, quy cách: mỗi shop app chọn một cách viết. Lồng nhau được:
  "{Trà|Trà thảo mộc} Mộc Tâm {hộp 30 gói|{30|ba mươi} túi lọc}". Ngoặc nhọn không có dấu | thì giữ nguyên chữ.
- Cố định theo (sản phẩm, shop): đăng lại sản phẩm lên cùng shop thì ra đúng cách viết cũ (để kiểm tra trùng tên
  trên shop vẫn đúng); shop khác ra cách viết khác.
- Đảo thứ tự các dòng gạch đầu dòng liền nhau trong mô tả (thứ tự gạch đầu dòng thường không quan trọng).
- Giá chênh ngẫu nhiên ±x%, làm tròn.
"""

from __future__ import annotations

import hashlib
import random
import re
from dataclasses import asdict, dataclass, fields
from itertools import islice


# --------------------------------------------------------------------- phân tích mẫu
class SpinError(ValueError):
    pass


# Cây mẫu: Seq = list các phần (str | Choice); Choice = list các Seq (các cách viết)
class Choice(list):
    pass


def parse(text: str) -> list:
    """Phân tích mẫu. Lỗi ngoặc (thiếu { hoặc }) -> SpinError."""
    pos = 0

    def seq(depth: int) -> list:
        nonlocal pos
        out: list = []
        buf = []
        while pos < len(text):
            ch = text[pos]
            if ch == "{":
                if buf:
                    out.append("".join(buf))
                    buf = []
                pos += 1
                opts = [seq(depth + 1)]
                while pos < len(text) and text[pos] == "|":
                    pos += 1
                    opts.append(seq(depth + 1))
                if pos >= len(text) or text[pos] != "}":
                    raise SpinError("Thiếu dấu } đóng mẫu {...|...}")
                pos += 1
                if len(opts) == 1:      # {abc} không có | : giữ nguyên chữ
                    out.append("{")
                    out.extend(opts[0])
                    out.append("}")
                else:
                    out.append(Choice(opts))
            elif ch in "|}" and depth > 0:
                break
            elif ch == "}":
                raise SpinError("Thừa dấu } (không có { mở)")
            else:
                buf.append(ch)
                pos += 1
        if buf:
            out.append("".join(buf))
        return out

    return seq(0)


def has_spin(text: str) -> bool:
    """Có mẫu {a|b} không."""
    try:
        return has_spin_tree(parse(text or ""))
    except SpinError:
        return False


def has_spin_tree(node) -> bool:
    if isinstance(node, Choice):
        return True
    if isinstance(node, list):
        return any(has_spin_tree(x) for x in node)
    return False


def _render(node, rng: random.Random) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, Choice):
        return _render(rng.choice(node), rng)
    return "".join(_render(x, rng) for x in node)


def _count(node) -> int:
    if isinstance(node, str):
        return 1
    if isinstance(node, Choice):
        return sum(_count(x) for x in node)
    n = 1
    for x in node:
        n *= _count(x)
    return n


def _lengths(node) -> tuple[int, int]:
    if isinstance(node, str):
        return len(node), len(node)
    if isinstance(node, Choice):
        ls = [_lengths(x) for x in node]
        return min(a for a, _ in ls), max(b for _, b in ls)
    lo = hi = 0
    for x in node:
        a, b = _lengths(x)
        lo += a
        hi += b
    return lo, hi


def _extreme(node, longest: bool) -> str:
    """Cách viết dài nhất / ngắn nhất (để báo cho người dùng)."""
    if isinstance(node, str):
        return node
    if isinstance(node, Choice):
        key = (lambda s: len(_extreme(s, longest)))
        pick = max(node, key=key) if longest else min(node, key=key)
        return _extreme(pick, longest)
    return "".join(_extreme(x, longest) for x in node)


def render(text: str, rng: random.Random) -> str:
    """Chọn ngẫu nhiên một cách viết. Mẫu lỗi thì trả nguyên văn."""
    try:
        return _render(parse(text or ""), rng)
    except SpinError:
        return text or ""


@dataclass
class SpinInfo:
    count: int = 1             # số cách viết
    min_len: int = 0
    max_len: int = 0
    shortest: str = ""
    longest: str = ""
    error: str = ""


def info(text: str) -> SpinInfo:
    try:
        tree = parse(text or "")
    except SpinError as exc:
        return SpinInfo(error=str(exc), min_len=len(text or ""), max_len=len(text or ""))
    lo, hi = _lengths(tree)
    return SpinInfo(count=_count(tree), min_len=lo, max_len=hi, shortest=_extreme(tree, False),
                    longest=_extreme(tree, True))


def expand(text: str, limit: int = 300) -> list[str]:
    """Các cách viết của mẫu, tối đa limit cách (mẫu quá nhiều cách thì chỉ lấy phần đầu). Mẫu lỗi: trả nguyên văn."""
    def walk(node):
        if isinstance(node, str):
            yield node
        elif isinstance(node, Choice):
            for opt in node:
                yield from walk(opt)
        elif not node:
            yield ""
        else:
            for head in walk(node[0]):
                for tail in walk(node[1:]):
                    yield head + tail

    try:
        tree = parse(text or "")
    except SpinError:
        return [text or ""]
    return list(islice(walk(tree), limit))


# --------------------------------------------------------------------- mô tả, giá
BULLET_RE = re.compile(r"^\s*([-+*•●◦▪▫■□✓✔✅☑➤➢►▶→⭐🌿🍃🌱✨🔸🔹]|\d+[.)])\s*\S")


def shuffle_bullets(text: str, rng: random.Random) -> str:
    """Đảo thứ tự trong từng cụm dòng gạch đầu dòng liền nhau (≥ 3 dòng). Danh sách đánh số thì giữ nguyên."""
    lines = (text or "").split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if BULLET_RE.match(lines[i]):
            j = i
            while j < len(lines) and BULLET_RE.match(lines[j]):
                j += 1
            block = lines[i:j]
            numbered = any(re.match(r"^\s*\d+[.)]", x) for x in block)
            if len(block) >= 3 and not numbered:
                block = block[:]
                rng.shuffle(block)
            out.extend(block)
            i = j
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


def vary_price(price: int | None, pct: float, round_to: int, rng: random.Random) -> int | None:
    """Giá ± pct% ngẫu nhiên, làm tròn tới round_to đồng (không thấp hơn 1 bước làm tròn)."""
    if not price or pct <= 0:
        return price
    step = max(1, int(round_to or 1))
    v = price * (1 + rng.uniform(-pct, pct) / 100)
    v = int(round(v / step)) * step
    return max(step, v)


# --------------------------------------------------------------------- áp dụng cho một lượt
@dataclass
class Variation:
    spin: bool = True              # dùng mẫu {a|b}
    shuffle_bullets: bool = True   # đảo thứ tự dòng gạch đầu dòng trong mô tả
    price_pct: float = 0.0         # giá chênh ± % (0 = giữ nguyên)
    price_round: int = 1000        # làm tròn giá (đồng)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict | None) -> Variation:
        names = {f.name for f in fields(cls)}
        try:
            return cls(**{k: v for k, v in (d or {}).items() if k in names})
        except TypeError:
            return cls()


OFF = Variation(spin=False, shuffle_bullets=False, price_pct=0.0)


def rng_for(product_id: int, profile_id: int, part: str) -> random.Random:
    """Bộ ngẫu nhiên cố định theo (sản phẩm, shop, phần nội dung)."""
    h = hashlib.sha256(f"{product_id}:{profile_id}:{part}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


def plain(text: str) -> str:
    """Bỏ mẫu: lấy cách viết đầu tiên của mỗi {a|b} (để hiển thị gọn trong bảng)."""
    try:
        tree = parse(text or "")
    except SpinError:
        return text or ""

    def first(node) -> str:
        if isinstance(node, str):
            return node
        if isinstance(node, Choice):
            return first(node[0])
        return "".join(first(x) for x in node)

    return first(tree)


def name_for(template: str, product_id: int, profile_id: int, var: Variation | None) -> str:
    var = var or Variation()
    if not var.spin:
        return plain(template).strip()
    return re.sub(r"\s+", " ", render(template, rng_for(product_id, profile_id, "name"))).strip()


def description_for(template: str, product_id: int, profile_id: int, var: Variation | None) -> str:
    var = var or Variation()
    text = render(template, rng_for(product_id, profile_id, "desc")) if var.spin else plain(template)
    if var.shuffle_bullets:
        text = shuffle_bullets(text, rng_for(product_id, profile_id, "bullets"))
    return text.strip()


def price_for(price: int | None, product_id: int, profile_id: int, var: Variation | None) -> int | None:
    var = var or Variation()
    return vary_price(price, var.price_pct, var.price_round, rng_for(product_id, profile_id, "price"))


# --------------------------------------------------------------------- theo sản phẩm
def content_index(count: int, product_id: int, profile_id: int, var: Variation | None) -> int:
    """Shop này dùng bộ tên / mô tả thứ mấy. Các shop liền nhau lần lượt dùng hết các bộ rồi mới lặp lại."""
    var = var or Variation()
    if count <= 1 or not var.spin:
        return 0
    return (product_id + profile_id) % count


def product_content(product, profile_id: int, var: Variation | None) -> tuple[str, str]:
    """(tên, mô tả) đăng lên một shop."""
    rows = product.contents()
    name, desc = rows[content_index(len(rows), product.id, profile_id, var)]
    return name_for(name, product.id, profile_id, var), description_for(desc, product.id, profile_id, var)
