"""Reduce raw request metadata to the coarse fields stored in clicks (spec 6.1, 9.4).

The raw user agent and referrer are never stored or logged; only these
derived values are.
"""

import re
from functools import lru_cache
from typing import Literal, NamedTuple
from urllib.parse import urlsplit

from ua_parser import parse as _ua_parse

DeviceType = Literal["desktop", "mobile", "tablet", "bot", "other"]

# Link-preview fetchers and crawlers that ua-parser may not tag as spiders.
_PREVIEW_BOTS = tuple(
    s.lower()
    for s in (
        "Slackbot",
        "facebookexternalhit",
        "Twitterbot",
        "WhatsApp",
        "LinkedInBot",
        "Discordbot",
        "TelegramBot",
        "Googlebot",
        "bingbot",
    )
)
_MOBILE_OS = {"iOS", "Android", "Windows Phone", "BlackBerry OS", "KaiOS", "Firefox OS"}
_DESKTOP_OS = {
    "Windows",
    "Mac OS X",
    "Linux",
    "Ubuntu",
    "Fedora",
    "Debian",
    "Chrome OS",
    "FreeBSD",
    "OpenBSD",
}
_FIELD_MAX = 50  # browser / os CHECK (length <= 50)
_HOST_MAX = 253  # referrer_host CHECK (length <= 253)
_UA_MAX = 512  # bound regex work on pathological user agents
_HOST_RE = re.compile(r"[a-z0-9._:-]+")  # DNS labels, IPv4, bracket-less IPv6


class UAInfo(NamedTuple):
    device_type: DeviceType
    browser: str
    os: str
    is_bot: bool


_UNKNOWN = UAInfo("other", "Other", "Other", False)


def parse_user_agent(ua: str | None) -> UAInfo:
    """Classify a user agent; never raises on garbage input."""
    ua = (ua or "").strip()[:_UA_MAX]  # truncate BEFORE caching: bounded key size
    return _parse_normalized(ua) if ua else _UNKNOWN


@lru_cache(maxsize=4096)
def _parse_normalized(ua: str) -> UAInfo:
    """Cached: ua-parser's pure-Python resolver costs ~0.6 ms per uncached call and
    runs on the event loop, while real traffic repeats a small set of UA strings.
    Worst-case memory: 4096 x 512 chars.
    """
    result = _ua_parse(ua).with_defaults()
    browser = result.user_agent.family[:_FIELD_MAX]
    os_ = result.os.family[:_FIELD_MAX]
    device_family = result.device.family

    lowered = ua.lower()
    if device_family == "Spider" or any(b in lowered for b in _PREVIEW_BOTS):
        return UAInfo("bot", browser, os_, True)
    return UAInfo(_device_type(device_family, result.os.family, lowered), browser, os_, False)


def _device_type(device_family: str, os_family: str, lowered_ua: str) -> DeviceType:
    family = device_family.lower()
    if "ipad" in family or "tablet" in family or "kindle" in family:
        return "tablet"
    if os_family == "Android":
        # Android tablets omit the "Mobile" token (Google's UA guidance).
        return "mobile" if "mobile" in lowered_ua else "tablet"
    if os_family in _MOBILE_OS or family in {"iphone", "generic smartphone"}:
        return "mobile"
    if os_family in _DESKTOP_OS:
        return "desktop"
    return "other"


def referrer_host(ref: str | None) -> str | None:
    """Lowercase hostname of an http(s) referrer, else None. Path/query are dropped."""
    ref = (ref or "").strip()
    if not ref:
        return None
    try:
        parts = urlsplit(ref)
        host = parts.hostname  # already lowercased; strips userinfo and port
    except ValueError:  # e.g. unbalanced IPv6 brackets
        return None
    if parts.scheme.lower() not in ("http", "https") or not host:
        return None
    host = host.rstrip(".")  # FQDN form "example.com." -> "example.com"
    if not host or not _HOST_RE.fullmatch(host):  # spaces, %-escapes, non-ASCII
        return None
    return host[:_HOST_MAX]
