"""Mở/đóng Chrome cho từng profile bằng Playwright (launch_persistent_context).

Playwright chạy trên một luồng nền riêng với event loop asyncio. Giao diện gọi
``open_profile``/``close_profile`` và nhận kết quả qua các hàm callback (được
gọi từ luồng nền - phía giao diện tự chuyển về luồng chính bằng Qt signal).

Mỗi profile dùng một thư mục ``user_data_dir`` riêng, nên cookie/đăng nhập
Shopee của từng tài khoản được giữ lại giữa các lần mở.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

# Thứ tự thử trình duyệt: kênh người dùng chọn -> Edge (Windows luôn có) -> Chromium của Playwright.
CHANNEL_FALLBACKS = {
    "chrome": ["chrome", "msedge", "chromium"],
    "msedge": ["msedge", "chrome", "chromium"],
    "chromium": ["chromium", "chrome", "msedge"],
}
CHANNEL_LABELS = {"chrome": "Google Chrome", "msedge": "Microsoft Edge", "chromium": "Chromium (Playwright)"}


class BrowserError(Exception):
    pass


class BrowserManager:
    def __init__(
        self,
        on_opened: Callable[[int, str], None] | None = None,
        on_closed: Callable[[int], None] | None = None,
    ):
        self._on_opened = on_opened or (lambda pid, channel: None)
        self._on_closed = on_closed or (lambda pid: None)
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="playwright-loop", daemon=True)
        self._thread.start()
        self._pw = None
        self._contexts: dict[int, object] = {}
        self._busy: set[int] = set()  # đang mở hoặc đang đóng
        self._state_lock = threading.Lock()

    # ------------------------------------------------------------ luồng nền
    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self._loop)

    async def _ensure_playwright(self):
        if self._pw is None:
            from playwright.async_api import async_playwright

            self._pw = await async_playwright().start()
        return self._pw

    # ------------------------------------------------------------ trạng thái
    def is_open(self, profile_id: int) -> bool:
        with self._state_lock:
            return profile_id in self._contexts

    def is_busy(self, profile_id: int) -> bool:
        with self._state_lock:
            return profile_id in self._busy

    def open_ids(self) -> list[int]:
        with self._state_lock:
            return list(self._contexts)

    def get_context(self, profile_id: int):
        """Dành cho các bản sau (tự động điền form...). Chỉ dùng trong luồng nền."""
        with self._state_lock:
            return self._contexts.get(profile_id)

    def submit(self, coro) -> Future:
        """Chạy một coroutine trên luồng Playwright."""
        return self._submit(coro)

    def run_with_context(self, profile_id: int, fn) -> Future:
        """Chạy ``await fn(context)`` của profile đang mở trên luồng Playwright."""
        async def _run():
            with self._state_lock:
                context = self._contexts.get(profile_id)
            if context is None:
                raise BrowserError("Profile chưa mở.")
            return await fn(context)

        return self._submit(_run())

    # ------------------------------------------------------------ mở
    def open_profile(
        self,
        profile_id: int,
        user_data_dir: Path,
        proxy: dict | None,
        start_url: str = "",
        channel: str = "chrome",
    ) -> Future:
        """Trả về Future; kết quả là tên kênh trình duyệt đã dùng."""
        with self._state_lock:
            if profile_id in self._contexts:
                raise BrowserError("Profile này đang mở rồi.")
            if profile_id in self._busy:
                raise BrowserError("Profile này đang được mở/đóng, chờ một chút.")
            self._busy.add(profile_id)
        return self._submit(self._open(profile_id, Path(user_data_dir), proxy, start_url, channel))

    async def _open(self, profile_id, user_data_dir: Path, proxy, start_url, channel) -> str:
        from playwright.async_api import Error as PlaywrightError

        try:
            pw = await self._ensure_playwright()
            user_data_dir.mkdir(parents=True, exist_ok=True)
            errors = []
            context = None
            used = ""
            for ch in CHANNEL_FALLBACKS.get(channel, [channel]):
                kwargs = dict(
                    user_data_dir=str(user_data_dir),
                    headless=False,
                    no_viewport=True,  # để cửa sổ co giãn như Chrome bình thường
                    # Playwright mặc định tắt extension; bật lại để cài được extension
                    # "Học thao tác" (chrome://extensions -> Tải tiện ích đã giải nén).
                    ignore_default_args=["--disable-extensions"],
                )
                if ch != "chromium":
                    kwargs["channel"] = ch
                if proxy:
                    kwargs["proxy"] = proxy
                try:
                    context = await pw.chromium.launch_persistent_context(**kwargs)
                    used = ch
                    break
                except PlaywrightError as exc:
                    msg = str(exc)
                    log.warning("Không mở được bằng %s: %s", ch, msg.splitlines()[0] if msg else exc)
                    errors.append((ch, msg))
                    # Lỗi không phải do thiếu trình duyệt (vd: profile đang bị khóa) -> dừng luôn.
                    if not _is_missing_browser(msg):
                        raise BrowserError(_friendly_launch_error(msg)) from None
            if context is None:
                raise BrowserError(
                    "Không tìm thấy trình duyệt. Hãy cài Google Chrome hoặc Microsoft Edge."
                )

            with self._state_lock:
                self._contexts[profile_id] = context
            context.on("close", lambda *_: self._handle_closed(profile_id))

            page = context.pages[0] if context.pages else await context.new_page()
            if start_url:
                try:
                    await page.goto(start_url, wait_until="domcontentloaded", timeout=60_000)
                except PlaywrightError as exc:
                    # Trình duyệt vẫn mở, chỉ là trang đầu chưa tải được (proxy chậm...).
                    log.warning("Profile %s: không tải được trang đầu: %s", profile_id, exc)
            self._on_opened(profile_id, used)
            return used
        finally:
            with self._state_lock:
                self._busy.discard(profile_id)

    def _handle_closed(self, profile_id: int) -> None:
        with self._state_lock:
            existed = self._contexts.pop(profile_id, None) is not None
        if existed:
            log.info("Profile %s đã đóng", profile_id)
            self._on_closed(profile_id)

    # ------------------------------------------------------------ đóng
    def close_profile(self, profile_id: int) -> Future:
        return self._submit(self._close(profile_id))

    async def _close(self, profile_id: int) -> None:
        with self._state_lock:
            context = self._contexts.get(profile_id)
        if context is None:
            return
        try:
            await context.close()
        except Exception as exc:  # trình duyệt có thể đã tự tắt
            log.warning("Lỗi khi đóng profile %s: %s", profile_id, exc)
        self._handle_closed(profile_id)

    def shutdown(self, timeout: float = 20.0) -> None:
        """Đóng tất cả trình duyệt và dừng luồng nền."""
        async def _all():
            for pid in list(self._contexts):
                await self._close(pid)
            if self._pw is not None:
                await self._pw.stop()
                self._pw = None

        try:
            self._submit(_all()).result(timeout=timeout)
        except Exception as exc:
            log.warning("Lỗi khi tắt Playwright: %s", exc)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)


def _is_missing_browser(msg: str) -> bool:
    low = msg.lower()
    return any(
        s in low
        for s in (
            "executable doesn't exist",
            "is not found at",
            "chromium distribution",
            "not installed",
            "run \"playwright install",
            "please install",
        )
    )


def _friendly_launch_error(msg: str) -> str:
    low = msg.lower()
    if "user data directory is already in use" in low or "processsingleton" in low or "profile appears to be in use" in low:
        return "Thư mục profile đang được một cửa sổ trình duyệt khác dùng. Hãy đóng cửa sổ đó rồi thử lại."
    first = msg.strip().splitlines()[0] if msg.strip() else msg
    return f"Không mở được trình duyệt: {first[:300]}"
