"""Module-boundary enforcement (spec 5.1 / 5.3) via import-linter contracts."""

import subprocess
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


def test_import_contracts_pass():
    r = subprocess.run(["lint-imports"], cwd=BACKEND, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
