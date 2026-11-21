"""Security floors for installed dependencies (Task 16b supply-chain audit)."""

from importlib.metadata import version

from packaging.version import Version


def test_pytest_is_past_tmpdir_advisory():
    # GHSA-6w46-j5rx-g56g / CVE-2025-71176: pytest <= 9.0.2 trusts predictable
    # /tmp/pytest-of-{user} directories (local DoS / privilege escalation); fixed in 9.0.3.
    assert Version(version("pytest")) >= Version("9.0.3")
