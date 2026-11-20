"""Generated short codes (spec 9.3): 7 chars of a-z0-9 from the OS CSPRNG."""

import secrets

CODE_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
CODE_LENGTH = 7


def generate_code() -> str:
    """~78 billion combinations; callers retry on a short_codes PK collision."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
