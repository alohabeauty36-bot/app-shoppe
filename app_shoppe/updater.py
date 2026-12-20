"""Cập nhật phần mềm ngay trong app, lấy bản mới từ GitHub.

Hai cách cài được hỗ trợ:

* ``source``: chạy bằng RUN.bat / ``python run.py`` (mã nguồn tải từ GitHub).
  Bản mới = commit mới nhất trên nhánh ``main``. App tải zip mã nguồn, sao lưu các file
  sắp bị ghi đè vào ``data/updates/backup_...``, chép đè code (không đụng ``data``,
  ``.runtime``, ``.git``), rồi khởi động lại qua RUN.bat (RUN.bat tự cài thêm thư viện
  nếu ``requirements.txt`` đổi).
* ``frozen``: chạy bằng AppShoppe.exe (PyInstaller). Bản mới = Release mới nhất có số
  phiên bản lớn hơn. File .exe đang chạy thì không ghi đè được, nên app tải và giải nén
  sẵn, rồi một script PowerShell chờ app thoát hẳn mới chép đè và mở lại.

Module này không dùng Qt để test được dễ dàng.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import requests

from . import __version__, config, paths

log = logging.getLogger(__name__)

REPO = "alohabeauty36-bot/app-shoppe"
BRANCH = "main"
API = f"https://api.github.com/repos/{REPO}"
RAW = f"https://raw.githubusercontent.com/{REPO}"
CODELOAD = f"https://codeload.github.com/{REPO}/zip"
RELEASE_ASSET = "AppShoppe-windows.zip"
REPO_URL = f"https://github.com/{REPO}"

STATE_FILE = ".app_version.json"
# Thư mục (ở gốc app) không bao giờ bị chép đè / xóa khi cập nhật.
PROTECTED_TOP = {"data", ".runtime", ".git", ".venv", "venv", "build", "dist", ".pytest_cache", ".idea", ".vscode"}
KEEP_BACKUPS = 3
TIMEOUT = 20

Progress = Callable[[int, int], None]  # đã tải, tổng (0 = không rõ)


class UpdateError(Exception):
    """Lỗi cập nhật, thông báo đã viết sẵn cho người dùng."""


@dataclass
class UpdateInfo:
    mode: str                       # "source" | "frozen"
    available: bool
    current_version: str
    current_commit: str             # "" nếu không rõ
    latest_version: str
    latest_ref: str                 # sha commit (source) hoặc tên tag (frozen)
    latest_date: str = ""
    download_url: str = ""
    changes: list[str] = field(default_factory=list)
    changed_files: int | None = None
    note: str = ""
    older: bool = False             # bản trên GitHub cũ hơn bản đang chạy (đang chạy bản thử)
    sha256: str = ""                # mã kiểm tra file tải về (bản .exe lấy từ máy chủ)

    @property
    def latest_label(self) -> str:
        if self.mode == "source" and self.latest_ref:
            return f"{self.latest_version} ({self.latest_ref[:7]})"
        return self.latest_version

    @property
    def current_label(self) -> str:
        if self.current_commit:
            return f"{self.current_version} ({self.current_commit[:7]})"
        return self.current_version


@dataclass
class ApplyResult:
    files: int
    deleted: int
    requirements_changed: bool
    backup_dir: Path | None


# ====================================================================== tiện ích
def install_mode() -> str:
    return "frozen" if getattr(sys, "frozen", False) else "source"


def updates_dir() -> Path:
    path = paths.data_dir() / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def parse_version(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", text or "")
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(candidate: str, current: str) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def git_blob_sha(data: bytes) -> str:
    """SHA của file theo cách Git tính (file chữ được chuẩn hóa xuống dòng LF như trong repo)."""
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_state(app_dir: Path | None = None) -> dict:
    path = (app_dir or paths.app_dir()) / STATE_FILE
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_state(app_dir: Path, **values) -> None:
    state = read_state(app_dir)
    state.update(values)
    try:
        (app_dir / STATE_FILE).write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        log.warning("Không ghi được %s", STATE_FILE, exc_info=True)


def _git_head(app_dir: Path) -> str:
    """Commit đang checkout nếu thư mục app là một bản git clone."""
    git = app_dir / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref:"):
            ref = head[4:].strip()
            ref_file = git / ref
            if ref_file.exists():
                return ref_file.read_text(encoding="utf-8").strip()
            packed = (git / "packed-refs").read_text(encoding="utf-8")
            for line in packed.splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0]
            return ""
        return head if re.fullmatch(r"[0-9a-f]{40}", head) else ""
    except OSError:
        return ""


def current_commit(app_dir: Path | None = None) -> str:
    app_dir = app_dir or paths.app_dir()
    if (app_dir / ".git").exists():
        return _git_head(app_dir)
    return str(read_state(app_dir).get("commit", ""))


def known_commits(app_dir: Path | None = None) -> list[str]:
    """Các commit có thể là bản trên máy: commit ghi lúc cài qua nút Cập nhật, và commit của .git.

    Thư mục app là bản git clone mà cập nhật bằng nút trong app thì .git vẫn trỏ commit cũ
    (nút Cập nhật không đụng .git), nên phải xét cả hai.
    """
    app_dir = app_dir or paths.app_dir()
    out = []
    for c in (str(read_state(app_dir).get("commit", "")),
              _git_head(app_dir) if (app_dir / ".git").exists() else ""):
        if c and c not in out:
            out.append(c)
    return out


def _is_protected(rel: str) -> bool:
    parts = Path(rel).parts
    return not parts or parts[0] in PROTECTED_TOP or "__pycache__" in parts or rel == STATE_FILE \
        or ".." in parts or Path(rel).is_absolute()


def local_differences(app_dir: Path, tree: list[dict]) -> list[str]:
    """Các file trong cây GitHub mà bản trên máy thiếu hoặc khác nội dung."""
    diffs = []
    for entry in tree:
        if entry.get("type") != "blob" or _is_protected(entry["path"]):
            continue
        local = app_dir / entry["path"]
        try:
            if git_blob_sha(local.read_bytes()) != entry["sha"]:
                diffs.append(entry["path"])
        except OSError:
            diffs.append(entry["path"])
    return diffs


# ====================================================================== mạng
def _session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = f"AppShoppe/{__version__}"
    s.headers["Accept"] = "application/vnd.github+json"
    return s


def _get(session: requests.Session, url: str, **kw) -> requests.Response:
    try:
        resp = session.get(url, timeout=TIMEOUT, **kw)
    except requests.RequestException as exc:
        raise UpdateError(f"Không kết nối được GitHub. Kiểm tra mạng rồi thử lại.\n({exc.__class__.__name__})") from exc
    if resp.status_code == 403 and resp.headers.get("X-RateLimit-Remaining") == "0":
        reset = resp.headers.get("X-RateLimit-Reset")
        when = ""
        if reset and reset.isdigit():
            when = f" (sau {datetime.fromtimestamp(int(reset)):%H:%M})"
        raise UpdateError(f"GitHub tạm giới hạn số lần kiểm tra từ mạng của bạn. Thử lại sau{when}.")
    if resp.status_code == 404:
        raise UpdateError("Không tìm thấy bản mới trên GitHub. Nếu kho mã đã chuyển riêng tư, hãy cập nhật "
                          "bằng lệnh git pull trong thư mục app.")
    if resp.status_code >= 400:
        raise UpdateError(f"GitHub trả lỗi {resp.status_code}. Thử lại sau.")
    return resp


def _remote_version(session: requests.Session, ref: str) -> str:
    try:
        text = _get(session, f"{RAW}/{ref}/app_shoppe/__init__.py").text
    except UpdateError:
        return ""
    m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
    return m.group(1) if m else ""


def _first_line(message: str) -> str:
    return (message or "").strip().splitlines()[0] if (message or "").strip() else ""


def check_for_update(app_dir: Path | None = None, session: requests.Session | None = None,
                     mode: str | None = None) -> UpdateInfo:
    app_dir = app_dir or paths.app_dir()
    session = session or _session()
    mode = mode or install_mode()
    if mode == "frozen":
        return _check_api() if config.is_commercial() else _check_release(session)
    return _check_source(app_dir, session)


def _check_source(app_dir: Path, session: requests.Session) -> UpdateInfo:
    commits = _get(session, f"{API}/commits", params={"sha": BRANCH, "per_page": 30}).json()
    if not commits:
        raise UpdateError("Nhánh main trên GitHub chưa có commit nào.")
    latest = commits[0]
    sha = latest["sha"]
    date = (latest.get("commit", {}).get("committer") or {}).get("date", "")
    knowns = known_commits(app_dir)
    local = sha if sha in knowns else (knowns[0] if knowns else "")
    info = UpdateInfo(
        mode="source", available=False, current_version=__version__, current_commit=local,
        latest_version=_remote_version(session, sha) or "?", latest_ref=sha, latest_date=date,
        download_url=f"{CODELOAD}/{sha}",
    )
    if local == sha:
        return info

    messages = []
    found = False
    for c in commits:
        if c["sha"] in knowns:
            found = True
            break
        messages.append(_first_line(c.get("commit", {}).get("message", "")))

    # Commit trên máy khác bản mới nhất, hoặc chưa biết (vd tải ZIP bằng tay, .git cũ):
    # so từng file với GitHub rồi mới báo có bản mới, để không báo nhầm khi file đã giống hệt.
    tree = _get(session, f"{API}/git/trees/{sha}", params={"recursive": "1"}).json()
    diffs = local_differences(app_dir, tree.get("tree", []))
    info.changed_files = len(diffs)
    # Đang chạy bản thử mới hơn nhánh main: không mời "cập nhật" về bản cũ
    info.older = info.latest_version != "?" and is_newer(__version__, info.latest_version)
    info.available = bool(diffs) and not info.older
    if info.available:
        info.changes = messages if found else messages[:10]
        if not found:
            info.note = f"{len(diffs)} file trên máy khác bản mới nhất."
            if knowns and len(messages) == len(commits):
                info.note = "Bản trên máy đã cũ hơn 30 lần thay đổi. " + info.note
    elif not info.older:
        write_state(app_dir, commit=sha, version=info.latest_version)
        info.current_commit = sha
    return info


def _check_api() -> UpdateInfo:
    """Bản .exe giao cho khách: hỏi máy chủ của người bán (kho mã GitHub để riêng tư)."""
    from .account import ApiClient, ApiError
    from .library import direct_url

    try:
        data = ApiClient(config.api_url()).latest_app()
    except ApiError as exc:
        raise UpdateError(str(exc)) from exc
    version = str(data.get("version") or "").lstrip("vV")
    url, sha = str(data.get("url") or ""), str(data.get("sha256") or "").lower()
    if not re.search(r"\d", version):
        raise UpdateError("Máy chủ chưa có thông tin bản mới.")
    newer = is_newer(version, __version__)
    if newer:
        url = direct_url(url)
        if not config.is_safe_url(url) or not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise UpdateError("Máy chủ trả thiếu link tải https hoặc mã kiểm tra (sha256) của bản mới.")
    notes = data.get("notes")
    return UpdateInfo(mode="frozen", available=newer, current_version=__version__, current_commit="",
                      latest_version=version, latest_ref=version, latest_date=str(data.get("published_at") or ""),
                      download_url=url, changes=[str(n) for n in notes][:15] if isinstance(notes, list) else [],
                      sha256=sha)


def verify_sha256(path: Path, expected: str) -> None:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    if h.hexdigest() != expected:
        path.unlink(missing_ok=True)
        raise UpdateError("File tải về không khớp mã kiểm tra nên app không cài. Thử lại sau.")


def _check_release(session: requests.Session) -> UpdateInfo:
    rel = _get(session, f"{API}/releases/latest").json()
    tag = rel.get("tag_name", "")
    asset = next((a for a in rel.get("assets", []) if a.get("name") == RELEASE_ASSET), None)
    if asset is None:
        raise UpdateError(f"Bản phát hành {tag} chưa có file {RELEASE_ASSET}. Thử lại sau ít phút.")
    body = [ln.strip(" -*\t") for ln in (rel.get("body") or "").splitlines() if ln.strip(" -*\t")]
    return UpdateInfo(
        mode="frozen", available=is_newer(tag, __version__), current_version=__version__,
        current_commit="", latest_version=tag.lstrip("vV"), latest_ref=tag,
        latest_date=rel.get("published_at", ""), download_url=asset["browser_download_url"],
        changes=body[:15] or ([rel.get("name")] if rel.get("name") else []),
    )


def download(url: str, dest: Path, progress: Progress | None = None,
             session: requests.Session | None = None, cancelled: Callable[[], bool] | None = None) -> Path:
    session = session or _session()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with session.get(url, stream=True, timeout=TIMEOUT, headers={"Accept": "*/*"}) as resp:
            if resp.status_code >= 400:
                raise UpdateError(f"Tải bản mới thất bại (HTTP {resp.status_code}).")
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(tmp, "wb") as fh:
                for chunk in resp.iter_content(64 * 1024):
                    if cancelled and cancelled():
                        raise UpdateError("Đã hủy cập nhật.")
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except requests.RequestException as exc:
        tmp.unlink(missing_ok=True)
        raise UpdateError(f"Mất kết nối khi tải bản mới. Thử lại sau.\n({exc.__class__.__name__})") from exc
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dest)
    return dest


# ====================================================================== giải nén + cài
def extract_zip(zip_path: Path, dest: Path, marker: str) -> Path:
    """Giải nén an toàn, trả về thư mục chứa file ``marker`` (vd run.py, AppShoppe.exe)."""
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    try:
        with zipfile.ZipFile(zip_path) as zf:
            root = dest.resolve()
            for member in zf.infolist():
                target = (dest / member.filename).resolve()
                if root not in target.parents and target != root:
                    raise UpdateError("File cập nhật không hợp lệ (đường dẫn lạ).")
            zf.extractall(dest)
    except zipfile.BadZipFile as exc:
        raise UpdateError("File tải về bị hỏng. Thử cập nhật lại.") from exc
    found = sorted(dest.rglob(marker), key=lambda p: len(p.parts))
    if not found:
        raise UpdateError(f"File cập nhật không có {marker}.")
    return found[0].parent


def _list_files(root: Path) -> list[str]:
    out = []
    for p in root.rglob("*"):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            if not _is_protected(rel):
                out.append(rel)
    return sorted(out)


def apply_source_update(new_root: Path, app_dir: Path, backup_root: Path, commit: str = "",
                        version: str = "", changes: list[str] | None = None) -> ApplyResult:
    """Chép mã nguồn mới đè lên thư mục app. Lỗi giữa chừng thì trả lại như cũ."""
    for required in ("run.py", "app_shoppe/__init__.py"):
        if not (new_root / required).is_file():
            raise UpdateError(f"Bản tải về thiếu {required}, không cài.")
    if not os.access(app_dir, os.W_OK):
        raise UpdateError(f"Không có quyền ghi vào thư mục app:\n{app_dir}\n"
                          "Hãy chép app ra ổ D: hoặc thư mục Tài liệu rồi chạy lại.")

    files = _list_files(new_root)
    old_files = set(read_state(app_dir).get("files", []))
    to_delete = sorted(f for f in old_files - set(files)
                       if not _is_protected(f) and (app_dir / f).is_file())

    def same(rel: str) -> bool:
        a, b = app_dir / rel, new_root / rel
        return a.is_file() and a.stat().st_size == b.stat().st_size and a.read_bytes() == b.read_bytes()

    changed = [f for f in files if not same(f)]
    req_changed = "requirements.txt" in changed

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = backup_root / f"backup_{stamp}"
    created: list[Path] = []
    backed: list[str] = []
    try:
        for rel in changed + to_delete:
            src = app_dir / rel
            if src.is_file():
                dst = backup_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                backed.append(rel)
        for rel in changed:
            dst = app_dir / rel
            if not dst.exists():
                created.append(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(new_root / rel, dst)  # thời gian sửa mới -> Python biên dịch lại .pyc
        for rel in to_delete:
            (app_dir / rel).unlink()
    except OSError as exc:
        log.exception("Cài bản mới thất bại, đang trả lại bản cũ")
        for rel in backed:
            try:
                shutil.copy2(backup_dir / rel, app_dir / rel)
            except OSError:
                log.exception("Không trả lại được %s", rel)
        for p in created:
            p.unlink(missing_ok=True)
        raise UpdateError(f"Không chép được file mới (có thể file đang bị khóa):\n{exc}\n"
                          "Đã giữ nguyên bản cũ.") from exc

    for cache in (app_dir / "app_shoppe").rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    write_state(app_dir, commit=commit, version=version, files=files,
                installed_at=datetime.now().isoformat(timespec="seconds"),
                previous_version=__version__, changes=list(changes or [])[:15])
    _prune_backups(backup_root)
    return ApplyResult(len(changed), len(to_delete), req_changed, backup_dir if backed else None)


def _prune_backups(backup_root: Path) -> None:
    backups = sorted(p for p in backup_root.glob("backup_*") if p.is_dir())
    for old in backups[:-KEEP_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)


def cleanup_downloads() -> None:
    """Xóa file tải về / thư mục giải nén của lần cập nhật trước (giữ các bản sao lưu)."""
    root = updates_dir()
    for p in root.iterdir():
        if p.name.startswith("backup_") or p.suffix == ".log":
            continue
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)


# ====================================================================== khởi động lại
def _ps_quote(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _runtime_python() -> bool:
    """App đang chạy bằng Python trong thư mục .runtime do RUN.bat tạo."""
    runtime = (paths.app_dir() / ".runtime").resolve()
    try:
        return runtime in Path(sys.executable).resolve().parents
    except OSError:
        return False


def _gui_python() -> str:
    exe = Path(sys.executable)
    if os.name == "nt" and exe.name.lower() == "python.exe" and (exe.parent / "pythonw.exe").exists():
        return str(exe.parent / "pythonw.exe")
    return str(exe)


def restart_script_source(pid: int, app_dir: Path, use_run_bat: bool, show_console: bool) -> str:
    lines = _ps_header(pid)
    if use_run_bat:
        style = "Normal" if show_console else "Hidden"
        lines.append(f"Start-Process -FilePath {_ps_quote(app_dir / 'RUN.bat')} -ArgumentList '--after-update' "
                     f"-WorkingDirectory {_ps_quote(app_dir)} -WindowStyle {style}")
    else:
        run_py = '"' + str(app_dir / "run.py") + '"'
        lines.append(f"Start-Process -FilePath {_ps_quote(_gui_python())} "
                     f"-ArgumentList @({_ps_quote(run_py)}, '--after-update') -WorkingDirectory {_ps_quote(app_dir)}")
    return "\r\n".join(lines) + "\r\n"


def restart_script_frozen(pid: int, new_dir: Path, app_dir: Path, exe_name: str) -> str:
    log_file = updates_dir() / "update.log"
    lines = _ps_header(pid)
    lines += [
        f"$src = {_ps_quote(new_dir)}",
        f"$dst = {_ps_quote(app_dir)}",
        f"& robocopy $src $dst /E /R:10 /W:1 /NFL /NDL /NP /LOG+:{_ps_quote(log_file)} | Out-Null",
        "$code = $LASTEXITCODE",
        "if ($code -ge 8) {",
        "  Add-Type -AssemblyName System.Windows.Forms",
        "  [System.Windows.Forms.MessageBox]::Show('Cập nhật App Shoppe chưa xong (mã ' + $code + '). "
        "Hãy đóng mọi cửa sổ App Shoppe rồi cập nhật lại.', 'App Shoppe') | Out-Null",
        "}",
        f"Start-Process -FilePath (Join-Path $dst {_ps_quote(exe_name)}) -ArgumentList '--after-update' "
        "-WorkingDirectory $dst",
    ]
    return "\r\n".join(lines) + "\r\n"


def _ps_header(pid: int) -> list[str]:
    return [
        "$ErrorActionPreference = 'Continue'",
        f"try {{ Wait-Process -Id {int(pid)} -Timeout 180 -ErrorAction Stop }} catch {{ }}",
        "Start-Sleep -Milliseconds 800",
    ]


def launch_restart(script: str) -> None:
    """Chạy script PowerShell (đã ghi kèm BOM để đọc đúng đường dẫn tiếng Việt) ở chế độ ẩn."""
    path = updates_dir() / f"restart_{int(time.time())}.ps1"
    path.write_text(script, encoding="utf-8-sig")
    if os.name != "nt":
        raise UpdateError("Tự khởi động lại chỉ hỗ trợ Windows. Hãy mở lại app bằng tay.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(  # noqa: S603
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", str(path)],
        creationflags=flags, close_fds=True,
    )


# ====================================================================== cả quy trình
def install_update(info: UpdateInfo, progress: Callable[[str, int, int], None] | None = None,
                   cancelled: Callable[[], bool] | None = None) -> Callable[[], None]:
    """Tải + cài bản mới. Trả về hàm khởi động lại (gọi ngay trước khi thoát app).

    ``progress(giai_doan, da_xong, tong)``.
    """
    def report(stage: str, done: int = 0, total: int = 0) -> None:
        if progress:
            progress(stage, done, total)

    cleanup_downloads()
    root = updates_dir()
    zip_path = root / f"update_{(info.latest_ref or 'latest')[:12].replace('/', '_')}.zip"
    report("download", 0, 0)
    download(info.download_url, zip_path, lambda d, t: report("download", d, t), cancelled=cancelled)
    if cancelled and cancelled():
        raise UpdateError("Đã hủy cập nhật.")
    if info.sha256:
        verify_sha256(zip_path, info.sha256)
    report("extract")
    app_dir = paths.app_dir()
    pid = os.getpid()

    if info.mode == "frozen":
        exe_name = Path(sys.executable).name
        new_dir = extract_zip(zip_path, root / "staging", exe_name if exe_name.lower().endswith(".exe")
                              else "AppShoppe.exe")
        if not os.access(app_dir, os.W_OK):
            raise UpdateError(f"Không có quyền ghi vào thư mục app:\n{app_dir}")
        script = restart_script_frozen(pid, new_dir, app_dir, exe_name)
        report("ready")
        return lambda: launch_restart(script)

    new_root = extract_zip(zip_path, root / "staging", "run.py")
    report("install")
    result = apply_source_update(new_root, app_dir, root, commit=info.latest_ref,
                                 version=info.latest_version, changes=info.changes)
    log.info("Đã cài bản %s: %d file đổi, %d file xóa, thư viện đổi: %s",
             info.latest_label, result.files, result.deleted, result.requirements_changed)
    shutil.rmtree(root / "staging", ignore_errors=True)
    zip_path.unlink(missing_ok=True)
    use_run_bat = _runtime_python() and (app_dir / "RUN.bat").exists()
    if result.requirements_changed and not use_run_bat:
        log.warning("requirements.txt đã đổi: hãy tự cài thư viện (pip install -r requirements.txt)")
    script = restart_script_source(pid, app_dir, use_run_bat, show_console=result.requirements_changed)
    report("ready")
    return lambda: launch_restart(script)
