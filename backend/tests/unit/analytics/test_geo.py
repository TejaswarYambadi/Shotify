"""Country lookup (spec 6.1 step 4). Uses a tiny .mmdb built here, never the real DB-IP file."""

import logging

import pytest
from mmdb_writer import MMDBWriter
from netaddr import IPSet

from app.modules.analytics.geo import (
    MaxMindCountryLookup,
    NullCountryLookup,
    load_country_lookup,
)


@pytest.fixture(scope="module")
def fake_mmdb(tmp_path_factory):
    """DB-IP-shaped records: {'country': {'iso_code': ..}}."""
    path = tmp_path_factory.mktemp("geo") / "fake-country.mmdb"
    w = MMDBWriter(ip_version=6, ipv4_compatible=True, database_type="DBIP-Country-Lite")
    w.insert_network(IPSet(["203.0.113.0/24"]), {"country": {"iso_code": "AU"}})
    w.insert_network(IPSet(["2001:db8::/32"]), {"country": {"iso_code": "de"}})
    w.insert_network(IPSet(["198.51.100.0/24"]), {"continent": {"code": "EU"}})  # no country
    w.to_db_file(str(path))
    return path


@pytest.fixture
def lookup(fake_mmdb):
    lk = MaxMindCountryLookup(str(fake_mmdb))
    yield lk
    lk.close()


@pytest.mark.parametrize(
    "ip,expected",
    [
        ("203.0.113.77", "AU"),
        ("2001:db8::1", "DE"),  # normalised to upper case
        ("192.0.2.1", None),  # not in the database
        ("198.51.100.5", None),  # record without a country
        ("not-an-ip", None),
        ("", None),
        ("999.1.1.1", None),
    ],
)
def test_country_lookup_ipv4_ipv6_invalid(lookup, ip, expected):
    assert lookup.country(ip) == expected


def test_null_lookup_always_none():
    assert NullCountryLookup().country("203.0.113.77") is None


def test_loader_opens_existing_file(fake_mmdb):
    lk = load_country_lookup(str(fake_mmdb))
    try:
        assert isinstance(lk, MaxMindCountryLookup) and lk.country("203.0.113.1") == "AU"
    finally:
        lk.close()


def test_loader_missing_file_falls_back_and_warns_once(tmp_path, caplog):
    with caplog.at_level(logging.WARNING, logger="app.modules.analytics.geo"):
        lk = load_country_lookup(str(tmp_path / "missing.mmdb"))
    assert isinstance(lk, NullCountryLookup)
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and warnings[0].getMessage() == "geoip_db_unavailable"


def test_loader_corrupt_file_falls_back(tmp_path, caplog):
    bad = tmp_path / "bad.mmdb"
    bad.write_bytes(b"not a maxmind database")
    with caplog.at_level(logging.WARNING, logger="app.modules.analytics.geo"):
        assert isinstance(load_country_lookup(str(bad)), NullCountryLookup)
    assert any(r.getMessage() == "geoip_db_unavailable" for r in caplog.records)
