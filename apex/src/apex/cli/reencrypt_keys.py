"""Re-encrypt every stored connection key with the first APEX_ENCRYPTION_KEY.

Usage: python -m apex.cli.reencrypt_keys

Run after prepending a new key to APEX_ENCRYPTION_KEY (``new,old``), before removing the old
key. Rows that cannot be decrypted with any configured key are reported and left unchanged.
"""

import asyncio
import logging
import sys

from sqlalchemy import select

from apex.core.config import settings
from apex.core.database import AsyncSessionLocal, close_db
from apex.core.secret_box import SecretBoxError, decrypt, encrypt, is_configured
from apex.models.connection import Connection

logger = logging.getLogger(__name__)


def reencrypt(ciphertext: str, key: str) -> str | None:
    """``ciphertext`` encrypted with the first key in ``key``; ``None`` if unreadable."""
    try:
        return encrypt(decrypt(ciphertext, key), key)
    except SecretBoxError:
        return None


async def run(key: str) -> int:
    if not is_configured(key):
        print("APEX_ENCRYPTION_KEY is not set or invalid.", file=sys.stderr)
        return 2
    failed = 0
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(select(Connection).where(Connection.api_key_encrypted.is_not(None)))
        ).scalars()
        for conn in rows:
            fresh = reencrypt(str(conn.api_key_encrypted), key)
            if fresh is None:
                failed += 1
                print(f"Cannot decrypt key of connection {conn.id}", file=sys.stderr)
            else:
                conn.api_key_encrypted = fresh
        await session.commit()
    await close_db()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(run(settings.apex_encryption_key)))
