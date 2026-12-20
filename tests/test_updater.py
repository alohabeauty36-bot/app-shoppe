"""Test cập nhật phần mềm (không cần mạng: giả lập GitHub)."""

import io
import json
import shutil
import zipfile

import pytest

from app_shoppe import __version__, updater


# ---------------------------------------------------------------- tiện ích
def test_version_compare():
    assert updater.is_newer("v0.7.1", "0.7.0")
    assert updater.is_newer("1.0", "0.9.9")
    assert updater.is_newer("0.10.0", "0.9.0")
    assert not updater.is_newer("0.7.0", "0.7.0")
    assert not updater.is_newer("v0.6.9", "0.7")


def test_git_blob_sha_matches_git_and_ignores_crlf():
    # `printf 'hello\n' | git hash-object --stdin`
    assert updater.git_blob_sha(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"
    assert updater.git_blob_sha(b"hello\r\n") == "ce013625030ba8dba906f756967f9e9ca394464a"
    # file nhị phân giữ nguyên
    assert updater.git_blob_sha(b"\0\r\n") != updater.git_blob_sha(b"\0\n")


def test_local_differences(tmp_path):
    (tmp_path / "a.py").write_bytes(b"hello\n")
    (tmp_path / "b.py").write_bytes(b"old\n")
    tree = [
        {"path": "a.py", "type": "blob", "sha": updater.git_blob_sha(b"hello\n")},
        {"path": "b.py", "type": "blob", "sha": updater.git_blob_sha(b"new\n")},
        {"path": "c.py", "type": "blob", "sha": "x"},
        {"path": "pkg", "type": "tree", "sha": "y"},
        {"path": "data/app.db", "type": "blob", "sha": "z"},  # thư mục được bảo vệ: bỏ qua
    ]
    assert updater.local_differences(tmp_path, tree) == ["b.py", "c.py"]


def test_current_commit_from_git_and_state(tmp_path):
    assert updater.current_commit(tmp_path) == ""
    updater.write_state(tmp_path, commit="a" * 40)
    assert updater.current_commit(tmp_path) == "a" * 40
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("b" * 40 + "\n")
    assert updater.current_commit(tmp_path) == "b" * 40


# ---------------------------------------------------------------- giải nén
def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_extract_zip_finds_root(tmp_path):
    z = tmp_path / "u.zip"
    z.write_bytes(_zip({"app-shoppe-abc/run.py": b"x", "app-shoppe-abc/app_shoppe/__init__.py": b"y"}))
    root = updater.extract_zip(z, tmp_path / "out", "run.py")
    assert root.name == "app-shoppe-abc"
    assert (root / "app_shoppe" / "__init__.py").read_bytes() == b"y"


def test_extract_zip_rejects_path_traversal(tmp_path):
    z = tmp_path / "bad.zip"
    z.write_bytes(_zip({"../evil.py": b"x", "run.py": b""}))
    with pytest.raises(updater.UpdateError):
        updater.extract_zip(z, tmp_path / "out", "run.py")
    assert not (tmp_path / "evil.py").exists()


def test_extract_zip_bad_file(tmp_path):
    z = tmp_path / "broken.zip"
    z.write_bytes(b"not a zip")
    with pytest.raises(updater.UpdateError):
        updater.extract_zip(z, tmp_path / "out", "run.py")


# ---------------------------------------------------------------- cài bản mã nguồn
def _make_tree(root, files: dict[str, str]):
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")


@pytest.fixture
def app_and_new(tmp_path):
    app = tmp_path / "app"
    new = tmp_path / "new"
    _make_tree(app, {
        "run.py": "old run",
        "app_shoppe/__init__.py": "__version__ = '0.1'",
        "app_shoppe/old_module.py": "cũ",
        "app_shoppe/user_extra.py": "file người dùng tự thêm",
        "requirements.txt": "a\n",
        "data/app.db": "DỮ LIỆU",
        ".runtime/venv/python.exe": "py",
    })
    (app / "app_shoppe" / "__pycache__").mkdir()
    (app / "app_shoppe" / "__pycache__" / "x.pyc").write_bytes(b"pyc")
    updater.write_state(app, files=["run.py", "app_shoppe/__init__.py", "app_shoppe/old_module.py",
                                    "requirements.txt"])
    _make_tree(new, {
        "run.py": "new run",
        "app_shoppe/__init__.py": "__version__ = '0.2'",
        "app_shoppe/new_module.py": "mới",
        "app_shoppe/assets/app.png": "png",
        "requirements.txt": "a\n",
        "data/app.db": "KHÔNG ĐƯỢC GHI ĐÈ",
    })
    return app, new


def test_apply_source_update(app_and_new, tmp_path):
    app, new = app_and_new
    backups = tmp_path / "updates"
    res = updater.apply_source_update(new, app, backups, commit="c" * 40, version="0.2", changes=["Sửa lỗi"])

    assert (app / "run.py").read_text() == "new run"
    assert (app / "app_shoppe" / "new_module.py").read_text(encoding="utf-8") == "mới"
    assert (app / "app_shoppe" / "assets" / "app.png").exists()
    # file đã bị xóa khỏi bản mới (có trong danh sách lần trước) thì xóa; file lạ thì giữ
    assert not (app / "app_shoppe" / "old_module.py").exists()
    assert (app / "app_shoppe" / "user_extra.py").exists()
    # dữ liệu và môi trường chạy không bị đụng tới
    assert (app / "data" / "app.db").read_text(encoding="utf-8") == "DỮ LIỆU"
    assert (app / ".runtime" / "venv" / "python.exe").exists()
    assert not (app / "app_shoppe" / "__pycache__").exists()

    assert res.requirements_changed is False
    assert res.deleted == 1
    assert (res.backup_dir / "run.py").read_text() == "old run"
    assert (res.backup_dir / "app_shoppe" / "old_module.py").exists()

    state = json.loads((app / updater.STATE_FILE).read_text(encoding="utf-8"))
    assert state["commit"] == "c" * 40
    assert state["changes"] == ["Sửa lỗi"]
    assert state["previous_version"] == __version__
    assert "data/app.db" not in state["files"]
    assert updater.current_commit(app) == "c" * 40


def test_apply_detects_requirements_change(app_and_new, tmp_path):
    app, new = app_and_new
    (new / "requirements.txt").write_text("a\nb\n")
    res = updater.apply_source_update(new, app, tmp_path / "updates")
    assert res.requirements_changed is True


def test_apply_rolls_back_on_error(app_and_new, tmp_path, monkeypatch):
    app, new = app_and_new
    real_copy = shutil.copyfile
    calls = {"n": 0}

    def flaky(src, dst, *a, **kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise PermissionError("file đang bị khóa")
        return real_copy(src, dst, *a, **kw)

    monkeypatch.setattr(updater.shutil, "copyfile", flaky)
    with pytest.raises(updater.UpdateError):
        updater.apply_source_update(new, app, tmp_path / "updates")
    assert (app / "run.py").read_text() == "old run"
    assert (app / "app_shoppe" / "__init__.py").read_text() == "__version__ = '0.1'"
    assert (app / "app_shoppe" / "old_module.py").exists()
    assert not (app / "app_shoppe" / "new_module.py").exists()


def test_apply_refuses_incomplete_download(tmp_path):
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "run.py").write_text("x")
    with pytest.raises(updater.UpdateError):
        updater.apply_source_update(tmp_path / "new", tmp_path, tmp_path / "updates")


def test_prune_backups(tmp_path):
    for i in range(6):
        (tmp_path / f"backup_2026010{i}_000000").mkdir()
    updater._prune_backups(tmp_path)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert len(left) == updater.KEEP_BACKUPS and left[-1] == "backup_20260105_000000"


# ---------------------------------------------------------------- kiểm tra bản mới (giả lập GitHub)
class FakeResp:
    def __init__(self, data=None, text="", status=200, headers=None):
        self._data, self.text, self.status_code, self.headers = data, text, status, headers or {}

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, params=None, **kw):
        self.calls.append(url)
        for key, resp in self.routes.items():
            if key in url:
                return resp
        return FakeResp(status=404)


def _commits(*shas):
    return [{"sha": s, "commit": {"message": f"Thay đổi {s[:3]}\n\nchi tiết", "committer": {"date": "2026-12-17T01:00:00Z"}}}
            for s in shas]


def test_check_source_known_commit(tmp_path):
    updater.write_state(tmp_path, commit="b" * 40)
    (tmp_path / "run.py").write_bytes(b"old\n")
    tree = {"tree": [{"path": "run.py", "type": "blob", "sha": updater.git_blob_sha(b"new\n")}]}
    s = FakeSession({"/commits": FakeResp(_commits("c" * 40, "d" * 40, "b" * 40, "a" * 40)),
                     "__init__.py": FakeResp(text='__version__ = "9.9.9"'), "/git/trees/": FakeResp(tree)})
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert info.available and info.latest_version == "9.9.9"
    assert info.changes == ["Thay đổi ccc", "Thay đổi ddd"]
    assert info.download_url.endswith("/" + "c" * 40)
    assert info.note == ""


def test_check_source_stale_git_folder_after_update(tmp_path):
    """App là bản git clone, đã cập nhật bằng nút trong app: .git còn commit cũ nhưng file đã mới."""
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text("a" * 40 + "\n")
    (tmp_path / "run.py").write_bytes(b"new\n")
    tree = {"tree": [{"path": "run.py", "type": "blob", "sha": updater.git_blob_sha(b"new\n")}]}
    s = FakeSession({"/commits": FakeResp(_commits("c" * 40, "a" * 40)), "__init__.py": FakeResp(text=""),
                     "/git/trees/": FakeResp(tree)})
    updater.write_state(tmp_path, commit="c" * 40)       # ghi lúc cài bản mới qua nút Cập nhật
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert not info.available and not any("/git/trees" in c for c in s.calls)

    (tmp_path / updater.STATE_FILE).unlink()               # không có ghi chép: so file, file giống -> không báo
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert not info.available and info.current_commit == "c" * 40


def test_check_source_up_to_date(tmp_path):
    updater.write_state(tmp_path, commit="c" * 40)
    s = FakeSession({"/commits": FakeResp(_commits("c" * 40)), "__init__.py": FakeResp(text="")})
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert not info.available and info.changes == []


def test_check_source_unknown_commit_compares_files(tmp_path):
    (tmp_path / "run.py").write_bytes(b"hello\n")
    tree = {"tree": [{"path": "run.py", "type": "blob", "sha": updater.git_blob_sha(b"hello\n")}]}
    s = FakeSession({"/commits": FakeResp(_commits("e" * 40)), "__init__.py": FakeResp(text=""),
                     "/git/trees/": FakeResp(tree)})
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert not info.available
    assert updater.current_commit(tmp_path) == "e" * 40  # ghi nhớ để lần sau không phải so file

    (tmp_path / updater.STATE_FILE).unlink()
    (tmp_path / "run.py").write_bytes(b"changed\n")
    info = updater.check_for_update(tmp_path, s, mode="source")
    assert info.available and info.changed_files == 1


def test_check_release(tmp_path):
    rel = {"tag_name": "v99.0.0", "body": "- Thêm A\n- Sửa B", "published_at": "2026-12-17T01:00:00Z",
           "assets": [{"name": updater.RELEASE_ASSET, "browser_download_url": "https://x/AppShoppe-windows.zip"}]}
    info = updater.check_for_update(tmp_path, FakeSession({"/releases/latest": FakeResp(rel)}), mode="frozen")
    assert info.available and info.latest_version == "99.0.0" and info.changes == ["Thêm A", "Sửa B"]
    rel["tag_name"] = "v0.0.1"
    info = updater.check_for_update(tmp_path, FakeSession({"/releases/latest": FakeResp(rel)}), mode="frozen")
    assert not info.available


def test_check_rate_limited_message(tmp_path):
    s = FakeSession({"/commits": FakeResp(status=403, headers={"X-RateLimit-Remaining": "0"})})
    with pytest.raises(updater.UpdateError, match="giới hạn"):
        updater.check_for_update(tmp_path, s, mode="source")


# ---------------------------------------------------------------- script khởi động lại
def test_restart_scripts_quote_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_SHOPPE_DATA", str(tmp_path / "data"))
    app = tmp_path / "Phần mềm của Lan's"
    src = updater.restart_script_source(1234, app, use_run_bat=True, show_console=True)
    assert "Wait-Process -Id 1234" in src
    assert "Lan''s" in src and "RUN.bat" in src and "--after-update" in src and "-WindowStyle Normal" in src
    py = updater.restart_script_source(1234, app, use_run_bat=False, show_console=False)
    assert "run.py" in py and "--after-update" in py
    frozen = updater.restart_script_frozen(99, tmp_path / "staging" / "AppShoppe", app, "AppShoppe.exe")
    assert "robocopy" in frozen and "AppShoppe.exe" in frozen and "Lan''s" in frozen


def test_check_source_never_offers_older_main(tmp_path, monkeypatch):
    """Đang chạy bản thử mới hơn nhánh main: không mời cập nhật ngược về bản cũ."""
    sha = "c" * 40
    (tmp_path / "run.py").write_text("moi")
    session = FakeSession({"/commits": FakeResp([{"sha": sha, "commit": {"message": "cu", "committer": {}}}]),
                           "__init__.py": FakeResp(text='__version__ = "0.0.1"'),
                           "/git/trees/": FakeResp({"tree": [{"path": "run.py", "type": "blob", "sha": "x" * 40,
                                                              "size": 3}]})})
    info = updater.check_for_update(tmp_path, session, mode="source")
    assert info.older and not info.available and info.current_commit == ""
