"""bcrypt 5 起超过 72 字节直接报错：长中文密码仍须可设置、可登录，且 4.x 时代的哈希仍可校验。"""

from __future__ import annotations

from app.domains.auth.security import hash_password, verify_password

# 35 个字符、99 字节：在 72 字符上限内，但超过 bcrypt 的 72 字节
LONG_CN_PASSWORD = "标书密码" * 8 + "Ab1"

# 由 bcrypt 4.3.0（静默截断到 72 字节）对 LONG_CN_PASSWORD 生成
BCRYPT4_HASH = "$2b$04$VfUwoXWjbpAprM9lllJSH.ueFpo3sIz58CqUPS4bmuUadgioszX7O"


def test_long_multibyte_password_hash_and_verify() -> None:
    assert len(LONG_CN_PASSWORD.encode("utf-8")) > 72
    hashed = hash_password(LONG_CN_PASSWORD)
    assert verify_password(LONG_CN_PASSWORD, hashed)
    # 前 72 字节内不同 → 校验失败
    assert not verify_password("X" + LONG_CN_PASSWORD[1:], hashed)
    # 仅 72 字节之后不同 → 视为同一密码（bcrypt 固有限制，与 4.x 一致）
    assert verify_password(LONG_CN_PASSWORD[:-1] + "X", hashed)


def test_hash_created_by_bcrypt4_still_verifies() -> None:
    assert verify_password(LONG_CN_PASSWORD, BCRYPT4_HASH)
    assert not verify_password("错误密码" + LONG_CN_PASSWORD[4:-10], BCRYPT4_HASH)


def test_short_password_roundtrip() -> None:
    hashed = hash_password("Passw0rd1")
    assert verify_password("Passw0rd1", hashed)
    assert not verify_password("Passw0rd2", hashed)
