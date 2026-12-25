"""Unit tests for webhook security helpers."""

import hashlib
import hmac
import time
from datetime import datetime, timedelta
from uuid import uuid4

import bcrypt
import jwt as pyjwt

from apex.core import security
from apex.core.security import (
    create_access_token,
    decode_access_token,
    generate_public_token,
    get_password_hash,
    verify_and_update_password,
    verify_password,
    verify_public_token,
    decrypt_secret,
    encrypt_secret,
    generate_webhook_secret,
    sign_webhook_payload,
)


def test_encrypt_decrypt_roundtrip():
    plaintext = "my-super-secret-value"
    assert decrypt_secret(encrypt_secret(plaintext)) == plaintext


def test_encrypt_produces_different_ciphertexts():
    # Fernet uses random IV per call — two encryptions of the same value differ.
    plaintext = "same-input"
    assert encrypt_secret(plaintext) != encrypt_secret(plaintext)


def test_sign_webhook_payload_format():
    payload = b'{"event":"test"}'
    sig = sign_webhook_payload(payload, "mysecret")
    assert sig.startswith("sha256=")


def test_sign_webhook_payload_verifiable():
    payload = b'{"event":"test","data":{}}'
    secret = "webhook-signing-secret"
    sig = sign_webhook_payload(payload, secret)
    hex_part = sig[len("sha256="):]
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    assert hex_part == expected


def test_generate_webhook_secret_length():
    # secrets.token_urlsafe(32) always produces 43 chars (32 bytes → 44 base64 chars minus 1 padding).
    secret = generate_webhook_secret()
    assert len(secret) == 43


def test_generate_webhook_secret_url_safe():
    secret = generate_webhook_secret()
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
    assert all(c in allowed for c in secret)


def test_generate_webhook_secret_unique():
    assert generate_webhook_secret() != generate_webhook_secret()


# --- password hashing / JWT migration (E6-T1) ---

def test_new_hashes_are_argon2():
    assert get_password_hash("pw").startswith("$argon2")


def test_old_bcrypt_hash_verifies_and_is_upgraded():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    ok, new_hash = verify_and_update_password("secret", old)
    assert ok is True
    assert new_hash is not None and new_hash.startswith("$argon2")
    assert verify_password("secret", new_hash)


def test_argon2_hash_is_not_rehashed():
    ok, new_hash = verify_and_update_password("secret", get_password_hash("secret"))
    assert ok is True and new_hash is None


def test_wrong_password_and_garbage_hash_fail():
    old = bcrypt.hashpw(b"secret", bcrypt.gensalt()).decode()
    assert verify_and_update_password("nope", old) == (False, None)
    assert verify_password("x", "not-a-hash") is False


def test_public_token_bcrypt_hash_still_verifies():
    plaintext, _prefix, bcrypt_hash, _fast = generate_public_token("k")
    assert bcrypt_hash.startswith("$2")
    assert verify_public_token(plaintext, bcrypt_hash)
    assert not verify_public_token(plaintext + "x", bcrypt_hash)


def test_token_minted_by_old_code_path_still_decodes():
    # Same claims as the python-jose implementation: naive utcnow exp/iat, HS256.
    uid, org = uuid4(), uuid4()
    legacy = pyjwt.encode(
        {
            "sub": str(uid),
            "email": "a@b.c",
            "name": None,
            "is_super_admin": False,
            "org_id": str(org),
            "org_role": "org_admin",
            "permissions": ["agents:view"],
            "orgs": [],
            "exp": datetime.utcnow() + timedelta(minutes=5),
            "iat": datetime.utcnow(),
        },
        security.SECRET_KEY,
        algorithm=security.ALGORITHM,
    )
    data = decode_access_token(legacy)
    assert data is not None and data.email == "a@b.c"


def test_access_token_roundtrip_and_expiry():
    uid, org = uuid4(), uuid4()
    args = (uid, "a@b.c", None, False, org, "org_admin", [], [])
    assert decode_access_token(create_access_token(*args)) is not None
    expired = create_access_token(*args, expires_delta=timedelta(minutes=-1))
    assert decode_access_token(expired) is None
    assert decode_access_token("garbage") is None


def _claims(**overrides):
    claims = {
        "sub": str(uuid4()),
        "email": "a@example.com",
        "org_id": str(uuid4()),
        "org_role": "org_admin",
        "permissions": [],
        "orgs": [],
    }
    return {**claims, **overrides}


def _sign(claims):
    return pyjwt.encode(claims, security.SECRET_KEY, algorithm=security.ALGORITHM)


def test_token_without_exp_is_rejected():
    assert decode_access_token(_sign(_claims(iat=int(time.time())))) is None


def test_token_with_small_clock_skew_is_accepted():
    now = int(time.time())
    assert decode_access_token(_sign(_claims(iat=now + 10, exp=now + 600))) is not None
