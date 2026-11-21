# Supply Chain Risk Report — `p`

**Scanned:** `/p`  
**Manifests read:** `pyproject.toml`  
**Scanned at:** 2026-11-21T03:04:43+00:00  
**Direct dependencies:** 18 (PyPI 18)

## Summary

- **No known advisory affects any of the 18 direct dependencies** — but 18 of them were not checked at a project-resolved version (latest-release fallback or go.mod minimum; see Method and caveats).
- Transitive dependencies were **not examined**: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod).
- 0 of 18 dependencies carry at least one finding, 0 of which reach production.
- Weakest coverage: **Install-time script execution**, established for 0 of 18; the Coverage section lists every criterion.

## Production dependencies

11 dependencies are declared as runtime dependencies and ship in the built artifact. Advisory status is given for every one, clean or not.

| Dependency | Version | Advisories | Other findings |
|---|---|---|---|
| `alembic` | 1.20.1 (latest, not the project's pin) | none known | — |
| `asyncpg` | 0.32.0 (latest, not the project's pin) | none known | — |
| `fastapi` | 0.165.0 (latest, not the project's pin) | none known | — |
| `maxminddb` | 3.3.0 (latest, not the project's pin) | none known | — |
| `pwdlib` | 0.4.2 (latest, not the project's pin) | none known | — |
| `pydantic-settings` | 2.16.3 (latest, not the project's pin) | none known | — |
| `python-json-logger` | 4.2.0 (latest, not the project's pin) | none known | — |
| `sqlalchemy` | 2.1.9 (latest, not the project's pin) | none known | — |
| `typer` | 0.29.2 (latest, not the project's pin) | none known | — |
| `ua-parser` | 1.0.2 (latest, not the project's pin) | none known | — |
| `uvicorn` | 0.54.0 (latest, not the project's pin) | none known | — |

## Findings

No dependency was flagged on these criteria.

## Upstream repository and CI hygiene — OpenSSF Scorecard

These criteria describe each dependency's own repository, not the audited
project. Remediation, where any exists, is upstream.

No dependency was flagged on these criteria.

## Transitive advisories

Not examined: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod). Commit a lockfile to close this gap.

## Informational

Measured, not flagged.

- **CI token permissions**: median 10/10 across 6 scored dependencies; 2 score below 6. Not flagged — this measures whether CI workflows declare least-privilege tokens, which tracks project maturity rather than the likelihood of malicious code being published.
- **Changes reviewed by a second person**: median 2/10 across 6 scored dependencies; 5 score below 6. Not flagged — this measures the share of recent commits reviewed by a second person, which is low for most small single-maintainer projects and largely restates publisher concentration.
- **Publish provenance**: not determinable for any dependency in this project.
- **Security policy published**: 8 of 13 publish a security policy.
  Without: `asyncpg`, `maxminddb`, `pwdlib`, `pytest-asyncio`, `ua-parser`
- **Download volume**: not determinable for any dependency in this project.

## Coverage

What was and was not measured, per criterion.

| Criterion | Tier | Assessed | Flagged | Not assessable |
|---|---|---|---|---|
| Known advisories | A | 18/18 | 0 | 0 |
| Deprecated or yanked | A | 18/18 | 0 | 0 |
| Repository archived | A | 14/18 | 0 | 4 |
| Maintenance activity | A | 14/18 | 0 | 4 |
| Publisher concentration | B | 0/18 | 0 | 18 |
| Install-time script execution | B | 0/18 | 0 | 18 |
| Dangerous CI workflow | scorecard | 6/18 | 0 | 12 |
| CI token permissions | scorecard | 6/18 | 0 | 12 |
| Checked-in binaries | scorecard | 6/18 | 0 | 12 |
| Changes reviewed by a second person | scorecard | 6/18 | 0 | 12 |
| Publish provenance | info | 0/18 | 0 | 18 |
| Security policy published | info | 13/18 | 0 | 5 |
| Download volume | info | 0/18 | 0 | 18 |

## Not assessable

**Repository archived**

- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

**Checked-in binaries**

- 8 dependencies — OpenSSF Scorecard has no report for this repository: `asyncpg`, `fastapi`, `maxminddb`, `pydantic-settings`, `pytest-asyncio`, `python-json-logger` and 2 more
- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

**Changes reviewed by a second person**

- 8 dependencies — OpenSSF Scorecard has no report for this repository: `asyncpg`, `fastapi`, `maxminddb`, `pydantic-settings`, `pytest-asyncio`, `python-json-logger` and 2 more
- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

**Dangerous CI workflow**

- 8 dependencies — OpenSSF Scorecard has no report for this repository: `asyncpg`, `fastapi`, `maxminddb`, `pydantic-settings`, `pytest-asyncio`, `python-json-logger` and 2 more
- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

**Download volume**

- 18 dependencies — PyPI's download counters are disabled and return -1: `alembic`, `asyncpg`, `fastapi`, `httpx`, `import-linter`, `maxminddb` and 12 more

**Install-time script execution**

- 18 dependencies — install-time execution depends on whether a wheel or an sdist is installed, which this collector does not determine: `alembic`, `asyncpg`, `fastapi`, `httpx`, `import-linter`, `maxminddb` and 12 more

**Publish provenance**

- 18 dependencies — PyPI publish attestations are not read by this collector: `alembic`, `asyncpg`, `fastapi`, `httpx`, `import-linter`, `maxminddb` and 12 more

**Publisher concentration**

- 18 dependencies — PyPI publishes no upload ACL, so who can publish this package is not observable: `alembic`, `asyncpg`, `fastapi`, `httpx`, `import-linter`, `maxminddb` and 12 more

**Security policy published**

- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`
- 1 dependency — could not determine whether a security policy is published: `pytest-cov`

**Maintenance activity**

- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

**CI token permissions**

- 8 dependencies — OpenSSF Scorecard has no report for this repository: `asyncpg`, `fastapi`, `maxminddb`, `pydantic-settings`, `pytest-asyncio`, `python-json-logger` and 2 more
- 4 dependencies — the GitHub API rate-limited this audit: `httpx`, `import-linter`, `mmdb-writer`, `netaddr`

## Method and caveats

- gh is not authenticated. GitHub allows 60 requests/hour unauthenticated against 5000 authenticated, so repository signals may be unassessable.
- 18 dependencies are specified as a version range with no lockfile, so their advisories were matched against the current latest release rather than against what this project installs — commit a lockfile for an exact answer: alembic, asyncpg, fastapi, httpx, import-linter, maxminddb, mmdb-writer, netaddr ...
- Optional tooling detected: none. Not installed, so not used: bundler-audit, cargo-audit, npm, osv-scanner, pip-audit.
- Direct dependencies only. Advisories attach to the package that ships the affected code, so an umbrella package can look clean while its components are not — rails 5.0.0 reports 0 advisories where actionpack 5.0.0 reports 10. Transitive dependencies were not examined: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod).
- HTTP sources: 50 fetched, 21 served from cache (oldest 0.0h old), 0 refetched as stale, 0 unavailable offline, 7 errors.
