"""Token, hashing and client-IP helpers. Raw IPs are never stored or logged."""

import hashlib
import hmac
import secrets
from typing import Any

from app.core.config import get_settings


def new_session_token() -> str:
    """32 random bytes, URL-safe. Only its sha256 is stored."""
    return secrets.token_urlsafe(32)


def sha256_bytes(s: str) -> bytes:
    return hashlib.sha256(s.encode("utf-8")).digest()


def ip_fingerprint(ip: str) -> bytes:
    """HMAC-SHA256(SECRET_KEY, ip): the only form in which an IP is ever kept."""
    key = get_settings().SECRET_KEY.encode("utf-8")
    return hmac.new(key, ip.encode("utf-8"), hashlib.sha256).digest()


def client_ip(request: Any) -> str | None:
    """X-Real-IP (set by the reverse proxy), else the socket peer.

    A blank/whitespace X-Real-IP is ignored so it cannot collapse every client
    into one shared rate-limit bucket.
    """
    real = (request.headers.get("x-real-ip") or "").strip()
    if real:
        return real
    return request.client.host if request.client else None
