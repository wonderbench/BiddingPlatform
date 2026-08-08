"""凭证加密密钥派生 Fernet，用于 API Key / MinerU Token 落库加密。

调用方应传入 Settings.credential_encryption_key（与 JWT SECRET_KEY 分离）。
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


def _fernet_from_secret(secret_key: str) -> Fernet:
    digest = hashlib.sha256(secret_key.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_secret(plain: str, secret_key: str) -> str:
    return _fernet_from_secret(secret_key).encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_secret(encrypted: str, secret_key: str) -> str:
    try:
        return _fernet_from_secret(secret_key).decrypt(encrypted.encode("ascii")).decode("utf-8")
    except InvalidToken:
        raise ValueError("invalid encrypted secret") from None


def mask_secret(plain: str) -> str:
    if not plain:
        return ""
    if len(plain) <= 4:
        return "****"
    return f"****{plain[-4:]}"
