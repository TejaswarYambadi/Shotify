"""User-agent and referrer reduction (spec 6.1 step 4, 9.4). Pure functions, no DB."""

import pytest

from app.modules.analytics.enrichment import (
    UAInfo,
    _parse_normalized,
    parse_user_agent,
    referrer_host,
)

IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
IPAD = (
    "Mozilla/5.0 (iPad; CPU OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)
WIN_CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
ANDROID_PHONE = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36"
)
ANDROID_TABLET = (
    "Mozilla/5.0 (Linux; Android 13; SM-X700) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)


@pytest.mark.parametrize("ua", [None, "", "   ", "\x00garbage" * 50])
def test_parse_user_agent_handles_missing_or_garbage(ua):
    info = parse_user_agent(ua)
    assert info.browser == "Other"
    assert info.device_type == "other" and info.is_bot is False


@pytest.mark.parametrize("ua", [None, "", "  \t "])
def test_missing_user_agent_is_exact_default(ua):
    assert parse_user_agent(ua) == UAInfo("other", "Other", "Other", False)


@pytest.mark.parametrize(
    "ua",
    [
        "Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)",
        "facebookexternalhit/1.1 (+http://www.facebook.com/externalhit_uatext.php)",
        "Twitterbot/1.0",
        "WhatsApp/2.23.20.0",
        "LinkedInBot/1.0 (compatible; Mozilla/5.0; Apache-HttpClient +http://www.linkedin.com)",
        "Mozilla/5.0 (compatible; Discordbot/2.0; +https://discordapp.com)",
        "TelegramBot (like TwitterBot)",
        "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
        "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)",
    ],
)
def test_known_preview_bots_flagged(ua):
    info = parse_user_agent(ua)
    assert info.is_bot is True and info.device_type == "bot"


def test_ua_parser_spiders_are_bots():
    # Not in the preview list; ua-parser itself classifies it as a spider.
    info = parse_user_agent("Mozilla/5.0 (compatible; YandexBot/3.0; +http://yandex.com/bots)")
    assert (info.device_type, info.is_bot) == ("bot", True)


def test_mobile_safari_parsed():
    assert parse_user_agent(IPHONE) == UAInfo("mobile", "Mobile Safari", "iOS", False)


@pytest.mark.parametrize(
    "ua,device,browser,os_",
    [
        (IPAD, "tablet", "Mobile Safari", "iOS"),
        (WIN_CHROME, "desktop", "Chrome", "Windows"),
        (ANDROID_PHONE, "mobile", "Chrome", "Android"),  # ua-parser family for this UA
        (ANDROID_TABLET, "tablet", "Chrome", "Android"),
        ("curl/8.4.0", "other", "curl", "Other"),
    ],
)
def test_device_classification(ua, device, browser, os_):
    info = parse_user_agent(ua)
    assert (info.device_type, info.browser, info.os, info.is_bot) == (
        device,
        browser,
        os_,
        False,
    )


def test_browser_and_os_truncated_to_50_chars():
    info = parse_user_agent("Z" * 80 + "/1.0")
    assert len(info.browser) <= 50 and len(info.os) <= 50


def test_parse_is_cached_for_repeat_user_agents():
    _parse_normalized.cache_clear()
    parse_user_agent(WIN_CHROME)
    parse_user_agent(WIN_CHROME)
    assert _parse_normalized.cache_info().hits == 1


@pytest.mark.parametrize(
    "ref,expected",
    [
        ("https://Mail.Google.com/x?token=s", "mail.google.com"),
        ("http://example.org:8080/a#b", "example.org"),
        ("https://user:pw@Host.Example/", "host.example"),
        ("", None),
        (None, None),
        ("   ", None),
        ("not a url", None),
        ("javascript:x", None),
        ("ftp://files.example.com/x", None),
        ("android-app://com.slack/", None),
        ("https://", None),
        ("http://[::1", None),  # urlsplit raises ValueError
        ("https://Example.COM./path", "example.com"),  # FQDN trailing dot stripped
        ("https://.", None),
        ("https://exa mple.com/", None),  # illegal character
        ("https://exa%20mple.com/", None),
        ("https://exämple.com/", None),  # non-ASCII (browsers send punycode)
    ],
)
def test_referrer_host(ref, expected):
    assert referrer_host(ref) == expected


def test_referrer_host_truncated_to_253():
    host = referrer_host("https://" + "a" * 300 + ".com/")
    assert host is not None and len(host) == 253
