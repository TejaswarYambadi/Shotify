"""Download the free DB-IP "IP to Country Lite" database (CC BY 4.0).

Usage (from the repo root, inside the dev container):
    docker compose -f compose.dev.yml run --rm api python scripts/fetch_geoip.py

Writes backend/data/dbip-country-lite.mmdb (git-ignored), which is the
container-relative default GEOIP_DB_PATH "data/dbip-country-lite.mmdb" when the
working directory is /app/backend. Stdlib only. Never run by the test suite.

Licence: the CC BY 4.0 terms require the credit line "IP geolocation by DB-IP"
(https://db-ip.com) in the app footer and README (spec section 14).
"""

import gzip
import os
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

URL_TEMPLATE = "https://download.db-ip.com/free/dbip-country-lite-{month}.mmdb.gz"
DEST = Path(__file__).resolve().parent.parent / "data" / "dbip-country-lite.mmdb"
ATTRIBUTION = "IP geolocation by DB-IP (https://db-ip.com), licensed CC BY 4.0."
TIMEOUT_SECONDS = 60


def candidate_months(today: date) -> list[str]:
    """Current month first; the previous month as fallback (new files appear early each month)."""
    prev = date(today.year - 1, 12, 1) if today.month == 1 else date(today.year, today.month - 1, 1)
    return [today.strftime("%Y-%m"), prev.strftime("%Y-%m")]


def download(month: str, dest: Path) -> None:
    """Fetch + gunzip to a temp file in dest's directory, then atomically replace dest."""
    url = URL_TEMPLATE.format(month=month)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Open the URL first: a failed connection then has no temp file/fd to leak.
    with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as resp:
        fd, tmp_name = tempfile.mkstemp(dir=dest.parent, suffix=".part")
        try:
            with gzip.GzipFile(fileobj=resp) as gz, os.fdopen(fd, "wb") as out:
                shutil.copyfileobj(gz, out)
            os.replace(tmp_name, dest)
        except BaseException:
            Path(tmp_name).unlink(missing_ok=True)
            raise


def main() -> int:
    for month in candidate_months(date.today()):
        try:
            download(month, DEST)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                print(f"{month}: not published yet (404), trying previous month", file=sys.stderr)
                continue
            print(f"download failed: HTTP {e.code}", file=sys.stderr)
            return 1
        except (urllib.error.URLError, OSError, EOFError) as e:
            print(f"download failed: {type(e).__name__}: {e}", file=sys.stderr)
            return 1
        print(f"wrote {DEST} ({DEST.stat().st_size} bytes, release {month})")
        print(f"Attribution required: {ATTRIBUTION}")
        return 0
    print("no DB-IP release found for the current or previous month", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
