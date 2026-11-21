# Supply Chain Risk Report — `p`

**Scanned:** `/p`  
**Manifests read:** `requirements.txt`  
**Scanned at:** 2026-11-21T03:08:43+00:00  
**Direct dependencies:** 56 (PyPI 56)

## Summary

- **1 of 56 dependencies have known advisories.** See the findings below.
- Transitive dependencies were **not examined**: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod).
- 1 of 56 dependencies carry at least one finding, 1 of which reaches production.
- Weakest coverage: **Repository archived**, established for 0 of 56; the Coverage section lists every criterion.

## Production dependencies

56 dependencies are declared as runtime dependencies and ship in the built artifact. Advisory status is given for every one, clean or not.

| Dependency | Version | Advisories | Other findings |
|---|---|---|---|
| `alembic` | 1.20.1 | none known | — |
| `annotated-doc` | 0.0.7 | none known | — |
| `annotated-types` | 0.8.0 | none known | — |
| `anyio` | 4.16.0 | none known | — |
| `argon2-cffi` | 25.1.0 | none known | — |
| `argon2-cffi-bindings` | 26.2.0 | none known | — |
| `asyncpg` | 0.32.0 | none known | — |
| `certifi` | 2026.11.20 | none known | — |
| `cffi` | 2.1.1 | none known | — |
| `click` | 8.5.1 | none known | — |
| `coverage` | 7.17.4 | none known | — |
| `fastapi` | 0.165.0 | none known | — |
| `greenlet` | 3.5.6 | none known | — |
| `grimp` | 3.20 | none known | — |
| `h11` | 0.16.0 | none known | — |
| `httpcore` | 1.0.9 | none known | — |
| `httptools` | 0.9.0 | none known | — |
| `httpx` | 0.28.1 | none known | — |
| `idna` | 3.20 | none known | — |
| `import-linter` | 2.17 | none known | — |
| `iniconfig` | 2.3.1 | none known | — |
| `mako` | 1.4.3 | none known | — |
| `markdown-it-py` | 4.3.0 | none known | — |
| `markupsafe` | 3.0.4 | none known | — |
| `maxminddb` | 3.3.0 | none known | — |
| `mdurl` | 0.1.2 | none known | — |
| `mmdb-writer` | 0.2.7 | none known | — |
| `netaddr` | 1.3.0 | none known | — |
| `opentelemetry-api` | 1.45.2 | none known | — |
| `packaging` | 26.3 | none known | — |
| `pluggy` | 1.7.0 | none known | — |
| `pwdlib` | 0.3.1 | none known | — |
| `pycparser` | 3.12 | none known | — |
| `pydantic` | 2.14.4 | none known | — |
| `pydantic-core` | 2.50.5 | none known | — |
| `pydantic-settings` | 2.16.3 | none known | — |
| `pygments` | 2.21.0 | none known | — |
| `pytest` | 8.4.2 | **2 advisories affect the pinned 8.4.2** | — |
| `pytest-asyncio` | 1.5.0 | none known | — |
| `pytest-cov` | 7.1.0 | none known | — |
| `python-dotenv` | 1.2.4 | none known | — |
| `python-json-logger` | 3.3.0 | none known | — |
| `pyyaml` | 6.0.4 | none known | — |
| `rich` | 15.0.0 | none known | — |
| `shellingham` | 1.5.4 | none known | — |
| `sqlalchemy` | 2.1.9 | none known | — |
| `starlette` | 1.10.0 | none known | — |
| `typer` | 0.29.2 | none known | — |
| `typing-extensions` | 4.16.0 | none known | — |
| `typing-inspection` | 0.4.5 | none known | — |
| `ua-parser` | 1.0.2 | none known | — |
| `ua-parser-builtins` | 202610 | none known | — |
| `uvicorn` | 0.54.0 | none known | — |
| `uvloop` | 0.23.0 | none known | — |
| `watchfiles` | 1.3.0 | none known | — |
| `websockets` | 17.4 | none known | — |

## Findings

### Reaches production

| Dependency | Version | Weekly downloads | Findings |
|---|---|---|---|
| `pytest` | 8.4.2 | — | 2 advisories affect the pinned 8.4.2 |

## Upstream repository and CI hygiene — OpenSSF Scorecard

These criteria describe each dependency's own repository, not the audited
project. Remediation, where any exists, is upstream.

No criterion in this tier was assessable for any dependency.

## Transitive advisories

Not examined: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod). Commit a lockfile to close this gap.

## Informational

Measured, not flagged.

- **Publish provenance**: not determinable for any dependency in this project.
- **Security policy published**: not determinable for any dependency in this project.
- **Download volume**: not determinable for any dependency in this project.

## Coverage

What was and was not measured, per criterion.

| Criterion | Tier | Assessed | Flagged | Not assessable |
|---|---|---|---|---|
| Known advisories | A | 56/56 | 1 | 0 |
| Deprecated or yanked | A | 56/56 | 0 | 0 |
| Repository archived | A | 0/56 | 0 | 56 |
| Maintenance activity | A | 0/56 | 0 | 56 |
| Publisher concentration | B | 0/56 | 0 | 56 |
| Install-time script execution | B | 0/56 | 0 | 56 |
| Dangerous CI workflow | scorecard | 0/56 | 0 | 56 |
| CI token permissions | scorecard | 0/56 | 0 | 56 |
| Checked-in binaries | scorecard | 0/56 | 0 | 56 |
| Changes reviewed by a second person | scorecard | 0/56 | 0 | 56 |
| Publish provenance | info | 0/56 | 0 | 56 |
| Security policy published | info | 0/56 | 0 | 56 |
| Download volume | info | 0/56 | 0 | 56 |

## Not assessable

**Repository archived**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Checked-in binaries**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Changes reviewed by a second person**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Dangerous CI workflow**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Download volume**

- 56 dependencies — PyPI's download counters are disabled and return -1: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Install-time script execution**

- 56 dependencies — install-time execution depends on whether a wheel or an sdist is installed, which this collector does not determine: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Publish provenance**

- 56 dependencies — PyPI publish attestations are not read by this collector: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Publisher concentration**

- 56 dependencies — PyPI publishes no upload ACL, so who can publish this package is not observable: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Security policy published**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**Maintenance activity**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

**CI token permissions**

- 56 dependencies — the GitHub API rate-limited this audit: `alembic`, `annotated-doc`, `annotated-types`, `anyio`, `argon2-cffi`, `argon2-cffi-bindings` and 50 more

## Method and caveats

- gh is not authenticated. GitHub allows 60 requests/hour unauthenticated against 5000 authenticated, so repository signals may be unassessable.
- Repository-level criteria (archived, maintenance activity, security policy, and the Scorecard checks) describe the source repository rather than the package. 56 dependencies resolve to 54 distinct repositories, so one repository can appear as several findings. Shared: github.com/pydantic/pydantic, github.com/ua-parser/uap-python
- Optional tooling detected: none. Not installed, so not used: bundler-audit, cargo-audit, npm, osv-scanner, pip-audit.
- Direct dependencies only. Advisories attach to the package that ships the affected code, so an umbrella package can look clean while its components are not — rails 5.0.0 reports 0 advisories where actionpack 5.0.0 reports 10. Transitive dependencies were not examined: no lockfile resolves the transitive tree (package-lock.json, uv.lock, or a go 1.17+ go.mod).
- HTTP sources: 66 fetched, 56 served from cache (oldest 0.1h old), 0 refetched as stale, 0 unavailable offline, 56 errors.
