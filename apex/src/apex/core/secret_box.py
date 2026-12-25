"""Symmetric encryption of stored secrets (provider API keys).

Keys are Fernet keys; a comma-separated list enables rotation: the first key encrypts,
every key can decrypt.
"""

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class SecretBoxError(Exception):
    """Encryption is not configured, the key is malformed, or the ciphertext cannot be read."""


def _box(key: str) -> MultiFernet:
    parts = [p.strip() for p in (key or "").split(",") if p.strip()]
    if not parts:
        raise SecretBoxError("APEX_ENCRYPTION_KEY is not set")
    try:
        return MultiFernet([Fernet(p.encode()) for p in parts])
    except (ValueError, TypeError) as e:
        raise SecretBoxError("APEX_ENCRYPTION_KEY is not a valid Fernet key") from e


def is_configured(key: str) -> bool:
    """True if ``key`` holds at least one valid Fernet key."""
    try:
        _box(key)
    except SecretBoxError:
        return False
    return True


def encrypt(plaintext: str, key: str) -> str:
    """Encrypt with the first key in ``key``."""
    return _box(key).encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str, key: str) -> str:
    """Decrypt with any key in ``key``; raises ``SecretBoxError`` if none fits."""
    try:
        return _box(key).decrypt(ciphertext.encode()).decode()
    except InvalidToken as e:
        raise SecretBoxError("Stored secret cannot be decrypted with APEX_ENCRYPTION_KEY") from e
