import random
from pathlib import Path

import pytest
from PIL import Image

from app_shoppe import images as imgs


def _img(path: Path, size=(1600, 1200), color=(30, 120, 200), noise=False) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if noise:
        im = Image.effect_noise(size, 120).convert("RGB")  # ảnh nhiễu khó nén -> file lớn
    else:
        im = Image.new("RGB", size, color)
    im.save(path, quality=100)
    return str(path)


def _frame(path: Path, size=1000, border=60, alpha=True) -> str:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0) if alpha else (255, 255, 255, 255))
    for x in range(size):
        for y in list(range(border)) + list(range(size - border, size)):
            im.putpixel((x, y), (255, 0, 0, 255))
    im.save(path)
    return str(path)


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))


def test_pick_images_random_and_distinct(tmp_path):
    for i in range(3):
        _img(tmp_path / "dai_dien" / f"c{i}.jpg")
    for i in range(12):
        _img(tmp_path / "khac" / f"g{i}.jpg")
    seen_cover = set()
    for seed in range(20):
        plan = imgs.pick_images(str(tmp_path / "dai_dien"), str(tmp_path / "khac"), random.Random(seed))
        assert len(plan.sources) == 9
        assert len(set(plan.gallery)) == 8
        assert Path(plan.cover).parent.name == "dai_dien"
        seen_cover.add(plan.cover)
    assert len(seen_cover) > 1  # ảnh đại diện thật sự ngẫu nhiên


def test_pick_images_same_folder_excludes_cover(tmp_path):
    for i in range(9):
        _img(tmp_path / "chung" / f"{i}.jpg")
    plan = imgs.pick_images(str(tmp_path / "chung"), str(tmp_path / "chung"), random.Random(1))
    assert plan.cover not in plan.gallery and len(set(plan.sources)) == 9
    (tmp_path / "chung" / "8.jpg").unlink()
    with pytest.raises(imgs.ImageError, match="ít nhất 8"):
        imgs.pick_images(str(tmp_path / "chung"), str(tmp_path / "chung"), random.Random(1))


def test_pick_images_errors(tmp_path):
    _img(tmp_path / "khac" / "1.jpg")
    with pytest.raises(imgs.ImageError, match="đại diện"):
        imgs.pick_images(str(tmp_path / "trong"), str(tmp_path / "khac"))
    _img(tmp_path / "dd" / "a.jpg")
    with pytest.raises(imgs.ImageError, match="hiện có 1"):
        imgs.pick_images(str(tmp_path / "dd"), str(tmp_path / "khac"))


def test_process_square_frame_and_size(tmp_path):
    src = _img(tmp_path / "big.jpg", size=(4000, 3000), noise=True)
    assert Path(src).stat().st_size > imgs.MAX_BYTES  # ảnh gốc > 2MB
    frame = _frame(tmp_path / "khung.png")
    out = imgs.process_image(src, tmp_path / "out.jpg", frame)
    assert out.bytes <= imgs.MAX_BYTES and Path(out.path).stat().st_size == out.bytes
    with Image.open(out.path) as im:
        assert im.size[0] == im.size[1] == out.side <= imgs.MAX_SIDE
        assert im.format == "JPEG"
        r, g, b = im.getpixel((out.side // 2, 5))  # viền khung màu đỏ
        assert r > 200 and g < 60 and b < 60


def test_process_keeps_center_and_upscales_small(tmp_path):
    # ảnh dọc nhỏ: trên đỏ - giữa xanh - dưới đỏ, cắt vuông phải giữ phần giữa
    im = Image.new("RGB", (300, 600), (255, 0, 0))
    for x in range(300):
        for y in range(150, 450):
            im.putpixel((x, y), (0, 200, 0))
    im.save(tmp_path / "doc.png")
    out = imgs.process_image(str(tmp_path / "doc.png"), tmp_path / "o.jpg")
    with Image.open(out.path) as res:
        assert res.size == (imgs.MIN_SIDE, imgs.MIN_SIDE)
        r, g, _ = res.getpixel((imgs.MIN_SIDE // 2, imgs.MIN_SIDE // 2))
        assert g > 150 and r < 80


def test_frame_problems(tmp_path):
    assert imgs.frame_problems("") == ([], [])
    assert imgs.frame_problems(str(tmp_path / "khong_co.png"))[0]
    _, warns = imgs.frame_problems(_frame(tmp_path / "dac.png", alpha=False))
    assert any("trong suốt" in w for w in warns)
    Image.new("RGBA", (1000, 600), (0, 0, 0, 0)).save(tmp_path / "ngang.png")
    _, warns = imgs.frame_problems(str(tmp_path / "ngang.png"))
    assert any("không vuông" in w for w in warns)
    (tmp_path / "hong.png").write_bytes(b"not an image")
    assert imgs.frame_problems(str(tmp_path / "hong.png"))[0]


def test_prepare_images_nine_files(tmp_path):
    _img(tmp_path / "dd" / "a.png", size=(900, 1200))
    for i in range(10):
        _img(tmp_path / "sp" / f"{i}.jpg", color=(i * 20, 50, 100))
    plan = imgs.pick_images(str(tmp_path / "dd"), str(tmp_path / "sp"), random.Random(3),
                            _frame(tmp_path / "k.png"))
    res = imgs.prepare_images(plan, tmp_path / "out")
    names = sorted(Path(p).name for p in res.paths)
    assert names == ["01_dai_dien.jpg"] + [f"{i:02d}.jpg" for i in range(2, 10)]
    assert all(i.bytes <= imgs.MAX_BYTES for i in res.images)
    assert "a.png" in imgs.describe(res, plan)


def test_store_frame_relative(tmp_path):
    src = _frame(tmp_path / "khung shop.png", size=200)
    stored = imgs.store_frame(src)
    assert stored == "frames/khung shop.png"
    assert Path(imgs.frame_file(stored)).read_bytes() == Path(src).read_bytes()
    assert imgs.store_frame(src) == stored  # chọn lại cùng file không tạo bản sao
    assert imgs.preview_png(imgs.frame_file(stored))[:4] == b"\x89PNG"
