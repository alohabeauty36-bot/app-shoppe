import zipfile

import pytest

from app_shoppe import csv_io, secret
from app_shoppe.backup import backup
from app_shoppe.db import Database, Profile, duplicate_ip_ids, find_duplicate_proxies
from app_shoppe.proxy import Proxy, ProxyFormatError, parse_proxy


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1.2.3.4:8080", Proxy("http", "1.2.3.4", 8080)),
        ("1.2.3.4:8080:user:pa:ss", Proxy("http", "1.2.3.4", 8080, "user", "pa:ss")),
        ("user:p@ss@1.2.3.4:8080", Proxy("http", "1.2.3.4", 8080, "user", "p@ss")),
        ("http://u:p@proxy.vn:3128", Proxy("http", "proxy.vn", 3128, "u", "p")),
        ("socks5://1.2.3.4:1080", Proxy("socks5", "1.2.3.4", 1080)),
        ("socks5h://1.2.3.4:1080", Proxy("socks5", "1.2.3.4", 1080)),
        ("HTTP://1.2.3.4:80:u:p", Proxy("http", "1.2.3.4", 80, "u", "p")),
        ("http://u%40x:p%3A1@1.2.3.4:80", Proxy("http", "1.2.3.4", 80, "u@x", "p:1")),
        ("  ", None),
    ],
)
def test_parse_proxy(text, expected):
    assert parse_proxy(text) == expected


@pytest.mark.parametrize("text", ["1.2.3.4", "1.2.3.4:abc", "1.2.3.4:99999", "ftp://1.2.3.4:21",
                                  "1.2.3.4:80:user", "user@1.2.3.4:80"])
def test_parse_proxy_invalid(text):
    with pytest.raises(ProxyFormatError):
        parse_proxy(text)


def test_proxy_roundtrip_and_outputs():
    p = Proxy("http", "1.2.3.4", 8080, "u@x", "p:1/2")
    assert parse_proxy(p.to_text()) == p
    assert p.playwright_proxy() == {"server": "http://1.2.3.4:8080", "username": "u@x", "password": "p:1/2"}
    assert "***" in p.display() and "p:1/2" not in p.display()
    assert Proxy("socks5", "h", 1, "u", "p").browser_problem()
    assert Proxy("socks5", "h", 1).requests_proxies()["https"] == "socks5h://h:1"


def test_secret_roundtrip():
    assert secret.decrypt(secret.encrypt("mật khẩu")) == "mật khẩu"
    assert secret.encrypt("") == ""


def test_db_crud_and_duplicates(tmp_path):
    db = Database(tmp_path / "t.db")
    a = db.add_profile(Profile(name="A", group_name="G1", proxy=parse_proxy("1.1.1.1:80:u:p")))
    b = db.add_profile(Profile(name="B", proxy=parse_proxy("1.1.1.1:80:u:p")))
    c = db.add_profile(Profile(name="C", proxy=parse_proxy("1.1.1.1:80:u2:p")))
    assert a.folder == f"profile_{a.id:04d}"
    assert a.proxy.password == "p"
    dups = find_duplicate_proxies(db.list_profiles())
    assert sorted(next(iter(dups.values()))) == [a.id, b.id]  # C khác user -> không trùng

    db.save_check_result(a.id, True, "9.9.9.9", "VN", 120, "")
    db.save_check_result(c.id, True, "9.9.9.9", "VN", 90, "")
    assert sorted(duplicate_ip_ids(db.list_profiles())["9.9.9.9"]) == [a.id, c.id]

    # Đổi proxy -> xóa kết quả kiểm tra cũ
    a.proxy = parse_proxy("2.2.2.2:80")
    a = db.update_profile(a)
    assert a.check_ok is None and a.check_ip == ""
    # Sửa tên mà giữ proxy -> giữ kết quả
    c.name = "C2"
    c = db.update_profile(c)
    assert c.check_ok is True

    assert db.groups() == ["G1"]
    db.delete_profile(b.id)
    assert [p.name for p in db.list_profiles()] == ["A", "C2"]

    assert db.get_setting("browser_channel") == "chrome"
    db.set_setting("open_delay_sec", "5")
    assert db.get_int_setting("open_delay_sec") == 5
    db.close()


def test_csv_roundtrip(tmp_path):
    profiles = [
        Profile(name="Shop 1", group_name="Mỹ phẩm", staff="Lan", proxy=parse_proxy("1.2.3.4:80:u:p"),
                note="dòng 1\ndòng 2"),
        Profile(name="Shop 2", proxy=None),
    ]
    path = tmp_path / "x.csv"
    csv_io.write_csv(path, profiles, include_password=True)
    res = csv_io.read_csv(path)
    assert not res.errors
    assert [p.name for p in res.profiles] == ["Shop 1", "Shop 2"]
    assert res.profiles[0].proxy == profiles[0].proxy
    assert res.profiles[0].note == "dòng 1\ndòng 2"

    csv_io.write_csv(path, profiles, include_password=False)
    assert csv_io.read_csv(path).profiles[0].proxy.password == ""


def test_csv_semicolon_and_errors(tmp_path):
    path = tmp_path / "y.csv"
    path.write_text("Tên shop;Nhóm;Proxy\nA;G;1.2.3.4:80\n;G;\nB;G;bad-proxy\n", encoding="utf-8-sig")
    res = csv_io.read_csv(path)
    assert [p.name for p in res.profiles] == ["A"]
    assert len(res.errors) == 2

    tpl = tmp_path / "tpl.csv"
    csv_io.write_template(tpl)
    assert len(csv_io.read_csv(tpl).profiles) == 2


def test_backup_skips_cache(tmp_path):
    db = Database(tmp_path / "t.db")
    p = db.add_profile(Profile(name="A"))
    root = tmp_path / "profiles"
    (root / p.folder / "Default" / "Cache").mkdir(parents=True)
    (root / p.folder / "Default" / "Cache" / "big").write_bytes(b"x" * 100)
    (root / p.folder / "Default" / "Cookies").write_bytes(b"c")
    (root / p.folder / "SingletonLock").write_bytes(b"")
    zip_path = backup(db, root, [p.folder], tmp_path / "bk")
    names = zipfile.ZipFile(zip_path).namelist()
    assert "app.db" in names
    assert f"profiles/{p.folder}/Default/Cookies" in names
    assert not any("Cache" in n or "Singleton" in n for n in names)
    db.close()
