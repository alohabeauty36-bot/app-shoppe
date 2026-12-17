"""Vẽ icon App Shoppe (túi mua hàng + mũi tên đăng, xếp chồng = nhiều shop).

Chạy: python tools/make_icon.py  (cần: pip install cairocffi Pillow)
Ra: app_shoppe/assets/app.png (256px) và app.ico (16..256px).
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import cairocffi as cairo
from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "app_shoppe" / "assets"


def rounded_rect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


def bag(ctx, x, y, w, h, handle_w, stroke):
    """Thân túi (hình thang bo góc) + quai túi."""
    inset = w * 0.06
    r = w * 0.10
    ctx.new_path()
    ctx.move_to(x + inset + r, y)
    ctx.line_to(x + w - inset - r, y)
    ctx.line_to(x + w - r * 0.4, y + h - r)
    ctx.curve_to(x + w, y + h, x + w - r, y + h, x + w - r * 1.2, y + h)
    ctx.line_to(x + r * 1.2, y + h)
    ctx.curve_to(x + r, y + h, x, y + h, x + r * 0.4, y + h - r)
    ctx.close_path()
    ctx.fill()
    # quai túi
    cx = x + w / 2
    ctx.set_line_width(stroke)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.new_path()
    ctx.arc(cx, y + stroke * 0.3, handle_w / 2, math.pi, 2 * math.pi)
    ctx.stroke()


def draw(size: int) -> bytes:
    s = size / 256.0
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.scale(s, s)

    # nền: ô vuông bo góc, cam chuyển sắc
    pad = 8
    rounded_rect(ctx, pad, pad, 256 - 2 * pad, 256 - 2 * pad, 56)
    grad = cairo.LinearGradient(0, pad, 0, 256 - pad)
    grad.add_color_stop_rgb(0, 1.0, 0.50, 0.25)   # #FF8040
    grad.add_color_stop_rgb(1, 0.90, 0.24, 0.12)  # #E63D1F
    ctx.set_source(grad)
    ctx.fill_preserve()
    # viền sáng mảnh phía trên cho có chiều sâu
    hl = cairo.LinearGradient(0, pad, 0, 128)
    hl.add_color_stop_rgba(0, 1, 1, 1, 0.22)
    hl.add_color_stop_rgba(1, 1, 1, 1, 0.0)
    ctx.set_source(hl)
    ctx.fill()

    # túi phía sau (nhiều shop)
    ctx.set_source_rgba(1, 1, 1, 0.38)
    bag(ctx, 98, 66, 110, 114, 46, 13)
    # túi chính
    ctx.set_source_rgb(1, 1, 1)
    bag(ctx, 50, 94, 130, 130, 54, 15)

    # mũi tên đăng lên trong túi chính
    cx, top, bottom = 115, 128, 198
    ctx.set_source_rgb(0.93, 0.30, 0.15)
    ctx.set_line_width(16)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.move_to(cx, bottom)
    ctx.line_to(cx, top + 6)
    ctx.stroke()
    ctx.move_to(cx - 26, top + 28)
    ctx.line_to(cx, top + 2)
    ctx.line_to(cx + 26, top + 28)
    ctx.stroke()

    buf = io.BytesIO()
    surf.write_to_png(buf)
    return buf.getvalue()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = Image.open(io.BytesIO(draw(256))).convert("RGBA")
    big.save(OUT / "app.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [Image.open(io.BytesIO(draw(n))).convert("RGBA") for n in sizes]
    frames[-1].save(OUT / "app.ico", format="ICO", sizes=[(n, n) for n in sizes], append_images=frames[:-1])
    print("Đã tạo", OUT / "app.png", OUT / "app.ico")


if __name__ == "__main__":
    main()
