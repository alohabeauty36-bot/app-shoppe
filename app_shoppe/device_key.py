"""Khóa riêng của máy này, dùng để ký từng lượt gọi máy chủ (docs/API.md, mục Bảo mật).

Khóa riêng tạo trên máy, mã hóa bằng tài khoản Windows (secret.py), không bao giờ gửi đi. Máy chủ chỉ giữ khóa công
khai. Vì vậy ai lấy được mã phiên hay cả database của máy chủ cũng không gọi được API thay khách.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import secret

log = logging.getLogger(__name__)
SETTING = "device_key"
_ECDSA = ec.ECDSA(hashes.SHA256())


def message(method: str, path: str, query: str, timestamp: str, nonce: str, body: bytes) -> bytes:
    """Phần được ký. Máy chủ ghép lại y hệt từ lượt gọi nhận được, sửa một chữ là sai chữ ký."""
    return "\n".join([method, path, query, timestamp, nonce, hashlib.sha256(body).hexdigest()]).encode()


def verify(public: str, signature: str, data: bytes) -> bool:
    """Dùng cho máy chủ giả lập và kiểm tra bản đóng gói."""
    try:
        key = serialization.load_der_public_key(base64.b64decode(public))
        key.verify(base64.b64decode(signature), data, _ECDSA)
    except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, AttributeError):
        return False
    return True


class DeviceKey:
    def __init__(self, private: ec.EllipticCurvePrivateKey | None = None):
        self._private = private or ec.generate_private_key(ec.SECP256R1())
        self.public = base64.b64encode(self._private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()

    def headers(self, method: str, path: str, query: str, body: bytes, clock_offset: float = 0) -> dict[str, str]:
        timestamp, nonce = str(int(time.time() + clock_offset)), secrets.token_hex(16)
        sig = self._private.sign(message(method, path, query, timestamp, nonce, body), _ECDSA)
        return {"X-Timestamp": timestamp, "X-Nonce": nonce, "X-Signature": base64.b64encode(sig).decode()}

    # ---------------------------------------------------------------- lưu trên máy
    @classmethod
    def load(cls, db) -> DeviceKey:
        """Khóa đã lưu; chưa có hoặc không giải mã được (chép dữ liệu sang máy khác) thì tạo khóa mới."""
        stored = db.get_setting(SETTING)
        if stored:
            try:
                raw = base64.b64decode(secret.decrypt(stored))
                return cls(serialization.load_der_private_key(raw, password=None))
            except (secret.SecretError, ValueError, TypeError):
                log.warning("Không đọc được khóa của máy, tạo khóa mới. Cần đăng nhập lại.")
        key = cls()
        raw = key._private.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption())
        db.set_setting(SETTING, secret.encrypt(base64.b64encode(raw).decode()))
        return key
