"""scripts/fetch_geoip.py: pure helpers only (the suite never downloads anything)."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_geoip.py"
_spec = importlib.util.spec_from_file_location("fetch_geoip", _SCRIPT)
fetch_geoip = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch_geoip)


@pytest.mark.parametrize(
    "today,expected",
    [(date(2026, 11, 21), ["2026-11", "2026-10"]), (date(2027, 1, 2), ["2027-01", "2026-12"])],
)
def test_candidate_months_current_then_previous(today, expected):
    assert fetch_geoip.candidate_months(today) == expected


def test_destination_matches_container_relative_default():
    from app.core.config import Settings

    backend = _SCRIPT.parent.parent
    assert fetch_geoip.DEST == backend / Settings().GEOIP_DB_PATH
    assert fetch_geoip.URL_TEMPLATE.format(month="2026-11") == (
        "https://download.db-ip.com/free/dbip-country-lite-2026-11.mmdb.gz"
    )
