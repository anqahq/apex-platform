"""Unit tests for webhook security helpers."""

import hashlib
import hmac

from apex.core.security import (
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
