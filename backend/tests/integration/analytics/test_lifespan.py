"""The country lookup is loaded once per process, in the app lifespan."""

import logging

import pytest
from mmdb_writer import MMDBWriter
from netaddr import IPSet

from app.core.config import Settings
from app.main import create_app
from app.modules.analytics import service
from app.modules.analytics.geo import MaxMindCountryLookup, NullCountryLookup


@pytest.fixture(autouse=True)
def _restore_lookup():
    previous = service.get_country_lookup()
    yield
    service.set_country_lookup(previous)


async def test_lifespan_loads_mmdb_and_closes_it(tmp_path):
    path = tmp_path / "c.mmdb"
    w = MMDBWriter(ip_version=6, ipv4_compatible=True, database_type="DBIP-Country-Lite")
    w.insert_network(IPSet(["203.0.113.0/24"]), {"country": {"iso_code": "AU"}})
    w.to_db_file(str(path))
    app = create_app(Settings(GEOIP_DB_PATH=str(path)))

    async with app.router.lifespan_context(app):
        lk = service.get_country_lookup()
        assert isinstance(lk, MaxMindCountryLookup)
        assert lk.country("203.0.113.5") == "AU"
    assert isinstance(service.get_country_lookup(), NullCountryLookup)


async def test_lifespan_missing_file_uses_null_lookup_and_warns(tmp_path, caplog):
    app = create_app(Settings(GEOIP_DB_PATH=str(tmp_path / "absent.mmdb")))
    with caplog.at_level(logging.WARNING):
        async with app.router.lifespan_context(app):
            assert isinstance(service.get_country_lookup(), NullCountryLookup)
    assert [r.getMessage() for r in caplog.records].count("geoip_db_unavailable") == 1
