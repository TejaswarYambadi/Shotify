import hashlib
import hmac
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.core.security import client_ip, ip_fingerprint, new_session_token, sha256_bytes


def _req(headers: dict[str, str], host: str | None):
    return SimpleNamespace(
        headers=headers, client=SimpleNamespace(host=host) if host else None
    )


def test_ip_fingerprint_is_deterministic_and_not_the_ip():
    fp = ip_fingerprint("1.2.3.4")
    assert fp == ip_fingerprint("1.2.3.4")
    assert fp != ip_fingerprint("1.2.3.5")
    assert len(fp) == 32 and b"1.2.3.4" not in fp


def test_sha256_bytes_known_vector():
    assert sha256_bytes("abc").hex() == (
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    )


def test_new_session_token_is_unique_and_long():
    a, b = new_session_token(), new_session_token()
    assert a != b and len(a) >= 43  # 32 bytes urlsafe-encoded


def test_client_ip_prefers_x_real_ip():
    assert client_ip(_req({"x-real-ip": "203.0.113.9"}, "10.0.0.1")) == "203.0.113.9"


def test_client_ip_falls_back_to_peer_then_none():
    assert client_ip(_req({}, "10.0.0.1")) == "10.0.0.1"
    assert client_ip(_req({}, None)) is None


def test_ip_fingerprint_is_hmac_sha256_keyed_with_secret_key():
    ip = "1.2.3.4"
    expected = hmac.new(
        get_settings().SECRET_KEY.encode(), ip.encode(), hashlib.sha256
    ).digest()
    assert ip_fingerprint(ip) == expected
    assert ip_fingerprint(ip) != sha256_bytes(ip)  # keyed, not a plain hash


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_client_ip_blank_x_real_ip_falls_back_to_peer(blank):
    assert client_ip(_req({"x-real-ip": blank}, "10.0.0.1")) == "10.0.0.1"


def test_client_ip_strips_x_real_ip():
    assert client_ip(_req({"x-real-ip": "  203.0.113.9 "}, "10.0.0.1")) == "203.0.113.9"
