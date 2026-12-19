import pytest
from openpyxl import Workbook

from app_shoppe import products as prod
from app_shoppe.db import JOB_CANCELLED, JOB_FILLED, JOB_SAVED, Database


@pytest.mark.parametrize("text, grams", [
    ("100 gam", 100), ("100g", 100), ("100 gr", 100), ("0,5 kg", 500), ("1.5kg", 1500),
    ("1.000 g", 1000), (250, 250), (99.6, 100), ("Trọng lượng: 90 gram", 90), ("500mg", None),
    ("", None), ("abc", None), (0, None),
])
def test_parse_weight(text, grams):
    # 500mg = 0.5g -> làm tròn 0 -> không hợp lệ
    assert prod.parse_weight_grams(text) == grams


@pytest.mark.parametrize("text, dims", [
    ("10 x 15 x 5", (10, 15, 5)), ("10x15x5 cm", (10, 15, 5)), ("10*15*5", (10, 15, 5)),
    ("10 × 15 × 5", (10, 15, 5)), ("10,5 x 15 x 5", (11, 15, 5)), ("100 x 150 x 50 mm", (10, 15, 5)),
    ("10cm x 15cm x 5cm", (10, 15, 5)), ("10 x 15", None), ("", None), ("a x b x c", None),
])
def test_parse_dimensions(text, dims):
    assert prod.parse_dimensions_cm(text) == dims


@pytest.mark.parametrize("value, result", [
    ("150.000đ", 150000), ("150,000", 150000), (125000, 125000), (125000.0, 125000), ("", None), (None, None),
])
def test_parse_int(value, result):
    assert prod.parse_int(value) == result


def test_normalize_folder():
    assert prod.normalize_folder('"D:\\Anh\\SP 1"') == "D:\\Anh\\SP 1"
    assert prod.normalize_folder("file:///D:/Anh/SP%201") == "D:/Anh/SP 1"
    assert prod.normalize_folder("file:///home/u/anh") == "/home/u/anh"


def _make_images(folder, names):
    folder.mkdir(parents=True, exist_ok=True)
    for n in names:
        (folder / n).write_bytes(b"\x89PNG fake")
    return folder


def test_list_images_natural_order(tmp_path):
    f = _make_images(tmp_path / "a", ["10.jpg", "2.png", "1.JPG", "ghi_chu.txt", "3.webp"])
    assert [p.name for p in prod.list_images(str(f))] == ["1.JPG", "2.png", "10.jpg"]


def test_compose_and_validate(tmp_path):
    folder = _make_images(tmp_path / "img", [f"{i}.jpg" for i in range(12)])
    cover = _make_images(tmp_path / "dai_dien", ["a.jpg", "b.png"])
    p = prod.Product(name="Trà thảo mộc ABC hộp 30 gói", description="Mô tả", ingredients="Hoa cúc",
                     pack_spec="30 gói x 3 gam", image_folder=str(folder), weight_text="100 gam",
                     size_text="10x15x5", cover_folder=str(cover))
    assert p.full_description() == "Mô tả\n\nThành phần: Hoa cúc\nQuy cách: 30 gói x 3 gam"
    issues = prod.validate(p)
    assert not prod.has_errors(issues), issues
    msgs = " ".join(i.message for i in issues)
    assert "giá" in msgs
    assert not any("giá" in i.message for i in prod.validate(p, default_price=1000, default_stock=1))

    # Thiếu thư mục ảnh đại diện -> lỗi
    p.cover_folder = ""
    assert any("ảnh đại diện" in i.message for i in prod.validate(p) if i.level == "error")
    # Ít hơn 8 ảnh sản phẩm -> lỗi
    p.cover_folder = str(cover)
    few = _make_images(tmp_path / "it", [f"{i}.jpg" for i in range(7)])
    p.image_folder = str(few)
    assert any("cần ít nhất 8" in i.message for i in prod.validate(p) if i.level == "error")
    # Dùng chung 1 thư mục cho cả hai: cần 9 ảnh
    same = _make_images(tmp_path / "chung", [f"{i}.jpg" for i in range(8)])
    p.image_folder = p.cover_folder = str(same)
    assert any("cần ít nhất 9" in i.message for i in prod.validate(p) if i.level == "error")
    _make_images(same, ["8.jpg"])
    assert not prod.has_errors(prod.validate(p))

    bad = prod.Product(name="x" * 130, description="", image_folder=str(tmp_path / "khong_co"),
                       weight_text="nặng")
    errs = [i.message for i in prod.validate(bad) if i.level == "error"]
    assert len(errs) == 5  # tên dài, thiếu mô tả, thiếu thư mục đại diện, không thấy thư mục ảnh, trọng lượng


def test_read_excel_cover_column(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "TP", "QC", "Thư mục ảnh", "TL", "KT", "Giá", "Thư mục ảnh đại diện"])
    ws.append(["Sản phẩm có ảnh đại diện", "MT", "", "", "D:\\sp", "100", "1x1x1", 5000, "D:\\dai dien"])
    path = tmp_path / "c.xlsx"
    wb.save(path)
    p = prod.read_excel(path).products[0]
    assert (p.price, p.cover_folder, p.image_folder) == (5000, "D:\\dai dien", "D:\\sp")
    wb = Workbook()
    wb.active.append(["SP không tiêu đề", "MT", "TP", "QC", "D:\\x", "100", "1x1x1", 1, 2, "S", "D:\\dd"])
    wb.save(path)
    assert prod.read_excel(path).products[0].cover_folder == "D:\\dd"


def test_db_migrates_old_database(tmp_path):
    import sqlite3

    path = tmp_path / "cu.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE profiles (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            group_name TEXT NOT NULL DEFAULT '', staff TEXT NOT NULL DEFAULT '', proxy_scheme TEXT NOT NULL DEFAULT '',
            proxy_host TEXT NOT NULL DEFAULT '', proxy_port INTEGER NOT NULL DEFAULT 0, proxy_user TEXT NOT NULL DEFAULT '',
            proxy_pass_enc TEXT NOT NULL DEFAULT '', start_url TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '',
            folder TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, last_opened_at TEXT NOT NULL DEFAULT '',
            check_ok INTEGER, check_ip TEXT NOT NULL DEFAULT '', check_country TEXT NOT NULL DEFAULT '',
            check_latency INTEGER NOT NULL DEFAULT 0, check_error TEXT NOT NULL DEFAULT '',
            check_at TEXT NOT NULL DEFAULT '');
        INSERT INTO profiles (name, created_at) VALUES ('Shop cũ', '2026-12-01');
        CREATE TABLE products (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '', ingredients TEXT NOT NULL DEFAULT '', pack_spec TEXT NOT NULL DEFAULT '',
            image_folder TEXT NOT NULL DEFAULT '', weight_text TEXT NOT NULL DEFAULT '', size_text TEXT NOT NULL DEFAULT '',
            price INTEGER, stock INTEGER, sku TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        INSERT INTO products (name, created_at) VALUES ('SP cũ', '2026-12-01');
    """)
    con.commit()
    con.close()
    db = Database(path)
    prof = db.list_profiles()[0]
    assert prof.frame_path == ""
    prof.frame_path = "frames/k.png"
    assert db.update_profile(prof).frame_path == "frames/k.png"
    assert db.list_products()[0].cover_folder == ""
    assert db.list_products()[0].category == ""
    db.close()


def test_read_excel_with_header_and_hyperlink(tmp_path):
    folder = _make_images(tmp_path / "anh sp1", ["1.jpg"])
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "Thành phần", "Quy cách", "Thư mục ảnh", "Trọng lượng",
               "Kích thước", "Ghi chú nội bộ", "Giá", "Kho"])
    ws.append(["Sản phẩm một dài", "Mô tả 1", "TP1", "30 gói x 3 gam", "bấm vào đây", "100 gam",
               "10 x 15 x 5", "abc", "125.000", 50])
    ws["E2"].hyperlink = folder.as_uri()
    ws.append([None, None])
    ws.append(["", "thiếu tên"])
    ws.append(["Sản phẩm hai dài", "Mô tả 2", "", "", str(folder), 0.25, "1x2x3"])
    path = tmp_path / "sp.xlsx"
    wb.save(path)

    res = prod.read_excel(path)
    assert [p.name for p in res.products] == ["Sản phẩm một dài", "Sản phẩm hai dài"]
    assert len(res.errors) == 1 and "Dòng 4" in res.errors[0]
    p1, p2 = res.products
    assert prod.normalize_folder(p1.image_folder) == p1.image_folder
    assert len(p1.images()) == 1, p1.image_folder
    assert (p1.price, p1.stock, p1.weight_grams, p1.dimensions_cm) == (125000, 50, 100, (10, 15, 5))
    assert p2.price is None and p2.weight_text == "0.25" and p2.source_row == 5


def test_read_excel_positional_without_header(tmp_path):
    wb = Workbook()
    wb.active.append(["SP không tiêu đề", "MT", "TP", "QC", "D:\\x", "100", "1x1x1", 99000, 7, "SKU1"])
    path = tmp_path / "b.xlsx"
    wb.save(path)
    p = prod.read_excel(path).products[0]
    assert (p.price, p.stock, p.sku) == (99000, 7, "SKU1")


def test_template_roundtrip(tmp_path):
    path = tmp_path / "mau.xlsx"
    prod.write_template(path)
    res = prod.read_excel(path)
    assert len(res.products) == 1 and res.products[0].price == 125000 and res.products[0].sku == "TRA-ABC-30"


def test_db_products_and_jobs(tmp_path):
    db = Database(tmp_path / "t.db")
    p = db.add_product(prod.Product(name="A sản phẩm", description="d", weight_text="100 g", price=1000))
    assert db.get_product(p.id).price == 1000
    p.stock = 5
    db.update_product(p)
    assert db.list_products()[0].stock == 5

    j1 = db.create_job(p.id, 7, p.name, "Shop 7")
    j2 = db.create_job(p.id, 8, p.name, "Shop 8")
    db.update_job(j1, JOB_SAVED, "ok")
    db.update_job(j2, JOB_FILLED)
    assert db.saved_pairs() == {(p.id, 7)}
    db.interrupt_active_jobs()
    assert db.get_job(j2)["status"] == JOB_CANCELLED
    db.clear_finished_jobs()
    assert db.list_jobs() == []
    db.delete_product(p.id)
    assert db.list_products() == []
    db.close()


def test_db_steps(tmp_path):
    from app_shoppe.db import STEP_DEFS, STEP_ERROR, STEP_OK, STEP_PENDING, STEP_WARN

    db = Database(tmp_path / "s.db")
    j = db.create_job(1, 2, "SP", "Shop")
    db.init_steps(j)
    rows = db.list_steps(j)
    assert [r["key"] for r in rows] == [k for k, _ in STEP_DEFS] and rows[0]["status"] == STEP_PENDING
    db.set_step(j, "price", STEP_WARN, "2 ô", "xem ảnh", "/x/a.png")
    db.set_step(j, "price", STEP_WARN, "2 ô (lần 2)")  # không mất ảnh cũ
    db.set_step(j, "sku", STEP_ERROR, "không thấy")
    db.set_step(j, "name", STEP_OK)
    price = next(r for r in db.list_steps(j) if r["key"] == "price")
    assert price["screenshot"] == "/x/a.png" and price["detail"] == "2 ô (lần 2)"
    assert db.problem_counts() == {j: 2}
    db.update_job(j, "Lỗi")
    assert db.clear_finished_jobs() == ["/x/a.png"]
    assert db.list_steps(j) == []
    db.close()


@pytest.mark.parametrize("text, out", [("12", "12 tháng"), ("12 thang", "12 tháng"), ("6 tháng", "6 tháng"),
                                       ("1 năm", "12 tháng"), ("2 nam", "24 tháng"), ("", ""),
                                       ("Xem trên bao bì", "Xem trên bao bì")])
def test_normalize_shelf_life(text, out):
    assert prod.normalize_shelf_life(text) == out


def test_excel_detail_attributes_and_db(tmp_path):
    from openpyxl import Workbook

    from app_shoppe.db import Database

    path = tmp_path / "sp.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "Thành phần", "Quy cách", "Thư mục ảnh", "Trọng lượng", "Kích thước",
               "Xuất xứ", "Hạn sử dụng", "Thương hiệu", "Tên tổ chức chịu trách nhiệm sản xuất",
               "Địa chỉ tổ chức chịu trách nhiệm sản xuất"])
    ws.append(["Trà A hộp 30 gói", "Mô tả", "", "", "", "100 g", "", "Việt Nam", 12, "Trà Mộc Tâm",
               "Công ty Mộc Tâm", "Số 1 đường A"])
    wb.save(path)
    p = prod.read_excel(path).products[0]
    assert (p.brand, p.origin, p.shelf_life, p.maker_name, p.maker_address) == \
        ("Trà Mộc Tâm", "Việt Nam", "12", "Công ty Mộc Tâm", "Số 1 đường A")
    assert p.shopee_attributes()["Hạn sử dụng"] == "12 tháng"
    assert prod.Product(origin="VN").shopee_attributes("Trà Mộc Tâm")["Thương hiệu"] == "Trà Mộc Tâm"

    db = Database(tmp_path / "app.db")
    saved = db.get_product(db.add_product(p).id)
    assert saved.maker_address == "Số 1 đường A" and saved.brand == "Trà Mộc Tâm"


def test_template_has_detail_columns(tmp_path):
    path = tmp_path / "mau.xlsx"
    prod.write_template(path)
    p = prod.read_excel(path).products[0]
    assert p.brand == "Trà Mộc Tâm" and p.origin == "Việt Nam" and p.shelf_life == "12 tháng"
    assert p.maker_name and p.maker_address


def test_certificate_fields_excel_db_and_validation(tmp_path):
    from openpyxl import Workbook

    from app_shoppe.db import Database

    folder = tmp_path / "ct"
    folder.mkdir()
    (folder / "2_giay_phep.jpg").write_bytes(b"x")
    (folder / "1_hoa_don.pdf").write_bytes(b"x")
    (folder / "ghi_chu.txt").write_bytes(b"x")
    path = tmp_path / "sp.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "", "", "", "Trọng lượng", "", "Số chứng từ", "Tài liệu chứng từ"])
    ws.append(["Trà A hộp 30 gói", "Mô tả", "", "", "", "100 g", "", "HD-01", str(folder)])
    ws.append(["Trà B hộp 30 gói", "Mô tả", "", "", "", "100 g", "", "",
               f"{folder / '1_hoa_don.pdf'}; {folder / 'khong_co.png'}"])
    wb.save(path)
    a, b = prod.read_excel(path).products
    assert a.cert_number == "HD-01"
    assert [f.name for f in a.certificate_files()] == ["1_hoa_don.pdf", "2_giay_phep.jpg"]
    assert not [i for i in prod.validate_certificate(a)]
    msgs = " | ".join(i.message for i in prod.validate_certificate(b))
    assert "thiếu số chứng từ" in msgs and "khong_co.png" in msgs
    assert all(i.field == "certificate" for i in prod.validate_certificate(b))
    assert prod.validate_certificate(prod.Product()) == []

    db = Database(tmp_path / "app.db")
    saved = db.get_product(db.add_product(a).id)
    assert saved.cert_number == "HD-01" and saved.cert_files == str(folder)


@pytest.mark.parametrize("text,out", [
    ("Trà", "Trà"), ("tra", "Trà"), ("TRÀ", "Trà"), ("Cà phê", "Cà phê"), ("cafe", "Cà phê"),
    ("ca phe", "Cà phê"), ("Ngũ cốc", "Ngũ cốc"), ("ngu coc", "Ngũ cốc"), ("Khác", "Khác"), ("khac", "Khác"),
    ("", ""), ("bánh", ""),
])
def test_normalize_product_line(text, out):
    assert prod.normalize_product_line(text) == out


@pytest.mark.parametrize("name,out", [
    ("Trà thảo mộc ABC hộp 30 gói", "Trà"), ("Cà phê rang xay 500g", "Cà phê"), ("Cafe sữa hòa tan", "Cà phê"),
    ("Bột ngũ cốc dinh dưỡng", "Ngũ cốc"), ("Mật ong rừng 500ml", "Khác"), ("", "Khác"),
])
def test_guess_product_line(name, out):
    assert prod.guess_product_line(name) == out


def test_product_line_excel_template_and_db(tmp_path):
    from openpyxl import Workbook

    from app_shoppe.db import Database

    path = tmp_path / "mau.xlsx"
    prod.write_template(path)
    assert prod.read_excel(path).products[0].product_line == "Trà"

    path = tmp_path / "sp.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "", "", "", "Trọng lượng", "", "Dòng sản phẩm"])
    ws.append(["Cà phê hạt A 500g", "Mô tả", "", "", "", "500 g", "", ""])          # trống: đoán theo tên
    ws.append(["Hộp quà tết B", "Mô tả", "", "", "", "500 g", "", "ngu coc"])
    ws.append(["Trà C hộp 30 gói", "Mô tả", "", "", "", "100 g", "", "bánh kẹo"])   # không rõ: đoán + báo
    wb.save(path)
    res = prod.read_excel(path)
    assert [p.product_line for p in res.products] == ["Cà phê", "Ngũ cốc", "Trà"]
    assert any("bánh kẹo" in e for e in res.errors)

    db = Database(tmp_path / "app.db")
    saved = db.get_product(db.add_product(res.products[1]).id)
    assert saved.product_line == "Ngũ cốc"


def test_old_database_gets_product_line_from_name(tmp_path):
    import sqlite3

    from app_shoppe.db import Database

    path = tmp_path / "old.db"
    Database(path).close()
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE products DROP COLUMN product_line")
    con.execute("INSERT INTO products (name, created_at) VALUES ('Cà phê phin 250g', 'x'), ('Mật ong', 'x')")
    con.commit()
    con.close()
    db = Database(path)
    assert [p.product_line for p in db.list_products()] == ["Cà phê", "Khác"]


def test_shop_posts_log_survives_history_clear(tmp_path):
    import csv

    from app_shoppe.db import JOB_EXISTS, LOG_FILE, SHOP_EXISTS, SHOP_POSTED

    db = Database(tmp_path / "app.db")
    a = db.add_product(prod.Product(name="Trà A"))
    b = db.add_product(prod.Product(name="Trà B"))
    j1 = db.create_job(a.id, 1, a.name, "Shop 1")
    db.update_job(j1, JOB_SAVED, "Đã lưu")
    j2 = db.create_job(b.id, 1, b.name, "Shop 1")
    db.update_job(j2, JOB_EXISTS, "Shop đã có sản phẩm cùng tên")
    j3 = db.create_job(b.id, 2, b.name, "Shop 2")
    db.update_job(j3, JOB_CANCELLED)
    assert db.saved_pairs() == {(a.id, 1), (b.id, 1)}
    posts = db.shop_posts()
    assert posts[(a.id, 1)]["status"] == SHOP_POSTED and posts[(b.id, 1)]["status"] == SHOP_EXISTS

    db.clear_finished_jobs()                       # xóa lịch sử lượt đăng: nhật ký theo shop vẫn còn
    assert db.list_jobs() == [] and db.saved_pairs() == {(a.id, 1), (b.id, 1)}

    db.remove_shop_post(b.id, 1)
    assert db.saved_pairs() == {(a.id, 1)}
    rows = list(csv.reader((tmp_path / LOG_FILE).open(encoding="utf-8-sig")))
    assert rows[0][:4] == ["Thời gian", "Shop", "Sản phẩm", "Trạng thái"]
    assert [r[1:4] for r in rows[1:]] == [["Shop 1", "Trà A", "Đã đăng"], ["Shop 1", "Trà B", "Có sẵn trên shop"],
                                          ["Shop 1", "Trà B", "Bỏ đánh dấu (coi như chưa đăng)"]]
    db.close()
    assert Database(tmp_path / "app.db").saved_pairs() == {(a.id, 1)}   # mở lại: không chép lại cái đã bỏ


def test_old_saved_jobs_move_to_shop_log(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = Database(path)
    j = db.create_job(7, 3, "Trà C", "Shop 3")
    db.conn.execute("UPDATE post_jobs SET status=? WHERE id=?", (JOB_SAVED, j))
    db.conn.execute("DROP TABLE shop_posts")
    db.conn.execute("DELETE FROM settings WHERE key='shop_posts_migrated'")
    db.conn.commit()
    db.close()
    assert Database(path).saved_pairs() == {(7, 3)}
    sqlite3.connect(path).close()


@pytest.mark.parametrize("text, parts", [
    ("10 x 15 x 5", ("10", "15", "5", "cm")),
    ("10x15x5cm", ("10", "15", "5", "cm")),
    ("100 × 150 × 50 mm", ("100", "150", "50", "mm")),
    ("0,1 x 0,15 x 0,05 m", ("10", "15", "5", "cm")),
    ("10,5 * 15 * 5", ("10,5", "15", "5", "cm")),
    ("10 x 15", ("10", "15", "", "cm")),
    ("", ("", "", "", "cm")),
    (None, ("", "", "", "cm")),
])
def test_split_dimensions(text, parts):
    assert prod.split_dimensions(text) == parts


def test_compose_dimensions_roundtrip():
    assert prod.compose_dimensions("10", "15", "5") == "10 x 15 x 5"
    assert prod.compose_dimensions("100", "150", "50", "mm") == "100 x 150 x 50 mm"
    assert prod.compose_dimensions("", " ", "") == ""
    for text in ("10 x 15 x 5", "100 x 150 x 50 mm", "10,5 x 15 x 5"):
        assert prod.compose_dimensions(*prod.split_dimensions(text)) == text
        assert prod.parse_dimensions_cm(prod.compose_dimensions(*prod.split_dimensions(text))) == \
            prod.parse_dimensions_cm(text)


def make_mp4(path, seconds: float, pad: int = 2048, moov_last: bool = True, version: int = 0):
    """MP4 tối giản (ftyp + mdat + moov/mvhd) đủ để đọc độ dài."""
    import struct

    def box(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", 8 + len(body)) + kind + body

    timescale = 1000
    if version == 1:
        mvhd = bytes([1, 0, 0, 0]) + struct.pack(">QQIQ", 0, 0, timescale, int(seconds * timescale)) + b"\0" * 80
    else:
        mvhd = bytes([0, 0, 0, 0]) + struct.pack(">IIII", 0, 0, timescale, int(seconds * timescale)) + b"\0" * 80
    moov = box(b"moov", box(b"mvhd", mvhd))
    parts = [box(b"ftyp", b"isom\0\0\x02\0isomiso2mp41"), box(b"mdat", b"\0" * pad)]
    parts = parts + [moov] if moov_last else [parts[0], moov, parts[1]]
    from pathlib import Path
    Path(path).write_bytes(b"".join(parts))
    return Path(path)


def test_mp4_duration_and_check(tmp_path):
    assert abs(prod.mp4_duration(make_mp4(tmp_path / "a.mp4", 15.5)) - 15.5) < 0.01
    assert abs(prod.mp4_duration(make_mp4(tmp_path / "b.mp4", 42, moov_last=False, version=1)) - 42) < 0.01
    (tmp_path / "x.mp4").write_bytes(b"not a video")
    assert prod.mp4_duration(tmp_path / "x.mp4") is None
    assert prod.check_video(tmp_path / "a.mp4") == ""
    assert "tối thiểu" in prod.check_video(make_mp4(tmp_path / "short.mp4", 5))
    assert "tối đa 60" in prod.check_video(make_mp4(tmp_path / "long.mp4", 75))
    big = make_mp4(tmp_path / "big.mp4", 20, pad=31 * 1024 * 1024)
    assert "30MB" in prod.check_video(big)
    assert "hỏng" in prod.check_video(tmp_path / "x.mp4")


def test_scan_and_pick_video_random(tmp_path):
    import random

    folder = tmp_path / "video"
    folder.mkdir()
    for n in ("v1.mp4", "v2.mp4", "v3.MP4"):
        make_mp4(folder / n, 20)
    make_mp4(folder / "ngan.mp4", 3)
    (folder / "clip.mov").write_bytes(b"x")
    (folder / "ghi_chu.txt").write_text("x")
    good, bad = prod.scan_videos(str(folder))
    assert [f.name for f in good] == ["v1.mp4", "v2.mp4", "v3.MP4"]
    assert {f.name for f, _ in bad} == {"ngan.mp4", "clip.mov"}
    picks = {prod.pick_video(str(folder), random.Random(seed)).name for seed in range(40)}
    assert picks == {"v1.mp4", "v2.mp4", "v3.MP4"}          # chỉ chọn video hợp lệ, có ngẫu nhiên
    assert prod.pick_video(str(tmp_path / "khong_co")) is None
    p = prod.Product(name="x", video_folder=str(folder))
    msgs = " | ".join(i.message for i in prod.validate_video(p))
    assert "2 video sẽ bị bỏ qua" in msgs and all(i.level == "warn" for i in prod.validate_video(p))
    assert prod.validate_video(prod.Product(name="x")) == []


def test_video_folder_excel_and_db(tmp_path):
    from openpyxl import Workbook

    from app_shoppe.db import Database

    path = tmp_path / "sp.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "", "", "", "Trọng lượng", "", "Thư mục video"])
    ws.append(["Trà A hộp 30 gói", "Mô tả", "", "", "", "100 g", "", r"D:\Video\Tra A"])
    wb.save(path)
    p = prod.read_excel(path).products[0]
    assert p.video_folder.endswith("Tra A")
    tpl = tmp_path / "mau.xlsx"
    prod.write_template(tpl)
    assert prod.read_excel(tpl).products[0].video_folder.endswith("Tra ABC")
    db = Database(tmp_path / "app.db")
    assert db.get_product(db.add_product(p).id).video_folder == p.video_folder


@pytest.mark.parametrize("text, levels", [
    ("Thực phẩm và đồ uống > Đồ uống > Trà", ["Thực phẩm và đồ uống", "Đồ uống", "Trà"]),
    ("  Thực phẩm và đồ uống›Đồ uống  »  Trà ", ["Thực phẩm và đồ uống", "Đồ uống", "Trà"]),
    ("Trà", ["Trà"]),
    ("", []),
    (None, []),
])
def test_split_category(text, levels):
    assert prod.split_category(text) == levels
    assert prod.normalize_category(text) == " > ".join(levels)


def test_category_matches():
    cur = "Thực phẩm và đồ uống > Đồ uống > Trà"
    assert prod.category_matches(cur, "thuc pham va do uong > do uong > tra")
    assert prod.category_matches(cur, "Trà")                   # chỉ tên cấp cuối
    assert prod.category_matches(cur, "Đồ uống > Trà")         # thiếu cấp đầu
    assert not prod.category_matches(cur, "Trà thảo mộc")
    assert not prod.category_matches(cur, "Sắc đẹp > Đồ uống > Trà")
    assert not prod.category_matches("", "Trà") and not prod.category_matches(cur, "")


def test_category_excel_template_and_db(tmp_path):
    from app_shoppe.db import Database

    path = tmp_path / "mau.xlsx"
    prod.write_template(path)
    p = prod.read_excel(path).products[0]
    assert p.category == "Thực phẩm và đồ uống > Đồ uống > Trà"
    wb = Workbook()
    ws = wb.active
    ws.append(["Tên sản phẩm", "Mô tả", "Thành phần", "Quy cách", "Thư mục ảnh", "Trọng lượng", "Kích thước",
               "Ngành hàng"])
    ws.append(["Cà phê rang xay 500g", "", "", "", "", "500 g", "", "Thực phẩm và đồ uống>Đồ uống>Cà phê"])
    wb.save(tmp_path / "b.xlsx")
    q = prod.read_excel(tmp_path / "b.xlsx").products[0]
    assert q.category == "Thực phẩm và đồ uống > Đồ uống > Cà phê"
    db = Database(tmp_path / "app.db")
    saved = db.add_product(q)
    assert db.get_product(saved.id).category == q.category
    saved.category = ""
    assert db.update_product(saved).category == ""
