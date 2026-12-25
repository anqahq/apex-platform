from cryptography.fernet import Fernet

from apex.cli.reencrypt_keys import reencrypt
from apex.core.secret_box import decrypt, encrypt


def test_reencrypt_moves_ciphertext_to_first_key():
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    secret = "sk-" + "x" * 20
    fresh = reencrypt(encrypt(secret, old), f"{new},{old}")
    assert fresh is not None
    assert decrypt(fresh, new) == secret


def test_reencrypt_unreadable_returns_none():
    other = Fernet.generate_key().decode()
    assert reencrypt(encrypt("v", other), Fernet.generate_key().decode()) is None
