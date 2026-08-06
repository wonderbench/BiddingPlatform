"""密钥加密与脱敏。"""

from app.core.crypto import decrypt_secret, encrypt_secret, mask_secret


def test_encrypt_roundtrip_and_mask() -> None:
    secret_key = "test-secret-key-for-fernet-derivation"
    plain = "sk-fake-api-key-9xyz"

    enc = encrypt_secret(plain, secret_key)
    assert enc != plain
    assert decrypt_secret(enc, secret_key) == plain

    hint = mask_secret(plain)
    assert hint == "****9xyz"
    assert plain not in hint
    assert "sk-fake" not in hint
