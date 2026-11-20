"""Argon2id password hashing. CPU-heavy work always runs off the event loop."""

import anyio.to_thread
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from pwdlib.hashers.argon2 import Argon2Hasher

_hasher = PasswordHash((Argon2Hasher(),))

# Fixed hash verified against when an email is unknown (login, Task 4), so the
# response time does not reveal whether the account exists. Built once at import.
DUMMY_HASH: str = _hasher.hash("linkforge-dummy-password-for-constant-timing")


async def hash_password(raw: str) -> str:
    """Return an Argon2id hash of ``raw``, computed in a worker thread."""
    return await anyio.to_thread.run_sync(_hasher.hash, raw)


async def verify_password(raw: str, hashed: str) -> bool:
    """True if ``raw`` matches ``hashed``. A malformed hash is a mismatch, not an error."""

    def _verify() -> bool:
        try:
            return _hasher.verify(raw, hashed)
        except UnknownHashError:
            return False

    return await anyio.to_thread.run_sync(_verify)
