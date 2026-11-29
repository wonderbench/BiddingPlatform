"""密码哈希与 JWT。"""

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings


# bcrypt 只使用前 72 字节。4.x 静默截断，5.x 起超长直接抛 ValueError。
# 密码上限按字符计（72 字符），中文 3 字节/字，可远超 72 字节；
# 显式截断与 4.x 行为一致，已有长密码用户的哈希仍可校验。
_BCRYPT_MAX_BYTES = 72


def _bcrypt_input(password: str) -> bytes:
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    return bcrypt.hashpw(_bcrypt_input(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(_bcrypt_input(password), password_hash.encode("utf-8"))


def create_access_token(user_id: str, *, token_version: int = 0) -> str:
    settings = get_settings()
    expire = datetime.now(UTC) + timedelta(days=settings.JWT_EXPIRE_DAYS)
    payload = {"sub": user_id, "tv": int(token_version), "exp": expire}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> tuple[str, int]:
    """解析 JWT，返回 (user_id, token_version)；失败抛 jwt 异常。"""
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    subject = payload.get("sub")
    if not subject or not isinstance(subject, str):
        raise jwt.InvalidTokenError("missing sub")
    raw_tv = payload.get("tv", 0)
    try:
        token_version = int(raw_tv)
    except (TypeError, ValueError) as exc:
        raise jwt.InvalidTokenError("invalid tv") from exc
    return subject, token_version
