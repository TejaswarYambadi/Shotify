import pytest

from app.core.errors import ValidationFailed
from app.modules.links.validation import normalize_alias, validate_destination

HOST = "linkforge.local"


def validate(url: str, public_host: str = HOST) -> str:
    return validate_destination(url, public_host)


def code_of(url: str, public_host: str = HOST) -> tuple[str, str]:
    with pytest.raises(ValidationFailed) as exc:
        validate(url, public_host)
    return exc.value.code, exc.value.errors[0]["field"]


@pytest.mark.parametrize(
    "url", ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://x.io"]
)
def test_rejects_non_http_schemes(url):
    assert code_of(url) == ("scheme_not_allowed", "destination_url")


def test_rejects_relative_url_without_scheme():
    assert code_of("example.com/x")[0] == "scheme_not_allowed"


def test_rejects_missing_host():
    assert code_of("https:///path") == ("missing_host", "destination_url")


def test_rejects_invalid_idn_host():
    assert code_of("https://" + "a" * 70 + ".com/")[0] == "missing_host"


def test_rejects_over_2048_chars():
    assert code_of("https://a.io/" + "x" * 2048) == ("too_long", "destination_url")


def test_accepts_exactly_2048_chars():
    url = "https://a.io/" + "x" * (2048 - len("https://a.io/"))
    assert validate(url) == url


@pytest.mark.parametrize("url", ["https://a.io/x y", "https://a.io/\r\nSet-Cookie:x", "https://a.io/\x00"])
def test_rejects_whitespace_and_control_chars(url):
    assert code_of(url) == ("invalid_characters", "destination_url")


def test_invalid_characters_wins_over_too_long():
    assert code_of("https://a.io/ " + "x" * 3000)[0] == "invalid_characters"


def test_rejects_own_public_host_case_insensitive():
    assert code_of("https://LinkForge.local/abc") == ("self_referential", "destination_url")


def test_self_referential_ignores_port_and_public_host_case():
    assert code_of("https://linkforge.local:8443/x", "LinkForge.Local")[0] == "self_referential"


def test_other_host_not_self_referential():
    assert validate("https://sub.linkforge.local/x") == "https://sub.linkforge.local/x"


def test_rejects_userinfo_credentials():
    assert code_of("https://paypal.com@evil.example/") == (
        "credentials_not_allowed",
        "destination_url",
    )


def test_rejects_username_password():
    assert code_of("https://user:pw@example.com/")[0] == "credentials_not_allowed"


def test_credentials_precede_self_referential():
    assert code_of("https://u@linkforge.local/")[0] == "credentials_not_allowed"


def test_idn_host_is_punycoded():
    assert validate("https://bücher.de/x").startswith("https://xn--bcher-kva.de")


def test_self_referential_detected_via_idn_normalization():
    assert code_of("https://BÜCHER.de/x", "xn--bcher-kva.de")[0] == "self_referential"


def test_lowercases_scheme_and_host_only():
    assert validate("HTTPS://Example.COM/Path?Q=A#Frag") == "https://example.com/Path?Q=A#Frag"


def test_keeps_path_query_fragment_and_port():
    url = "http://example.com:8080/a/b%20c?x=1&y=%2F#sec"
    assert validate(url) == url


def test_allows_private_hosts():
    assert validate("http://localhost:3000/x") == "http://localhost:3000/x"


def test_ipv6_host_kept():
    assert validate("http://[::1]:8000/x") == "http://[::1]:8000/x"


@pytest.mark.parametrize(
    "alias,ok",
    [
        ("ab", False),
        ("abc", True),
        ("-abc", False),
        ("abc-", False),
        ("a" * 50, True),
        ("a" * 51, False),
        ("Spring-Sale", True),
        ("api", False),
        ("APP", False),
        ("a_b", False),
        ("a b", False),
        ("", False),
    ],
)
def test_alias_rules(alias, ok):
    if ok:
        assert normalize_alias(alias) == alias.strip().lower()
    else:
        with pytest.raises(ValidationFailed) as exc:
            normalize_alias(alias)
        assert exc.value.errors[0]["field"] == "alias"


def test_alias_codes():
    with pytest.raises(ValidationFailed) as e1:
        normalize_alias("ab")
    assert e1.value.code == "invalid_format"
    with pytest.raises(ValidationFailed) as e2:
        normalize_alias("Admin")
    assert e2.value.code == "reserved"


def test_alias_is_stripped_and_lowercased():
    assert normalize_alias("  Spring-Sale ") == "spring-sale"


@pytest.mark.parametrize("word", ["api", "app", "admin", "health", "docs", "static", "assets", "favicon.ico", "robots.txt"])
def test_all_reserved_words_rejected(word):
    with pytest.raises(ValidationFailed) as e:
        normalize_alias(word)
    assert e.value.code == "reserved"


def test_self_referential_with_trailing_dot():
    assert code_of("https://linkforge.local./x")[0] == "self_referential"
    assert code_of("https://linkforge.local/x", "linkforge.local.")[0] == "self_referential"


@pytest.mark.parametrize("bad", ["\\", "%", "<", '"', "'"])
def test_rejects_invalid_host_characters(bad):
    assert code_of(f"https://linkforge.local{bad}x/y")[0] == "missing_host"
    assert code_of(f"https://exa{bad}mple.com/")[0] == "missing_host"


def test_backslash_host_cannot_bypass_self_check():
    assert code_of(r"https://linkforge.local\x")[0] == "missing_host"


def test_rejects_dot_only_host():
    assert code_of("https://./x")[0] == "missing_host"


def test_valid_hosts_still_pass():
    assert validate("https://a-b_c.example.com./x") == "https://a-b_c.example.com./x"
    assert validate("http://127.0.0.1:80/x") == "http://127.0.0.1:80/x"
    assert validate("https://[::1]/") == "https://[::1]/"


def test_too_long_after_idn_expansion():
    prefix = "https://bücher.de/"
    url = prefix + "x" * (2048 - len(prefix))
    assert len(url) == 2048
    assert code_of(url) == ("too_long", "destination_url")


def test_idn_at_limit_after_normalization_is_accepted():
    prefix = "https://xn--bcher-kva.de/"
    url = prefix + "x" * (2048 - len(prefix))
    assert validate(url) == url


@pytest.mark.parametrize(
    "url",
    ["http://localhost:8080/x", "http://localhost/x", "http://LOCALHOST.:8080/x", "http://localhost:9999/x"],
)
def test_self_referential_when_public_host_has_port(url):
    assert code_of(url, "localhost:8080")[0] == "self_referential"


def test_other_host_passes_when_public_host_has_port():
    assert validate("http://example.com/x", "localhost:8080") == "http://example.com/x"


@pytest.mark.parametrize("public", ["[::1]:8080", "[::1]", "::1"])
def test_self_referential_ipv6_public_host(public):
    assert code_of("http://[::1]:9/x", public)[0] == "self_referential"


# --- Unicode format characters (category Cf), Task 16a item 11 -----------------------

CF_CHARS = ["​", "‍", "‮", "⁦", "⁠", "﻿", "­"]


@pytest.mark.parametrize("cf", CF_CHARS)
@pytest.mark.parametrize("where", ["path", "query", "fragment", "host"])
def test_destination_with_format_character_is_rejected(cf, where):
    url = {
        "path": f"https://example.com/a{cf}b",
        "query": f"https://example.com/?q={cf}",
        "fragment": f"https://example.com/#x{cf}",
        "host": f"https://exa{cf}mple.com/",
    }[where]
    assert code_of(url) == ("invalid_characters", "destination_url")


@pytest.mark.parametrize("cf", CF_CHARS)
def test_alias_with_format_character_is_rejected(cf):
    """Already guaranteed by ALIAS_RE (ASCII only); pinned here so it stays that way."""
    with pytest.raises(ValidationFailed) as exc:
        normalize_alias(f"spr{cf}ing-sale")
    assert exc.value.code == "invalid_format"
