"""Authentication, JWT, and permissions."""

import base64
import hashlib
import hmac as _hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID

import bcrypt as _bcrypt
from cryptography.fernet import Fernet
import jwt
from pydantic import BaseModel
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher

from apex.core.config import settings

# JWT Configuration
SECRET_KEY = settings.secret_key
ALGORITHM = settings.algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = settings.access_token_expire_minutes


# Role-based permission definitions
ROLE_PERMISSIONS: Dict[str, List[str]] = {
    "super_admin": [
        "*",  # All permissions
    ],
    "org_admin": [
        "agents:*",
        "knowledge:*",
        "schemas:*",
        "tools:*",
        "monitoring:*",
        "org:manage",
        "connections:manage",
        "connections:view",
        "evaluation:*",
        "org:billing",
        "org:members",
        "chat:*",
    ],
    "agent_builder": [
        "agents:create",
        "agents:edit",
        "agents:view",
        "agents:delete",  # Own agents only
        "connections:view",
        "knowledge:create",
        "knowledge:edit",
        "knowledge:view",
        "schemas:create",
        "schemas:edit",
        "schemas:view",
        "tools:create",
        "tools:edit",
        "tools:delete",
        "tools:view",
        "monitoring:view",
        "chat:*",
    ],
    "content_manager": [  # Built-in mapping: content_manager -> agent_builder
        "agents:*",
        "knowledge:*",
        "tools:*",
        "connections:view",
    ],
    "analyst": [
        "evaluation:read",
        "monitoring:view",
        "agents:view",
        "connections:view",
        "knowledge:view",
        "chat:view",
    ],
    "end_user": [
        "chat:send",
        "chat:view_own",
    ],
}


_password_hash = PasswordHash((Argon2Hasher(), BcryptHasher()))


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a password against an argon2 or bcrypt hash."""
    try:
        return _password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def verify_and_update_password(
    plain_password: str, hashed_password: str
) -> tuple[bool, Optional[str]]:
    """Verify a password; also return a fresh argon2 hash if the stored one is outdated."""
    try:
        return _password_hash.verify_and_update(plain_password, hashed_password)
    except Exception:
        return False, None


def get_password_hash(password: str) -> str:
    """Hash a password with argon2."""
    return _password_hash.hash(password)


DUMMY_PASSWORD_HASH = get_password_hash(secrets.token_urlsafe(32))
"""Verified against when the email is unknown, so both login paths cost the same."""


def hash_token(token: str) -> str:
    """Bcrypt-hash an API key or public token (these are not rehashed)."""
    return _bcrypt.hashpw(token.encode(), _bcrypt.gensalt()).decode()


def verify_token_hash(token: str, token_hash: str) -> bool:
    """Verify an API key or public token against its bcrypt hash."""
    try:
        return _bcrypt.checkpw(token.encode(), token_hash.encode())
    except ValueError:
        return False


def expand_permissions(permissions: List[str]) -> List[str]:
    """Expand wildcard permissions (e.g., 'agents:*' -> all agent permissions)."""
    expanded = set()
    for perm in permissions:
        if perm == "*":
            # Super admin - return all permissions
            return ["*"]
        if perm.endswith(":*"):
            # Resource wildcard - expand to all actions for that resource
            resource = perm[:-2]
            actions = ["create", "edit", "view", "delete"]
            expanded.update([f"{resource}:{action}" for action in actions])
        else:
            expanded.add(perm)
    return list(expanded)


def get_role_permissions(role: str) -> List[str]:
    """Get permissions for a role."""
    return expand_permissions(ROLE_PERMISSIONS.get(role, []))


def has_permission(
    user_permissions: List[str],
    required_permission: str,
    is_super_admin: bool = False,
) -> bool:
    """Check if user has a specific permission."""
    if is_super_admin:
        return True

    expanded_permissions = expand_permissions(user_permissions)

    # Check exact match
    if required_permission in expanded_permissions:
        return True

    # Check wildcard match
    if "*" in expanded_permissions:
        return True

    return False


# JWT Token Models
class TokenData(BaseModel):
    """JWT token payload data."""

    sub: str  # user_id
    email: str
    name: Optional[str] = None
    is_super_admin: bool = False
    org_id: str  # Current active organization
    org_role: str  # Role in current organization
    permissions: List[str]  # Flattened permissions
    orgs: List[Dict[str, Any]]  # All organizations user belongs to
    sso: bool = False  # Session came from SSO: confined to org_id


def create_access_token(
    user_id: UUID,
    email: str,
    name: Optional[str],
    is_super_admin: bool,
    org_id: UUID,
    org_role: str,
    permissions: List[str],
    orgs: List[Dict[str, Any]],
    expires_delta: Optional[timedelta] = None,
    sso: bool = False,
) -> str:
    """Create a JWT access token."""
    now = datetime.now(timezone.utc)
    expire = now + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))

    to_encode = {
        "sub": str(user_id),
        "email": email,
        "name": name,
        "is_super_admin": is_super_admin,
        "org_id": str(org_id),
        "org_role": org_role,
        "permissions": permissions,
        "orgs": orgs,
        "sso": sso,
        "exp": expire,
        "iat": now,
    }

    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def hmac_sha256(value: str, secret: str) -> str:
    """Return a hex HMAC-SHA256 digest. Deterministic — safe for indexed DB lookup."""
    return _hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def generate_api_key(secret_key: str) -> tuple[str, str, str, str]:
    """Generate a new org API key.

    Returns (plaintext, key_prefix, bcrypt_hash, fast_hash) — same contract as
    generate_public_token. Plaintext is shown once and never stored.
    Prefix: apex_ (distinct from apx_pub_ so the auth layer can route by prefix).
    """
    raw = secrets.token_urlsafe(32)
    plaintext = f"apex_{raw}"
    prefix = raw[:8]
    bcrypt_hash = hash_token(plaintext)
    fast_hash = hmac_sha256(plaintext, secret_key)
    return plaintext, prefix, bcrypt_hash, fast_hash


def generate_public_token(secret_key: str) -> tuple[str, str, str, str]:
    """Generate a new agent public token.

    Returns (plaintext, token_prefix, bcrypt_hash, fast_hash).
    - plaintext   — shown to the user once; never stored.
    - token_prefix — first 8 chars of the random portion; stored for display.
    - bcrypt_hash  — slow hash; stored for one-time portal verify only.
    - fast_hash    — HMAC-SHA256; indexed in DB; used on every public request.
    """
    raw = secrets.token_urlsafe(32)
    plaintext = f"apx_pub_{raw}"
    prefix = raw[:8]
    bcrypt_hash = hash_token(plaintext)
    fast_hash = hmac_sha256(plaintext, secret_key)
    return plaintext, prefix, bcrypt_hash, fast_hash


_SCOPE_TO_PERMISSIONS: dict[str, list[str]] = {
    "agents:read":      ["agents:view", "connections:view"],
    "agents:write":     ["agents:create", "agents:edit", "agents:delete", "connections:view"],
    "knowledge:read":   ["knowledge:view"],
    "knowledge:write":  ["knowledge:create", "knowledge:edit", "knowledge:delete"],
    "evaluation:read":  ["evaluation:view"],
    "evaluation:write": ["evaluation:view", "evaluation:create", "evaluation:edit", "evaluation:delete"],
    "chat:send":        ["chat:send"],
    "monitoring:read":  ["monitoring:view"],
    "*":                ["*"],
}

_SCOPE_TO_PERMISSION: dict[str, str] = {
    "agents:read":      "agents:view",
    "agents:write":     "agents:create",
    "knowledge:read":   "knowledge:view",
    "knowledge:write":  "knowledge:create",
    "evaluation:read":  "evaluation:view",
    "evaluation:write": "evaluation:create",
    "chat:send":        "chat:send",
    "monitoring:read":  "monitoring:view",
    "*":                "*",
}


def _scopes_to_permissions(scopes: list[str]) -> list[str]:
    """Expand API key scopes into the permission strings used by has_permission."""
    if "*" in scopes:
        return ["*"]
    perms: list[str] = []
    for scope in scopes:
        perms.extend(_SCOPE_TO_PERMISSIONS.get(scope, []))
    return perms


_ORG_ADMIN_CORE = [p for p in ROLE_PERMISSIONS["org_admin"] if not p.startswith("evaluation:")]
"""What makes a creator an org admin for cap_scopes_by_creator: the legacy org_admin set as it was
before evaluation:* joined it, so a custom role that copied that set still counts as admin."""


def _is_admin(permissions: list[str]) -> bool:
    expanded = expand_permissions(permissions)
    return "*" in expanded or all(has_permission(expanded, p) for p in expand_permissions(_ORG_ADMIN_CORE))


def cap_scopes_by_creator(scopes: list[str], creator_permissions: list[str]) -> list[str]:
    """The scopes of an API key that its creator's current permissions still cover.

    A "*" key of a creator without "*" becomes the named scopes the creator can exercise,
    unless the creator holds everything an org admin does (then it stays "*").
    """
    if "*" in scopes and _is_admin(creator_permissions):
        return scopes
    named = [s for s in _SCOPE_TO_PERMISSION if s != "*"] if "*" in scopes else scopes
    return [
        s
        for s in named
        if s != "*" and has_permission(creator_permissions, _SCOPE_TO_PERMISSION.get(s, s))
    ]


def _scope_to_permission(scope: str) -> str:
    """Map a single API key scope to its most-permissive equivalent permission."""
    return _SCOPE_TO_PERMISSION.get(scope, scope)


def verify_public_token(plaintext: str, bcrypt_hash: str) -> bool:
    """One-time portal verify: check plaintext against the stored bcrypt hash."""
    return verify_token_hash(plaintext, bcrypt_hash)


def check_origin(request_origin: str | None, allowed_origins: list[str]) -> bool:
    """Return True if the request origin is permitted.

    Empty allowed_origins list means any origin is allowed (permissive default).
    """
    if not allowed_origins:
        return True
    if request_origin is None:
        return False
    return request_origin in allowed_origins


def _fernet() -> Fernet:
    # Derive a stable 32-byte Fernet key from SECRET_KEY (no extra env var needed).
    key = base64.urlsafe_b64encode(
        hashlib.sha256(settings.secret_key.encode()).digest()
    )
    return Fernet(key)


def encrypt_secret(plaintext: str) -> str:
    """Encrypt a webhook secret for DB storage. Recoverable — used to sign payloads."""
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(ciphertext: str) -> str:
    """Decrypt a stored webhook secret for use in HMAC signing."""
    return _fernet().decrypt(ciphertext.encode()).decode()


def generate_webhook_secret() -> str:
    """Return a 43-char URL-safe random secret. Shown once; stored encrypted."""
    return secrets.token_urlsafe(32)


def sign_webhook_payload(payload_bytes: bytes, secret: str) -> str:
    """Return 'sha256=<hex>' for the X-Apex-Signature header."""
    mac = _hmac.new(secret.encode(), payload_bytes, hashlib.sha256)
    return f"sha256={mac.hexdigest()}"


def create_refresh_token() -> tuple[str, str]:
    """Return (plaintext_token, sha256_hash) for a new refresh token.

    The plaintext is returned once and never stored. Only the hash lives in Redis.
    sha256 is safe here because the token is long-random (not a password).
    """
    token = "apx_rt_" + secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return token, token_hash


JWT_LEEWAY_SECONDS = 30


def decode_access_token(token: str) -> Optional[TokenData]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            options={"require": ["exp", "iat", "sub"]},
            leeway=JWT_LEEWAY_SECONDS,
        )
        return TokenData(**payload)
    except jwt.PyJWTError:
        return None
