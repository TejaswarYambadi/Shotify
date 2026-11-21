"""Destination URL and alias validation (spec 9.2, 9.3). Pure functions, no DB."""

import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from app.core.errors import ValidationFailed

MAX_URL_LENGTH = 2048
ALIAS_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$")
HOST_RE = re.compile(r"[a-z0-9._-]+")
RESERVED_ALIASES = frozenset(
    {"api", "app", "admin", "health", "docs", "static", "assets", "favicon.ico", "robots.txt"}
)


def _fail(field: str, code: str, message: str) -> ValidationFailed:
    return ValidationFailed(code, message, errors=[{"field": field, "message": message}])


def _bad_url(code: str, message: str) -> ValidationFailed:
    return _fail("destination_url", code, message)


def _to_ascii_host(host: str) -> str:
    """Lowercase host, IDNA (punycode) for names; IPv6 literals pass through."""
    host = host.lower()
    if ":" in host:  # IPv6 literal
        return host
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise _bad_url("missing_host", "The URL host is not a valid hostname.") from None
    # Reject characters browsers would reinterpret (backslash, %, quotes, ...);
    # a bare dot is not a host.
    if (
        len(ascii_host) > 253
        or not HOST_RE.fullmatch(ascii_host)
        or not ascii_host.rstrip(".")
    ):
        raise _bad_url("missing_host", "The URL host is not a valid hostname.")
    return ascii_host


def _port_text(netloc: str) -> str:
    """Exact ':port' suffix of a userinfo-free netloc (empty if none)."""
    if netloc.startswith("["):
        return netloc[netloc.index("]") + 1 :]
    _, sep, port = netloc.partition(":")
    return sep + port


def _public_hostname(public_host: str) -> str:
    """Host part of PUBLIC_HOST: optional ':port' removed, lowercased, no trailing dot."""
    h = public_host.strip().lower()
    if h.startswith("["):  # bracketed IPv6, optional port
        h = h[1 : h.index("]")] if "]" in h else h[1:]
    elif h.count(":") == 1:  # host:port (more than one colon = bare IPv6 literal)
        h = h.partition(":")[0]
    return h.rstrip(".")


def validate_destination(url: str, public_host: str) -> str:
    """Return the normalized URL or raise ValidationFailed (field destination_url).

    Normalization: lowercase scheme and host, host as IDNA ASCII. Path, query,
    fragment and port are kept exactly as given.
    """
    # Cc = control; Cf = invisible format characters (zero-width, bidi overrides such
    # as U+202E, word joiner, BOM) that can make a destination look like another.
    if any(c.isspace() or unicodedata.category(c) in ("Cc", "Cf") for c in url):
        raise _bad_url(
            "invalid_characters",
            "The URL must not contain spaces, control or invisible formatting characters.",
        )
    if len(url) > MAX_URL_LENGTH:
        raise _bad_url("too_long", f"The URL must be at most {MAX_URL_LENGTH} characters.")

    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port  # raises ValueError on a malformed port
    except ValueError:
        raise _bad_url("missing_host", "The URL is malformed.") from None

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise _bad_url("scheme_not_allowed", "Only http and https URLs are allowed.")
    if not host:
        raise _bad_url("missing_host", "The URL must include a host.")
    if "@" in parts.netloc:
        raise _bad_url("credentials_not_allowed", "URLs with a username or password are not allowed.")

    ascii_host = _to_ascii_host(host)
    # A trailing dot (FQDN form) names the same host, so ignore it here.
    # Ports are ignored: another port on our own host is still our host.
    if ascii_host.rstrip(".") == _public_hostname(public_host):
        raise _bad_url("self_referential", "The URL must not point to LinkForge itself.")

    host_text = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    normalized = urlunsplit(
        (scheme, host_text + _port_text(parts.netloc), parts.path, parts.query, parts.fragment)
    )
    # Punycode can expand the host; the DB CHECK applies to the stored form.
    if len(normalized) > MAX_URL_LENGTH:
        raise _bad_url("too_long", f"The URL must be at most {MAX_URL_LENGTH} characters.")
    return normalized


def normalize_alias(alias: str) -> str:
    """Strip + lowercase, then reject reserved words and bad formats (field alias)."""
    value = alias.strip().lower()
    if value in RESERVED_ALIASES:
        raise _fail("alias", "reserved", "This alias is reserved.")
    if not ALIAS_RE.fullmatch(value):
        raise _fail(
            "alias",
            "invalid_format",
            "Aliases are 3-50 characters: a-z, 0-9 and hyphen, not starting or ending with a hyphen.",
        )
    return value
