"""Mã hóa mật khẩu proxy trước khi lưu vào database.

Trên Windows dùng DPAPI (CryptProtectData): chỉ đúng tài khoản Windows đã mã hóa
mới giải mã được. Vì vậy chép thư mục ``data`` sang máy khác thì mật khẩu proxy
sẽ không đọc được - hãy dùng "Xuất CSV" rồi "Nhập CSV" để chuyển máy.

Trên hệ điều hành khác (chỉ dùng khi phát triển/test) dữ liệu chỉ được mã base64,
KHÔNG an toàn.
"""

from __future__ import annotations

import base64
import sys

_DPAPI_PREFIX = "dpapi:"
_PLAIN_PREFIX = "b64:"


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _CRYPTPROTECT_UI_FORBIDDEN = 0x01

    def _blob_from(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
        buf = ctypes.create_string_buffer(data, len(data))
        return _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _blob_to_bytes(blob: _DataBlob) -> bytes:
        try:
            return ctypes.string_at(blob.pbData, blob.cbData)
        finally:
            _kernel32.LocalFree(blob.pbData)

    def _protect(data: bytes) -> bytes:
        blob_in, _keep = _blob_from(data)
        blob_out = _DataBlob()
        ok = _crypt32.CryptProtectData(
            ctypes.byref(blob_in), "app-shoppe", None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
        )
        if not ok:
            raise ctypes.WinError()
        return _blob_to_bytes(blob_out)

    def _unprotect(data: bytes) -> bytes:
        blob_in, _keep = _blob_from(data)
        blob_out = _DataBlob()
        ok = _crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None,
            _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out),
        )
        if not ok:
            raise ctypes.WinError()
        return _blob_to_bytes(blob_out)


class SecretError(Exception):
    pass


def encrypt(text: str | None) -> str:
    if not text:
        return ""
    raw = text.encode("utf-8")
    if sys.platform == "win32":
        return _DPAPI_PREFIX + base64.b64encode(_protect(raw)).decode("ascii")
    return _PLAIN_PREFIX + base64.b64encode(raw).decode("ascii")


def decrypt(stored: str | None) -> str:
    if not stored:
        return ""
    if stored.startswith(_DPAPI_PREFIX):
        if sys.platform != "win32":
            raise SecretError("Mật khẩu được mã hóa bằng DPAPI, chỉ giải mã được trên Windows.")
        try:
            raw = _unprotect(base64.b64decode(stored[len(_DPAPI_PREFIX):]))
        except OSError as exc:
            raise SecretError(
                "Không giải mã được mật khẩu proxy (dữ liệu được tạo trên máy/tài khoản Windows khác?)"
            ) from exc
        return raw.decode("utf-8")
    if stored.startswith(_PLAIN_PREFIX):
        return base64.b64decode(stored[len(_PLAIN_PREFIX):]).decode("utf-8")
    raise SecretError("Định dạng mật khẩu đã lưu không hợp lệ.")
