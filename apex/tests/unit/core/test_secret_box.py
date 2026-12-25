import pytest
from cryptography.fernet import Fernet

from apex.core.secret_box import SecretBoxError, decrypt, encrypt, is_configured


def _key() -> str:
    return Fernet.generate_key().decode()


def test_round_trip_is_not_plaintext():
    key, secret = _key(), "sk-" + "x" * 20
    token = encrypt(secret, key)
    assert secret not in token
    assert decrypt(token, key) == secret


def test_wrong_key_fails():
    token = encrypt("value", _key())
    with pytest.raises(SecretBoxError):
        decrypt(token, _key())


def test_rotation_first_encrypts_all_decrypt():
    old, new = _key(), _key()
    token_old = encrypt("value", old)
    rotated = f"{new}, {old}"
    assert decrypt(token_old, rotated) == "value"
    token_new = encrypt("value", rotated)
    assert decrypt(token_new, new) == "value"
    with pytest.raises(SecretBoxError):
        decrypt(token_new, old)


def test_unset_or_malformed_key():
    assert not is_configured("")
    assert not is_configured("not-a-fernet-key")
    assert is_configured(_key())
    with pytest.raises(SecretBoxError):
        encrypt("v", "")
    with pytest.raises(SecretBoxError):
        encrypt("v", "garbage")
