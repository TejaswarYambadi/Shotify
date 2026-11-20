# LinkForge v1 — Backend Implementation Plan (Plan 1 of 2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the complete LinkForge v1 backend: API, redirect, analytics, admin CLI, maintenance, the production-like Docker Compose stack and the Locust load test. It must be working and tested end to end.

**Architecture:** A modular monolith. One FastAPI app is split into the modules `auth`, `links`, `redirect`, `analytics` and `admin`. Each module is layered as `router → service → repository`, and modules may talk to each other only through their `public.py`. There is one PostgreSQL 18 database, with Nginx in front. Redis, queues and extra services are added only if measurements justify them.

**Tech Stack:**
- **Language and framework:** Python 3.12, FastAPI, Pydantic v2
- **Database:** SQLAlchemy 2.0 (async) + asyncpg, Alembic, PostgreSQL 18
- **Libraries:** pwdlib[argon2], ua-parser, maxminddb, python-json-logger, typer, import-linter
- **Testing and tooling:** pytest + pytest-asyncio + httpx, Docker Compose, Nginx, Locust

**Spec:** `docs/superpowers/specs/2026-11-21-linkforge-v1-design.md`. It is approved and is the source of truth. Section numbers below (§) refer to it.

**Plan 2 (frontend):** a separate plan, written after the visual mockups are chosen (A3). Until then, Nginx serves a placeholder page at `/app/`.

## Global Constraints

Every task must follow these. Values are copied from the spec.

**Module structure:**
- **Module layout (§5.2):** `router.py`, `service.py`, `repository.py`, `models.py`, `schemas.py`, `public.py`.
- **Cross-module imports (§5.3):** only `<module>.public` may be imported by another module.
- **Allowed dependency direction (§5.1):** `links → auth`, `analytics → links`, `redirect → links, analytics`, `admin → auth, links, analytics`. `auth` imports no other module.
- **Table ownership:** each module touches only its own tables. The single exception is `links.resolve_code()`, which joins the `auth_user_status` view.

**Async code:**
- All DB access is async (`AsyncSession`).
- **Never block the event loop.** Argon2 `hash` and `verify` run via `anyio.to_thread.run_sync`.

**API conventions:**
- **Path prefixes:** API under `/api/v1`, health under `/health`, frontend under `/app/`, short codes at `/{code}`.
- **Error format:** Problem Details (§8.2), with `type`, `title`, `status`, `code`, `detail`, `errors`, `request_id`.
- **Ownership:** another user's link always returns **404**, never 403. 409 is used **only** for `alias_taken`.

**Privacy:** raw IPs must never be written to the DB or logs. The only stored form is `HMAC-SHA256(SECRET_KEY, ip)` in `auth_attempts.ip_hmac`.

**Codes and aliases:**
- **Generated codes:** 7 characters from `abcdefghijklmnopqrstuvwxyz0123456789`, using `secrets`.
- **Aliases:** must match the regex `^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$`, stored lowercase.
- **Reserved aliases:** `api, app, admin, health, docs, static, assets, favicon.ico, robots.txt`.

**Passwords:** 8–128 characters. Names: 1–100 characters. Email: at most 254 characters, lowercased and trimmed. URLs: at most 2,048 characters.

**Sessions:**
- **Cookie:** `lf_session`, set `HttpOnly`, `SameSite=Lax`, `Path=/`, with `Secure` taken from the `COOKIE_SECURE` setting.
- **Token:** 32 bytes from `secrets.token_urlsafe(32)`. The database stores `sha256(token)`.
- **Expiry:** 7 days idle, 30 days absolute. `last_seen_at` is written at most once every 5 minutes.

**Rate limits (§8.3):**
- failed logins: 5 per 15 minutes per email, 20 per 15 minutes per IP fingerprint
- registrations: 10 per hour per IP fingerprint
- link creations: 100 per hour per user
- destination edits: 60 per hour per user
- alias availability checks: 60 per minute per user

**Retention:**
- soft-deleted links and accounts: purged after 30 days
- raw clicks: 365 days
- auth attempts: 24 hours
- admin audit rows: 730 days

**Redirect responses:** `302` with `Cache-Control: no-store`, or `404`, or `410` with the "This link is unavailable" HTML page. `HEAD` never records a click.

**Settings (`app/core/config.py`, read from the environment or `.env`):**

| Setting | Notes |
|---|---|
| `ENV` | `dev`, `test` or `prod` |
| `DATABASE_URL` | Database connection string |
| `SECRET_KEY` | Startup fails if missing, shorter than 32 characters, or equal to `change-me` |
| `ALLOWED_ORIGIN` | Origin allowed for state-changing requests |
| `PUBLIC_HOST` | LinkForge's own host, used for the redirect-loop check |
| `COOKIE_SECURE` | Whether the session cookie gets `Secure` |
| `SUPPORT_CONTACT` | Shown on the login failure text |
| `GEOIP_DB_PATH` | Path to the DB-IP database file |
| `UVICORN_WORKERS` | Number of server workers |

**Working style:**
- **Tests first** (superpowers:test-driven-development). Each step's test must fail before the code is written.
- **Coverage:** at least 85% on `backend/app`.
- **Commit:** after every task, on the feature branch `feat/backend-v1`, never on `master`.
- **Skills to load while implementing:** python-testing-patterns, async-python-patterns, python-error-handling and supabase-postgres-best-practices (for migrations).

## Review Focus

These five inputs are implied by the spec but not spelled out. Each has a pinned test in the task named at the end of its line.

1. **Short-code URL variants.** `/Sale` and `/sale/` must behave like `/sale`. Any non-matching path, such as `/sa le` or `/../x`, gets 404, never a 500. (Task 9)
2. **Deceptive destinations.** A URL with embedded credentials, such as `https://paypal.com@evil.example`, is a classic phishing trick and is rejected with a 422. **The owner approved this on 2026-11-21**, and it is also recorded in spec §9.2. (Task 6)
3. **Missing or odd request headers.** A missing or empty `User-Agent`, an empty or garbage `Referer`, an IPv6 address, or a missing `X-Real-IP` must still record a click: country `NULL`, browser and OS `"Other"`, no crash. (Task 10)
4. **Two people registering the same new email at the same moment.** Both get an identical 202, and exactly one user row exists. (Task 3)
5. **Links with no clicks, or gaps in the date range.** Analytics returns a zero-filled daily series and empty breakdown lists, never an error. (Task 11)

---

## File Structure

```
.env.example                      all settings with safe placeholders
compose.yml                       production-like: nginx, api, migrate, maintenance, postgres
compose.dev.yml                   dev: postgres (+ test DB init) and api with --reload
README.md                         setup, run, test, DB-IP attribution
docs/operations.md                operator runbook for the CLI
docs/benchmarks/README.md         how load tests are run and recorded; the disclaimer
infra/nginx/nginx.conf            routing, security headers, IP-free access logs
infra/nginx/app-placeholder/index.html
infra/postgres/init-test-db.sql   creates linkforge_test
loadtest/seed.py  loadtest/locustfile.py
backend/
  Dockerfile  pyproject.toml  alembic.ini  .importlinter
  scripts/fetch_geoip.py          downloads the DB-IP Country Lite .mmdb into backend/data/
  alembic/env.py  alembic/versions/0001_auth.py 0002_links.py 0003_analytics.py 0004_admin.py
  app/main.py                     create_app(): routers, middleware, error handlers
  app/cli.py                      `linkforge` Typer root (admin + maintenance groups)
  app/core/config.py db.py errors.py logging.py middleware.py security.py
  app/modules/auth/      models repository service router schemas public passwords
  app/modules/links/     models repository service router schemas public validation codes
  app/modules/redirect/  router.py  unavailable.html
  app/modules/analytics/ models repository service router schemas public enrichment geo
  app/modules/admin/     models repository service cli maintenance
  tests/conftest.py
  tests/unit/…  tests/integration/…
```

---

### Task 1: Project skeleton, settings, database and health checks

**Files:**
- Create: `backend/pyproject.toml`, `backend/app/main.py`, `backend/app/core/config.py`, `backend/app/core/db.py`, `backend/alembic.ini`, `backend/alembic/env.py`, `backend/tests/conftest.py`, `compose.dev.yml`, `infra/postgres/init-test-db.sql`, `.env.example`
- Modify: `.gitignore`. Add `backend/data/` for the GeoIP file.
- Test: `backend/tests/unit/test_config.py`, `backend/tests/integration/test_health.py`

**Interfaces:**
- Produces:
  - `Settings` (pydantic-settings) and `get_settings() -> Settings`, cached.
  - `engine`, `SessionMaker`, and `get_session() -> AsyncIterator[AsyncSession]`, the FastAPI dependency.
  - `create_app() -> FastAPI`.
- Test fixtures in `conftest.py`:
  - `db_session`: one connection per test. The outer transaction is rolled back at the end, and the session uses `join_transaction_mode="create_savepoint"`.
  - `client`: an `httpx.AsyncClient` over `ASGITransport`, with `get_session` overridden to `db_session`, base URL `http://testserver`, and a default `Origin: <ALLOWED_ORIGIN>` header.
  - `committed_client`: the same, but on real committed sessions. It runs `TRUNCATE … RESTART IDENTITY CASCADE` on all tables afterwards and is used by tests marked `@pytest.mark.committed`.
  - The test database `linkforge_test` is migrated once per session with `alembic upgrade head`.
- pytest config: `asyncio_mode = "auto"`, a registered `committed` marker, `--cov=app --cov-fail-under=85`. Coverage enforcement starts in Task 12, so until then run with `--no-cov`.

- [ ] **Step 1: Create the branch and start Postgres.**
  Run `git checkout -b feat/backend-v1` and `docker compose -f compose.dev.yml up -d postgres`.
  Expected: the `postgres` container is healthy, and both `linkforge` and `linkforge_test` databases exist (created by the init SQL).
- [ ] **Step 2: Write the failing tests.**

```python
# tests/unit/test_config.py
@pytest.mark.parametrize("bad", [None, "change-me", "short"])
def test_settings_rejects_missing_default_or_short_secret_key(monkeypatch, bad): ...
    # with pytest.raises(ValidationError)

# tests/integration/test_health.py
async def test_health_live_returns_200(client):
    r = await client.get("/health/live"); assert r.status_code == 200 and r.json() == {"status": "ok"}
async def test_health_ready_returns_200_when_db_reachable(client):
    r = await client.get("/health/ready"); assert r.json() == {"status": "ok", "database": "ok"}
async def test_health_ready_returns_503_when_db_unreachable(client, broken_db): ...
@pytest.mark.parametrize("env,status", [("dev", 200), ("prod", 404)])
async def test_openapi_docs_only_exposed_in_dev(env, status): ...   # GET /api/docs (spec §8: dev only)
```

- [ ] **Step 3: Run the tests and confirm they fail.**
  Run `cd backend && pip install -e ".[dev]" && pytest tests/unit/test_config.py tests/integration/test_health.py -v --no-cov`.
  Expected: FAIL (import errors).
- [ ] **Step 4: Implement** `Settings`, `db.py`, `create_app()` with a `/health` router, and an empty Alembic baseline. The readiness check runs `SELECT 1` with a 2-second timeout.
- [ ] **Step 5: Run the tests again.** Expected: PASS.
- [ ] **Step 6: Commit.** `git commit -m "feat: project skeleton, settings, db session, health checks"`

---

### Task 2: Errors, request IDs, structured logs and the origin check

**Files:**
- Create: `backend/app/core/errors.py`, `backend/app/core/logging.py`, `backend/app/core/middleware.py`, `backend/app/core/security.py`
- Modify: `backend/app/main.py`, to register the handlers and middleware.
- Test: `backend/tests/integration/test_errors_and_middleware.py`, `backend/tests/unit/test_security.py`

**Interfaces:**
- Produces:
  - **Error types:** `AppError(code: str, message: str, *, status: int, errors: list[dict] | None = None)`, with subclasses `ValidationFailed(422)`, `NotFound(404)`, `Conflict(409)`, `Unauthenticated(401)`, `Forbidden(403)`, `RateLimited(429, retry_after_seconds: int)` and `Gone(410)`.
  - `register_error_handlers(app)` maps `AppError`, FastAPI's `RequestValidationError` (→ 422 with `errors[]`) and unknown exceptions (→ 500 with a generic body) to Problem Details JSON.
  - **Request IDs:** `RequestIdMiddleware` reads or creates `X-Request-ID`. An incoming value is kept only if it matches `^[A-Za-z0-9-]{8,64}$`. The ID goes into a contextvar and the response header.
  - **Logging:** `configure_logging()` produces JSON logs with `request_id`. The access log has `method`, `route`, `status` and `duration_ms`, and **never** includes the client IP. Uvicorn's own access log is disabled.
  - **Origin check:** `OriginCheckMiddleware` returns 403 `origin_mismatch` for POST, PUT, PATCH and DELETE requests under `/api/` whose `Origin` doesn't equal `ALLOWED_ORIGIN`.
  - **Security helpers:** `new_session_token() -> str`, `sha256_bytes(s: str) -> bytes`, `ip_fingerprint(ip: str) -> bytes` (HMAC-SHA256 with `SECRET_KEY`), and `client_ip(request) -> str | None`, which uses `X-Real-IP` and falls back to `request.client.host`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_app_error_renders_problem_details(client_with_raising_route):
    body = (await client_with_raising_route.get("/boom-conflict")).json()
    assert body["status"] == 409 and body["code"] == "alias_taken" and "request_id" in body
async def test_unknown_exception_returns_generic_500_without_details(...): assert "Traceback" not in r.text
async def test_request_id_is_generated_and_echoed(client): assert len(r.headers["X-Request-ID"]) >= 8
async def test_invalid_incoming_request_id_is_replaced(client): ...  # header "../../etc" → new id
async def test_post_with_foreign_origin_returns_403(client): r = await client.post("/api/v1/x", headers={"Origin": "https://evil.example"}); assert r.json()["code"] == "origin_mismatch"
async def test_get_with_foreign_origin_is_allowed(client): ...
def test_ip_fingerprint_is_deterministic_and_not_the_ip(): assert ip_fingerprint("1.2.3.4") == ip_fingerprint("1.2.3.4") and b"1.2.3.4" not in ...
def test_access_log_never_contains_client_ip(caplog_json, client): ...  # request with X-Real-IP 203.0.113.9 → "203.0.113.9" absent from all records
```

- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/integration/test_errors_and_middleware.py tests/unit/test_security.py -v --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement** the interfaces above. Use python-error-handling patterns: chain causes with `raise … from e`, and never use a bare `except Exception` outside the 500 handler.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: problem-details errors, request ids, json logs, origin check"`

---

### Task 3: Auth — users table and registration (no email enumeration)

**Files:**
- Create: `backend/alembic/versions/0001_auth.py`, which creates `users`, the `auth_user_status` view, `sessions` and `auth_attempts`, using the DDL in spec §7 exactly.
- Create: `app/modules/auth/{models,repository,service,router,schemas,public,passwords}.py`
- Test: `tests/integration/auth/test_register.py`, `tests/unit/auth/test_passwords.py`

**Interfaces:**
- Produces:
  - `passwords.hash_password(raw: str) -> str` and `passwords.verify_password(raw: str, hashed: str) -> bool`. Both are async and run off the event loop.
  - `passwords.DUMMY_HASH`, precomputed at import.
  - `POST /api/v1/auth/register` with body `RegisterIn{name, email, password}`. It returns 202 `{"message": "Registration received. Log in to continue."}` and sets no cookie.
  - `auth_attempts` rows have `kind='register'`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_register_new_email_returns_202_and_creates_user(client, db_session): ...
async def test_register_existing_email_returns_identical_response_and_keeps_old_password(client):
    r1 = await register(client, "a@x.io", "first-pass-1"); r2 = await register(client, "A@X.io ", "second-pass-2")
    assert (r1.status_code, r1.json(), r1.cookies) == (r2.status_code, r2.json(), r2.cookies) == (202, MSG, {})
    assert (await login(client, "a@x.io", "first-pass-1")).status_code == 200   # after Task 4; mark xfail until then
async def test_register_never_sets_cookie(client): assert "lf_session" not in r.cookies
@pytest.mark.parametrize("pw", ["short7c", "x" * 129])
async def test_register_rejects_password_length(client, pw): assert r.status_code == 422
async def test_register_rejects_bad_email_and_empty_name(client): ...
async def test_register_rate_limit_11th_attempt_per_ip_returns_429_with_retry_after(client): ...
async def test_register_hashes_password_in_both_paths(client, monkeypatch): ...  # spy: hash_password called for new AND existing
@pytest.mark.committed
async def test_concurrent_registration_same_new_email_both_202_one_row(committed_client): ...   # Review Focus 4
def test_hash_and_verify_roundtrip(): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/integration/auth tests/unit/auth -v --no-cov`. Expected: FAIL.
- [ ] **Step 3: Implement the migration**, then `auth.service.register(session, data, ip) -> None`.
  1. Rate-limit check.
  2. Always hash the password.
  3. `INSERT … ON CONFLICT ((lower(email))) DO NOTHING`.
  4. Record the attempt.

  It never raises on a duplicate email.
- [ ] **Step 4: Run the tests again.** Expected: PASS, except the login assertion, which stays xfail until Task 4.
- [ ] **Step 5: Commit.** `git commit -m "feat(auth): users schema and non-enumerating registration"`

---

### Task 4: Auth — login, logout, sessions and the current user

**Files:**
- Modify: `app/modules/auth/{service,repository,router,schemas,public}.py`
- Test: `tests/integration/auth/test_login_sessions.py`

**Interfaces:**
- Produces in `auth.public`:
  - `CurrentUser` (a frozen dataclass): `id: UUID`, `name: str`, `email: str`, `status: str`, `is_operator: bool`.
  - **`require_user`**, a FastAPI dependency: 401 `not_authenticated` if there's no valid session. 403 `account_pending_deletion` if `status == 'pending_deletion'`. Otherwise it returns a `CurrentUser`.
  - **`require_user_allow_pending`**: the same, but it lets pending-deletion users through. Used only by `GET /me`, cancelling a deletion, and logout.
- Endpoints:
  - `POST /api/v1/auth/login` returns 200 with the `MeOut` body and sets the cookie.
  - `POST /api/v1/auth/logout` returns 204 and clears the cookie.
  - `GET /api/v1/me` returns `MeOut{id, name, email, status, deletion_scheduled_for: datetime | None}`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_login_success_sets_httponly_samesite_lax_cookie(client): ...  # parse Set-Cookie attributes
async def test_login_wrong_password_and_unknown_email_return_same_401_body(client): assert r1.json()["detail"] == r2.json()["detail"] == "Invalid email or password"
async def test_login_unknown_email_still_runs_argon2_verify(client, spy_verify): assert spy_verify.called
async def test_login_suspended_user_gets_same_generic_401(client, make_user): ...
async def test_login_email_is_case_and_whitespace_insensitive(client): ...
async def test_sixth_failed_login_for_email_within_15min_returns_429(client): ...
async def test_twenty_first_failed_login_per_ip_returns_429(client): ...
async def test_session_token_stored_only_as_sha256(client, db_session): ...  # raw cookie value not in sessions table
async def test_logout_deletes_session_and_later_requests_get_401(client): ...
async def test_session_idle_7d_or_absolute_30d_is_rejected(client, db_session): ...  # age rows directly
async def test_last_seen_written_at_most_every_5_minutes(client, db_session): ...
async def test_pending_deletion_user_can_login_and_read_me_only(client, make_user):  # A1
    assert (await client.get("/api/v1/me")).status_code == 200
    assert (await client.get("/api/v1/links")).json()["code"] == "account_pending_deletion"   # route stub added here
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the login, logout and session code. `login` checks the rate limit first. For an unknown email it verifies against `DUMMY_HASH`, so response time can't reveal whether the email exists. It records the attempt, and on success creates a session with `expires_at = now + 30d`. Add a temporary `GET /api/v1/links` stub guarded by `require_user`. Task 7 replaces it.
- [ ] **Step 4: Run the tests again, including the Task 3 xfail.** Remove the xfail marker. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(auth): login, logout, sessions, current-user guards"`

---

### Task 5: Auth — change password, account deletion request and cancel

**Files:**
- Modify: `app/modules/auth/{service,repository,router,schemas,public}.py`
- Test: `tests/integration/auth/test_account.py`

**Interfaces:**
- Endpoints:
  - `POST /api/v1/me/password` with `{current_password, new_password}` returns 204 and revokes all *other* sessions.
  - `POST /api/v1/me/deletion-request` with `{password}` returns 202. It sets `status='pending_deletion'` and `deletion_requested_at=now`, and revokes **all** sessions.
  - `DELETE /api/v1/me/deletion-request` uses `require_user_allow_pending` and returns 204. It sets `status='active'` and clears `deletion_requested_at`.
- Produces in `auth.public`, all async and all taking `session` first:
  - `get_user_by_email(email) -> CurrentUser | None`
  - `set_status(user_id, status: Literal['active','suspended']) -> None`. Suspending also revokes sessions.
  - `revoke_all_sessions(user_id) -> int`
  - `set_password(user_id, raw: str) -> None`
  - `set_operator(user_id, flag: bool) -> None`
  - `count_operators() -> int`
  - `users_due_for_purge(now) -> list[UUID]`, meaning pending for at least 30 days
  - `purge_user(user_id) -> None`
  - `delete_expired(now) -> int`, which removes expired sessions and auth attempts older than 24 hours

- [ ] **Step 1: Write the failing tests.**

```python
async def test_change_password_wrong_current_returns_422_field_error(client): assert r.status_code == 422 and r.json()["errors"][0]["field"] == "current_password"
async def test_change_password_keeps_current_session_revokes_others(client, second_client): ...
async def test_deletion_request_wrong_password_rejected_and_status_unchanged(client): ...
async def test_deletion_request_revokes_all_sessions_and_sets_pending(client, db_session): ...
async def test_cancel_deletion_restores_active_status(client): ...
async def test_users_due_for_purge_returns_only_30_day_old_requests(db_session, make_user): ...
```

  Decision: a wrong current password returns **422**, with `errors=[{"field":"current_password","message":"is incorrect"}]`. Pin this in the test.
- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement** the endpoints and the public functions.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(auth): change password, account deletion request and cancel"`

---

### Task 6: Links — schema, URL validation and alias validation

**Files:**
- Create: `alembic/versions/0002_links.py`, which creates `short_codes`, `links` and `link_destinations` exactly as in §7.
- Create: `app/modules/links/validation.py`, `app/modules/links/codes.py`, `app/modules/links/models.py`
- Test: `tests/unit/links/test_validation.py`, `tests/unit/links/test_codes.py`

**Interfaces:**
- Produces:
  - **`validate_destination(url: str, public_host: str) -> str`.** It returns the normalized URL, with the hostname converted to its ASCII form (IDNA). On failure it raises `ValidationFailed` with field `destination_url` and one of these error codes:
    - `scheme_not_allowed`
    - `missing_host`
    - `too_long`
    - `invalid_characters`
    - `self_referential`
    - `credentials_not_allowed` (Review Focus 2)
  - **`normalize_alias(alias: str) -> str`.** It lowercases and checks the regex and the reserved words. On failure it raises `ValidationFailed` with field `alias` and code `invalid_format` or `reserved`.
  - **`generate_code() -> str`**, which returns 7 characters.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://x.io"])
def test_rejects_non_http_schemes(url): ...
def test_rejects_missing_host(): validate("https:///path")
def test_rejects_over_2048_chars(): ...
@pytest.mark.parametrize("url", ["https://a.io/x y", "https://a.io/\r\nSet-Cookie:x"])
def test_rejects_whitespace_and_control_chars(url): ...
def test_rejects_own_public_host_case_insensitive(): validate("https://LinkForge.local/abc", public_host="linkforge.local")
def test_rejects_userinfo_credentials(): validate("https://paypal.com@evil.example/")       # Review Focus 2
def test_idn_host_is_punycoded(): assert validate("https://bücher.de/x").startswith("https://xn--bcher-kva.de")
def test_keeps_path_query_fragment_and_port(): ...
@pytest.mark.parametrize("alias,ok", [("ab", False), ("abc", True), ("-abc", False), ("abc-", False), ("a" * 50, True), ("a" * 51, False), ("Spring-Sale", True), ("api", False), ("APP", False)])
def test_alias_rules(alias, ok): ...
def test_generate_code_is_7_chars_lowercase_alnum(): assert re.fullmatch(r"[a-z0-9]{7}", generate_code())
async def test_short_codes_check_constraint_rejects_one_char_code(db_session): ...  # DB-level
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use `urllib.parse.urlsplit` and `idna` (or Python's built-in `str.encode("idna")`), with no new dependency.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(links): schema and destination/alias validation"`

---

### Task 7: Links — create, get, list, search and alias availability

**Files:**
- Modify or create: `app/modules/links/{repository,service,router,schemas,public}.py`. This replaces the Task 4 stub route.
- Test: `tests/integration/links/test_create_list.py`

**Interfaces:**
- Consumes: `auth.public.require_user`, `CurrentUser`.
- Produces:
  - `LinkOut{id, code, short_url, is_custom_alias, title, destination_url, destination_version, status: Literal['active','deleted','disabled'], deleted_at, created_at, updated_at}`.
    - `status` is `disabled` if `disabled_at` is set, otherwise `deleted` if `deleted_at` is set.
    - `short_url` is `f"{scheme}://{PUBLIC_HOST}/{code}"`.
  - `POST /api/v1/links` returns 201 `LinkOut`.
  - `GET /api/v1/links/{link_id}` returns 200, or 404 if the link isn't owned by the caller or isn't a valid UUID.
  - `GET /api/v1/links?status=active|deleted&q=&limit=20&cursor=` returns 200 `{items: [LinkOut], next_cursor: str | None}`.
    - `limit` is 1–100.
    - The cursor is opaque base64 of `(created_at, id)`, with ordering `created_at DESC, id DESC`.
    - `q` is an `ILIKE` match on code, title or destination.
    - The `active` filter includes disabled links.
  - `GET /api/v1/aliases/{alias}/availability` returns 200 `{available: bool, reason: 'taken'|'reserved'|'invalid_format'|None}`.
  - `links.public.get_owned_link(session, owner_id, link_id) -> LinkRef(id, code, deleted_at, disabled_at)`, which raises `NotFound`.
  - `links.public.owned_link_ids(session, owner_id, ids: list[UUID]) -> set[UUID]`.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_create_with_random_code_returns_201_and_version_1_history(client, db_session): ...
async def test_create_with_alias_stores_lowercase(client): assert r.json()["code"] == "spring-sale"
async def test_create_with_taken_alias_returns_409_alias_taken(client): ...
async def test_create_with_retired_alias_returns_409(client, db_session): ...  # insert short_codes row with retired_at
async def test_code_collision_retries_then_succeeds(client, monkeypatch): ...  # generate_code yields a taken code first
async def test_create_rate_limit_101st_per_hour_returns_429(client, db_session): ...
async def test_get_other_users_link_returns_404(client, other_user_link): ...
async def test_get_malformed_uuid_returns_404_not_422(client): ...
async def test_list_paginates_with_stable_cursor_and_limit_bounds(client): ...  # 25 links → 20 + 5; limit=101 → 422
async def test_list_filters_deleted_and_searches_q(client): ...
async def test_alias_availability_reports_taken_reserved_invalid(client): ...
async def test_alias_availability_rate_limited_61st_per_minute(client): ...
@pytest.mark.committed
async def test_concurrent_same_alias_one_201_one_409(committed_client): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **Create** runs in one transaction: insert `short_codes`, then `links`, then `link_destinations` version 1.
  - **Code collisions:** on a unique violation for a generated code, retry up to 5 times, then raise a 500 that gets logged. For an alias, raise `Conflict("alias_taken")`.
  - **Availability rate limit:** the per-minute counter lives in-process (a dict keyed by user and minute, per worker). That's acceptable for v1, and the limitation is documented in a code comment.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(links): create, get, list, search, alias availability"`

---

### Task 8: Links — edit destination, history, delete and restore

**Files:**
- Modify: `app/modules/links/{repository,service,router,schemas,public}.py`
- Test: `tests/integration/links/test_edit_delete.py`

**Interfaces:**
- Endpoints:
  - `PATCH /api/v1/links/{id}` with `{destination_url?, title?}` returns 200 `LinkOut`.
    - Sending `code` or `alias` gives 422.
    - A disabled link gives 403 `link_disabled`.
    - A deleted link gives 404.
  - `GET /api/v1/links/{id}/history` returns `{items: [{version, url, previous_url, changed_by, created_at}]}`, newest first. It also works for soft-deleted links.
  - `DELETE /api/v1/links/{id}` returns 204 and is idempotent.
  - `POST /api/v1/links/{id}/restore` returns 200 `LinkOut`. It returns 404 if the link isn't deleted or was deleted more than 30 days ago.
- Produces in `links.public`:
  - `history(session, link_id) -> list[DestinationVersion]`
  - `set_disabled(session, link_id, disabled: bool) -> None`
  - `get_link_by_code(session, code) -> LinkAdminView | None`, with fields `id, code, owner_id, status, destination_url, destination_version`

- [ ] **Step 1: Write the failing tests.**

```python
async def test_edit_destination_increments_version_and_keeps_code(client): ...
async def test_history_shows_previous_and_new_url_and_editor(client): ...
async def test_edit_validates_new_url_same_rules(client): ...  # javascript: → 422
async def test_edit_title_only_does_not_create_version(client): ...
async def test_edit_disabled_link_returns_403_link_disabled(client, db_session): ...
async def test_edit_rate_limit_61st_per_hour_returns_429(client): ...
async def test_delete_then_restore_within_30_days(client): ...
async def test_restore_after_30_days_returns_404(client, db_session): ...
async def test_delete_disabled_link_is_allowed(client, db_session): ...
@pytest.mark.committed
async def test_concurrent_edits_produce_distinct_versions(committed_client): ...  # 2 parallel PATCH → versions {2,3}
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** The edit runs `SELECT … FOR UPDATE` on the link row, inserts version `n+1`, and updates `destination_url` and `destination_version` in one transaction. The edit rate limit counts this user's `link_destinations` rows with version > 1 created in the last hour.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(links): edit destination with history, soft delete, restore"`

---

### Task 9: Code resolution and the redirect module

**Files:**
- Modify: `app/modules/links/{repository,public}.py`
- Create: `app/modules/redirect/router.py`, `app/modules/redirect/unavailable.html`, `backend/.importlinter`
- Test: `tests/integration/test_redirect.py`, `tests/test_architecture.py`

**Interfaces:**
- Produces:
  - `links.public.resolve_code(session, code: str) -> Target | Unavailable | NotFoundCode`.
    - `Target(link_id: UUID, url: str, version: int)`.
    - `Unavailable` and `NotFoundCode` are singleton dataclasses.
    - It is one SQL statement: `short_codes` with `LEFT JOIN links` and `LEFT JOIN auth_user_status`.
  - `GET /{code}` and `GET /{code}/` (also `HEAD`):
    - The code is lowercased.
    - A code not matching `^[a-z0-9-]{1,50}$` returns 404 directly.
    - Otherwise: 302 plus `Location` and `Cache-Control: no-store`; or 404; or 410 with the HTML page and `Cache-Control: no-store`.
    - For `GET` only, the redirect then schedules `BackgroundTasks.add_task(analytics.public.record_click, ClickInput(...))`. Task 10 provides that function, so until then wire a no-op stub in `analytics/public.py`.
    - `GET /` redirects with 302 to `/app/`.
  - **`.importlinter` contracts:**
    - a layers contract: `redirect | analytics | links | auth`, with `admin` above all
    - independence: `auth` imports no other module
    - forbidden: any import of `app.modules.*.(models|repository|service)` from another module

- [ ] **Step 1: Write the failing tests.**

```python
async def test_active_code_redirects_302_with_no_store(client, link): assert (r.status_code, r.headers["location"], r.headers["cache-control"]) == (302, link.destination_url, "no-store")
@pytest.mark.parametrize("path", ["/SPRING-SALE", "/spring-sale/"])
async def test_case_and_trailing_slash_variants_redirect(client, path): ...      # Review Focus 1
@pytest.mark.parametrize("path", ["/sa%20le", "/a.b", "/" + "x" * 51])
async def test_non_matching_paths_return_404_not_500(client, path): ...         # Review Focus 1
async def test_unknown_code_returns_404(client): ...
@pytest.mark.parametrize("state", ["deleted", "disabled", "owner_suspended", "owner_pending_deletion", "retired", "code_without_link"])
async def test_unavailable_states_return_410_generic_page(client, state): assert "This link is unavailable" in r.text and state not in r.text
async def test_head_returns_same_status_and_records_no_click(client, spy_record_click): ...
async def test_root_redirects_to_app(client): ...
async def test_redirect_after_destination_edit_uses_new_url(client): ...
def test_import_contracts_pass(): assert subprocess.run(["lint-imports"], cwd=BACKEND).returncode == 0
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** Register the redirect router **last**, so `/api` and `/health` match first.
- [ ] **Step 4: Run the tests again, plus `lint-imports`.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(redirect): single-query code resolution, 302/404/410, import contracts"`

---

### Task 10: Analytics — click enrichment and recording (privacy-critical)

**Files:**
- Create: `alembic/versions/0003_analytics.py`, which creates `clicks` and `click_daily` exactly as in §7.
- Create: `app/modules/analytics/{models,repository,service,public,enrichment,geo}.py`, `backend/scripts/fetch_geoip.py`
- Test: `tests/unit/analytics/test_enrichment.py`, `tests/integration/analytics/test_record_click.py`

**Interfaces:**
- Produces:
  - **`ClickInput`**, a frozen dataclass with `link_id: UUID`, `version: int`, `ip: str | None`, `user_agent: str | None`, `referer: str | None`, `clicked_at: datetime`.
  - **`analytics.public.record_click(data: ClickInput) -> None`**. It opens its **own** session from `SessionMaker`, because the request session is closed by then. It catches **all** exceptions and logs `click_record_failed` with `link_id` and `request_id`, but never the IP, and never re-raises.
  - **`enrichment.parse_user_agent(ua: str | None) -> UAInfo(device_type, browser, os, is_bot)`.**
    - An empty or missing user agent gives `("other", "Other", "Other", False)`.
    - Spiders give `device_type="bot"` and `is_bot=True`.
    - Bots also include any user agent containing one of: `Slackbot`, `facebookexternalhit`, `Twitterbot`, `WhatsApp`, `LinkedInBot`, `Discordbot`, `TelegramBot`, `Googlebot`, `bingbot`.
    - `browser` and `os` are truncated to 50 characters.
  - **`enrichment.referrer_host(ref: str | None) -> str | None`.** It returns the lowercase hostname only, or `None` for empty input, invalid input or an input without http(s). It truncates to 253 characters.
  - **`geo.CountryLookup`**, a protocol with `country(ip: str) -> str | None`.
    - `MaxMindCountryLookup(path)` opens the `.mmdb` once per process.
    - `NullCountryLookup` is used if the file is missing; it logs a warning once at startup.
    - Invalid IPs return `None`.
  - **`scripts/fetch_geoip.py`** downloads `https://download.db-ip.com/free/dbip-country-lite-{YYYY-MM}.mmdb.gz` into `backend/data/dbip-country-lite.mmdb`. This is a free download under the CC BY 4.0 licence.

- [ ] **Step 1: Write the failing tests.**

```python
@pytest.mark.parametrize("ua", [None, "", "   ", "\x00garbage" * 50])
def test_parse_user_agent_handles_missing_or_garbage(ua): assert parse_user_agent(ua).browser == "Other"   # Review Focus 3
def test_known_preview_bots_flagged(): assert parse_user_agent("Slackbot-LinkExpanding 1.0").is_bot
def test_mobile_safari_parsed(): ...
@pytest.mark.parametrize("ref,expected", [("https://Mail.Google.com/x?token=s", "mail.google.com"), ("", None), ("not a url", None), ("javascript:x", None)])
def test_referrer_host(ref, expected): ...
def test_country_lookup_ipv4_ipv6_invalid(fake_mmdb): ...  # small test .mmdb built in fixture, or a stub CountryLookup
@pytest.mark.committed
async def test_redirect_records_click_with_enriched_fields(committed_client, link): ...
@pytest.mark.committed
async def test_no_raw_ip_persisted_anywhere(committed_client, link, caplog):          # anti-goal
    await committed_client.get(f"/{link.code}", headers={"X-Real-IP": "203.0.113.77"})
    assert "203.0.113.77" not in dump_all_tables_as_text() and "203.0.113.77" not in caplog.text
@pytest.mark.committed
async def test_missing_headers_still_record_click(committed_client, link): ...       # Review Focus 3
@pytest.mark.committed
async def test_redirect_succeeds_when_record_click_raises(committed_client, link, monkeypatch): assert r.status_code == 302
async def test_head_request_records_nothing(...): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** Replace the Task 9 stub. Load the country lookup once in the app lifespan and pass it to `record_click` through a module-level holder set at startup.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(analytics): privacy-preserving click enrichment and recording"`

---

### Task 11: Analytics — reporting endpoints

**Files:**
- Modify: `app/modules/analytics/{repository,service,router,schemas}.py`
- Test: `tests/integration/analytics/test_reports.py`

**Interfaces:**
- Consumes: `links.public.get_owned_link`, `links.public.owned_link_ids`, `auth.public.require_user`.
- Endpoints:
  - **`GET /api/v1/links/{id}/analytics?range=7d|30d|90d|12m&include_bots=false`** returns `AnalyticsOut`:
    - `total: int`
    - `daily: [{day: date, clicks: int}]`, zero-filled with one entry per UTC day in the range. `12m` means 365 days.
    - `countries`, `devices`, `browsers`, `os`, `referrers`: top 10 each, as `[{value: str | None, clicks: int}]`
    - `versions: [{version: int, clicks: int}]`
    - It works for soft-deleted links (read-only). Another user's link gets 404.
  - **`GET /api/v1/analytics/link-summaries?link_ids=a,b,…`** returns `{items: [{link_id, clicks_30d}]}`.
    - At most 100 IDs, otherwise 422.
    - Bots are excluded.
    - Unowned IDs are silently left out.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_link_with_no_clicks_returns_zero_filled_series_and_empty_breakdowns(client, link):   # Review Focus 5
    body = (await client.get(f"/api/v1/links/{link.id}/analytics?range=7d")).json()
    assert body["total"] == 0 and len(body["daily"]) == 7 and all(d["clicks"] == 0 for d in body["daily"]) and body["countries"] == []
async def test_bots_excluded_by_default_included_with_flag(client, seeded_clicks): ...
async def test_breakdowns_top_10_ordered_desc(client, seeded_clicks): ...
async def test_versions_split_after_destination_edit(client, seeded_clicks): ...
async def test_invalid_range_returns_422(client): ...
async def test_other_users_link_analytics_returns_404(client, other_user_link): ...
async def test_deleted_link_analytics_still_readable(client, deleted_link): ...
async def test_link_summaries_omits_unowned_ids_and_caps_at_100(client): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** Write the daily series with `generate_series` on the SQL side and a `LEFT JOIN`. Seed fixtures insert `clicks` rows directly.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(analytics): per-link report and dashboard summaries"`

---

### Task 12: Admin CLI, audit log and operator runbook

**Files:**
- Create: `alembic/versions/0004_admin.py`, which creates `admin_audit_log` as in §7.
- Create: `app/modules/admin/{models,repository,service,cli}.py`, `app/cli.py`, `docs/operations.md`
- Modify: `pyproject.toml`, adding the entry point `linkforge = "app.cli:main"` and enabling the coverage gate.
- Test: `tests/integration/admin/test_cli.py`, which uses Typer's `CliRunner` against the test DB.

**Interfaces:**
- Consumes: `auth.public` (`get_user_by_email`, `set_status`, `revoke_all_sessions`, `set_password`, `set_operator`, `count_operators`) and `links.public` (`get_link_by_code`, `set_disabled`, `history`).
- Produces the CLI commands exactly as in spec §11.
  - Every mutating command validates `--operator`: it must be active with `is_operator`, except during the bootstrap `make-operator`.
  - The change and its `admin_audit_log` row are written in **one transaction**.
  - Exit codes: `0` for success, `1` for a not-found target, `2` for an unauthorized operator or an invalid state.
  - `reset-password` prints the temporary password once: 16 characters from `secrets.choice` over letters and digits.

- [ ] **Step 1: Write the failing tests.**

```python
def test_bootstrap_make_operator_only_when_none_exist(cli, users): ...   # second bootstrap → exit 2
def test_make_operator_after_bootstrap_requires_operator_flag(cli): ...
def test_revoke_last_operator_refused(cli): ...
def test_non_operator_cannot_disable_link_exit_2_and_no_audit_row(cli): ...
def test_disable_link_blocks_redirect_and_writes_audit_row(cli, client, link): ...  # then GET /{code} → 410
def test_enable_link_restores_redirect(cli, client, link): ...
def test_suspend_user_revokes_sessions_and_410s_links_restore_reverses(cli, client): ...
def test_reset_password_prints_16_char_temp_and_revokes_sessions(cli): ...
def test_audit_rows_contain_ids_only_no_emails_or_urls(cli, db_session): ...
def test_unknown_code_or_email_exit_1_with_clear_message(cli): ...
def test_show_link_prints_status_and_history(cli): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement**, then write `docs/operations.md` covering each command, an example of it, what it audits, the first-time bootstrap, and the "shell access is the real gate" note.
- [ ] **Step 4: Run the full suite with coverage.** Run `pytest -v`. Expected: PASS, with coverage of at least 85%.
- [ ] **Step 5: Commit.** `git commit -m "feat(admin): audited operator CLI and runbook"`

---

### Task 13: Maintenance — purges, rollups and retention

**Files:**
- Create: `app/modules/admin/maintenance.py`
- Modify: `app/modules/admin/cli.py` (the `maintenance run` command), `analytics/public.py`, `links/public.py`
- Test: `tests/integration/admin/test_maintenance.py`

**Interfaces:**
- Consumes and adds, all async and all taking `session`:
  - `links.public.links_due_for_purge(now) -> list[UUID]`, meaning deleted at least 30 days ago
  - `links.public.link_ids_of_user(user_id) -> list[UUID]`
  - `links.public.purge_link(link_id) -> None`, which sets `short_codes.retired_at = now` and deletes the link
  - `analytics.public.delete_clicks_for_link(link_id, batch: int = 5000) -> int`
  - `analytics.public.rollup_and_expire(now) -> RollupResult(days_rolled, clicks_deleted)`
  - `auth.public.users_due_for_purge`, `purge_user` and `delete_expired`
- Produces `maintenance.run(now: datetime) -> MaintenanceReport`. It runs under `pg_try_advisory_lock(hashtext('linkforge_maintenance'))`, and if the lock is held it returns `skipped=True`. The order is:
  1. purge due links (clicks in batches first, then `purge_link`)
  2. purge due users (their links as in step 1, then `purge_user`)
  3. roll up and expire clicks
  4. delete expired sessions and auth attempts
  5. delete audit rows older than 730 days

  It logs a JSON summary and is idempotent.

- [ ] **Step 1: Write the failing tests.**

```python
async def test_link_deleted_31_days_ago_is_purged_and_code_retired(db_session): ...
async def test_link_deleted_29_days_ago_is_kept(db_session): ...
async def test_purged_code_cannot_be_reused(client, db_session): ...   # create with same alias → 409
async def test_account_purge_removes_user_links_clicks_and_retires_codes(db_session): ...
async def test_rollup_writes_click_daily_then_deletes_clicks_older_than_365d(db_session): ...
async def test_rollup_is_idempotent_on_second_run(db_session): ...
async def test_expired_sessions_and_old_auth_attempts_deleted(db_session): ...
async def test_audit_rows_older_than_730_days_deleted(db_session): ...
@pytest.mark.committed
async def test_concurrent_runs_second_is_skipped(committed_session_pair): ...
```

- [ ] **Step 2: Run the tests and confirm they fail.** Expected: FAIL.
- [ ] **Step 3: Implement.** `click_daily` upserts use `ON CONFLICT (link_id, day) DO UPDATE`, and only days older than today (UTC) are rolled up.
- [ ] **Step 4: Run the tests again.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(admin): maintenance job for purges, rollups and retention"`

---

### Task 14: Production-like Docker Compose stack, Nginx and README

**Files:**
- Create: `backend/Dockerfile`, `compose.yml`, `infra/nginx/nginx.conf`, `infra/nginx/app-placeholder/index.html`, `README.md`, `scripts/smoke.sh`
- Modify: `.env.example`

**Interfaces:**
- `compose.yml` services:
  - `postgres:18`, with a named volume and a health check
  - `migrate`, which runs `alembic upgrade head` once
  - `api`, depending on `migrate` completing successfully
  - `maintenance`, running `while true; do linkforge maintenance run; sleep 3600; done`
  - `nginx`, exposing `localhost:8080`
- The Dockerfile is multi-stage on `python:3.12-slim` with a pinned patch tag. It runs as a non-root user, the GeoIP file is mounted rather than baked in, and it has a `HEALTHCHECK` against `/health/live`.
- **Nginx routing:**
  - `/app/` → static placeholder files
  - `/` → `302 /app/` (handled by the app)
  - `/api/`, `/health/` and everything else → `api`
- **Nginx headers:** sets `X-Real-IP $remote_addr` toward the API. Security headers are as in §9.5: CSP with `style-src 'self' 'unsafe-inline'`, `nosniff`, `Referrer-Policy`, `frame-ancestors 'none'`.
- **Nginx access log:** a custom `log_format` **without** `$remote_addr`.
- The placeholder page includes the DB-IP attribution, and so does the README (A4).

- [ ] **Step 1: Write the smoke test script.** `scripts/smoke.sh` runs:
  1. `docker compose up -d --build` and waits for health.
  2. Registers, logs in and creates a link with curl.
  3. `GET /<code>`, expecting 302.
  4. Checks that the response headers include the CSP.
  5. Checks that `docker compose logs nginx api` does **not** contain the test client IP `172.` or `127.0.0.1`.
  6. Exits non-zero on any failure.
- [ ] **Step 2: Run it and confirm it fails.** Run `bash scripts/smoke.sh`. Expected: FAIL, because there is no `compose.yml` yet.
- [ ] **Step 3: Implement** the Dockerfile, `compose.yml`, `nginx.conf`, the placeholder and the README. The README covers prerequisites, `.env` setup, `fetch_geoip`, dev and prod-like run commands, tests, the CLI bootstrap, the DB-IP credit, and rollback (switch back to the previous image tag; `alembic downgrade -1`). It also has a "Before production" note: enable HSTS, set `COOKIE_SECURE=true`, use the real HTTPS `ALLOWED_ORIGIN`, and set `ENV=prod`.
- [ ] **Step 4: Run the smoke test again.** Expected: `SMOKE OK`. Also run `alembic downgrade base && alembic upgrade head` against the dev DB, and expect no errors.
- [ ] **Step 5: Commit.** `git commit -m "feat(infra): production-like compose stack, nginx, readme"`

---

### Task 15: Load test and benchmark record

**Files:**
- Create: `loadtest/seed.py`, `loadtest/locustfile.py`, `docs/benchmarks/README.md`, `docs/benchmarks/2026-MM-DD-local-baseline.md`, written after the run.

**Interfaces:**
- **`seed.py --links 10000`** creates a load-test user and 10,000 links directly in the DB, then writes `loadtest/results/codes.txt`. That folder is git-ignored.
- **`locustfile.py`** has two user classes:
  - `RedirectUser`, weight 95. It picks codes with a Zipf distribution (s = 1.1), sends `GET /{code}` with `allow_redirects=False`, and counts a 302 as success.
  - `DashboardUser`, weight 5. It logs in, then calls `GET /api/v1/links` and the analytics endpoint.

- [ ] **Step 1: Run the seed script and a short check run.** Run `python loadtest/seed.py --links 10000 && locust -f loadtest/locustfile.py --headless -u 50 -r 10 -t 30s --host http://localhost:8080`. Expected: the run completes with a 0% error rate.
- [ ] **Step 2: Run the baseline.** Ramp up to the highest user count the laptop sustains, and record:
  - requests per second
  - p50, p95 and p99 latency
  - error rate
  - `docker stats` CPU and memory per container
  - the machine's specifications
- [ ] **Step 3: Write `docs/benchmarks/2026-MM-DD-local-baseline.md`.** Include the numbers, the bottleneck observed (Postgres CPU, API workers, or the load generator) and a Phase 2 recommendation. **Use real numbers only.** The header must say: "Local, indicative — not production proof. The 1,000 RPS / p95 < 50 ms target is a future production validation goal."
- [ ] **Step 4: Commit.** `git commit -m "perf: locust load test and local baseline benchmark"`

---

### Task 16: Security hardening pass

**Files:** fixes wherever the findings point. Findings and how they were handled go in `docs/security/2026-MM-DD-v1-review.md`.

- [ ] **Step 1: Run the scans.** Run the insecure-defaults audit (`/insecure-defaults:audit` on `backend/` and `infra/`), static-analysis (`/static-analysis:semgrep-scan`, important-only mode), supply-chain-risk-auditor on `backend/pyproject.toml`, and `/security-review`.
- [ ] **Step 2: Triage.** For each finding, record whether it's real or a false positive. Fix real findings with a failing test first, where the finding is testable.
- [ ] **Step 3: Run the full suite and the smoke test.** Run `pytest -v && bash scripts/smoke.sh`. Expected: everything passes, with coverage of at least 85%.
- [ ] **Step 4: Commit.** `git commit -m "chore(security): v1 hardening pass and review record"`

---

## Done criteria for Plan 1

- [ ] All tasks committed on `feat/backend-v1`.
- [ ] `pytest` passes with coverage of at least 85%, and `lint-imports` passes.
- [ ] `scripts/smoke.sh` prints `SMOKE OK`.
- [ ] The benchmark document contains real, labelled numbers.
- [ ] The security review record exists with no open high-severity findings.
- [ ] Branch finishing goes through superpowers:finishing-a-development-branch. Plan 2 (frontend) starts after the mockup choice.
