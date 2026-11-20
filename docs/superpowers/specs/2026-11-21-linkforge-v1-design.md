# LinkForge v1 — Architecture Design Document

- **Status:** **Approved** by the owner on 2026-11-21. A1, A3, A4 and B1 approved; A2 changed by the owner. Implementation starts only after the implementation plan is approved.
- **Date:** 2026-11-21
- **Scope:** LinkForge v1. Core link platform, run locally with Docker Compose.

How to read the markers:

- **[DECIDED]** — the owner chose this during brainstorming.
- **[CALL]** — a technical decision made by the designer. It comes with a reason and can be changed at review.
- **[APPROVAL NEEDED]** — an assumption the owner must confirm or change before implementation.

---

## 1. Intent and why

LinkForge is the first version of a long-term URL infrastructure platform. It is not a throwaway URL shortener.

v1 delivers the core product:

- shorten links
- redirect visitors
- custom aliases
- editable destinations with history
- click analytics
- user accounts
- operator abuse controls

v1 has to be a **foundation**. Custom domains, smart routing, A/B testing, dynamic QR codes, team workspaces and advanced analytics must be addable later as new modules, without rewriting v1.

The project also showcases backend engineering. The guiding rule is: **every piece of infrastructure must solve a measured problem.** Redis, RabbitMQ, extra containers and Kubernetes are added only when load tests or real requirements justify them, and the evidence is documented. **[DECIDED]**

## 2. Goals, non-goals, anti-goals

### Goals (v1)

1. Registered users create short links, either with a random code or a custom alias.
2. Visitors are redirected quickly. Click recording never delays the redirect response.
3. Each click is recorded with: timestamp, country, device type, browser, OS, referrer domain and destination version. The raw IP is never stored.
4. Owners can list, search, edit (destination and title), soft-delete and restore their own links. Every destination change is recorded.
5. Owners see per-link analytics with charts.
6. Operators can disable and re-enable links, and suspend and restore users, through an audited command-line tool.
7. The modular structure lets the redirect module move to its own container later without code changes.
8. Locust load tests produce documented, honest performance numbers.

### Non-goals (v1)

Each of these is deferred to a later phase:

- Custom domains, smart routing, A/B testing, QR codes, teams, roles, public API keys.
- Email verification, password reset emails, Google sign-in, multi-factor authentication (MFA). There is no email service in v1.
- Link expiry dates, bulk import, tags and folders.
- Admin web dashboard.
- Automatic URL reputation checks such as Google Safe Browsing.
- Redis, RabbitMQ/Celery, Kubernetes, Prometheus/Grafana, cloud deployment.
- Real-time (live-updating) analytics.

### Anti-goals (would make v1 a failure even if it "works")

- Raw visitor IPs appear anywhere persistent: database, logs or backups.
- A user can see or change another user's links or analytics.
- A retired short code is reused and starts pointing somewhere new.
- Infrastructure is added "for the résumé" without a measured reason.
- Modules reach into each other's internals, so the planned extractions become rewrites.

## 3. Constraints

- **Stack [DECIDED]:**
  - Python and FastAPI backend
  - PostgreSQL, one database
  - React, Vite and TypeScript frontend
  - Nginx
  - Docker Compose
  - Locust
- **Hosting [DECIDED]:** local only, no recurring cloud cost. The 1,000 redirects/second target with 95% of responses (p95) within 50 ms is a **future production validation goal**. Laptop numbers are documented as indicative only.
- **Same origin [DECIDED]:** the frontend and API are served from one domain, so login cookies stay first-party.
- **Tools:** free and open-source only. Libraries are kept to the minimum.
- **Readability:** the code must be beginner-friendly. Consistent structure beats cleverness.

## 4. Approaches considered

| Approach | Summary | Trade-off | Outcome |
|---|---|---|---|
| **A. Modular monolith** | One FastAPI app with strictly separated modules, one Postgres database, Nginx in front. | Simplest to build, test and debug. Everything scales together. | **Chosen [DECIDED]** |
| B. Microservices | Separate auth, links, redirect and analytics services. | Independent scaling, but network calls between services, split data, and heavy local setup. Solves problems v1 doesn't have. | Rejected |
| C. Monolith + separate redirect container | Approach A, with `/{code}` served by a second container running the same code. | Redirects scale independently, but it's extra moving parts before any measurement justifies them. | Deferred. Becomes the first scaling step if load tests show the redirect path needs it. |

## 5. Architecture overview

*(Skill used: **architecture-patterns**. Layering, dependency rules and module boundaries.)*

```
                    ┌─────────────────────────────── Docker Compose ─────────────────────────────┐
Browser ──HTTP──▶   │ Nginx ──┬── /app/*       → React build (static files); / → 302 /app/        │
                    │         ├── /api/*       → FastAPI (uvicorn workers)                        │
                    │         ├── /health/*    → FastAPI                                          │
                    │         └── /{code}      → FastAPI (redirect module)                        │
                    │                                   │                                         │
                    │                                   ▼                                         │
                    │                             PostgreSQL 18                                   │
                    │ maintenance (runs the CLI cleanup job every hour) ──┘                       │
                    └────────────────────────────────────────────────────────────────────────────┘
```

### 5.1 Modules

| Module | Owns (tables) | Responsibility |
|---|---|---|
| `auth` | `users`, `sessions`, `auth_attempts` | Registration, login and logout, sessions, current user, account deletion lifecycle |
| `links` | `short_codes`, `links`, `link_destinations` | Create, list, edit, soft-delete, restore, history, alias rules, code resolution |
| `redirect` | *(none)* | Public `GET /{code}`. Resolves the code through `links`, responds, then hands the click to `analytics` |
| `analytics` | `clicks`, `click_daily` | Click enrichment (country, UA parsing, bot flag, referrer domain), storage, reporting queries, retention rollup |
| `admin` | `admin_audit_log` | Operator CLI: disable/enable links, suspend/restore users, run maintenance |
| `core` *(shared kernel)* | — | Config, DB engine/session, error types, logging, security helpers. Contains no business logic. |

**Allowed dependency direction [CALL].** Arrows point the way imports may go through `public.py`, and there are no cycles:

```
auth ◀── links ◀── analytics ◀── redirect
  ▲        ▲          ▲
  └──────── admin ────┘        (admin orchestrates maintenance and purges across modules)
```

- `links` gets the current user from `auth.public`.
- `analytics` checks link ownership through `links.public.get_owned_link()`.
- `links` **never** imports `analytics`. The dashboard's "clicks in the last 30 days" column comes from a separate analytics endpoint (§8.1) that the frontend merges in.
- Account purges are driven by `admin`, which calls `links.public.purge_links_of_user()` and then `auth.public.purge_user()`. That stops `auth` and `links` from depending on each other in both directions.

### 5.2 Layers inside every module [DECIDED]

```
router.py      HTTP only: parse request → call service → shape response
service.py     business rules; raises domain errors; no FastAPI or SQL imports
repository.py  all SQL for this module's own tables
models.py      SQLAlchemy table models (private to the module)
schemas.py     Pydantic request/response models
public.py      the ONLY thing other modules may import (functions + plain dataclasses)
```

### 5.3 Boundary rules

1. A module may import another module **only** through its `public.py`. Imports of another module's `models`, `repository` or `service` are forbidden.
2. A module reads and writes only **its own tables**. Foreign keys across modules are allowed, because they are database integrity rather than code coupling. Queries across modules go through `public.py`.
   - **One documented exception, for the hot path:** `auth` publishes a read-only database view, `auth_user_status (user_id, is_active)`, as part of its public contract. `links.resolve_code()` joins this view so a redirect stays a single query.
   - `links` never reads the `users` table directly. If `auth` changes its tables, only the view definition changes.
3. `redirect` depends only on `links.public.resolve_code()`, `analytics.public.record_click()` and `core`. That is what makes it extractable to its own container (Approach C).
4. The rules are **enforced automatically** by `import-linter` contracts that run in the test suite, so a violation fails the build. **[CALL]** — rules that aren't enforced decay.

**[CALL] No abstract repository interfaces in v1.** The architecture-patterns skill recommends ports and adapters, with in-memory repositories so unit tests don't need a database.

- **Chosen instead:** plain repository classes, with service tests run against a real Postgres test database.
- **Why:** this is more beginner-friendly, catches real SQL and constraint bugs, and is still fast at v1's size.
- **Escape hatch:** if test time becomes a problem, interfaces can be introduced per module without changing callers.

### 5.4 Backend technology choices

| Choice | Decision | Reason |
|---|---|---|
| Python 3.12, FastAPI, Pydantic v2 | [DECIDED] | Owner's stack |
| SQLAlchemy 2.0 **async** + asyncpg | [CALL] | The redirect path is I/O-bound and has a demanding target. FastAPI is async-native. Sync code would block worker event loops. The async-python-patterns skill applies here. |
| Alembic migrations | [CALL] | Standard for SQLAlchemy. Every schema change is versioned and reversible. |
| PostgreSQL 18 | [CALL] | Current stable release with native `uuidv7()` |
| `pwdlib[argon2]` for password hashing | [CALL] | Argon2id, maintained, with a simple API |
| `ua-parser` for user-agent parsing | [CALL] | Free, widely used, includes spider detection |
| `maxminddb` + **DB-IP "IP to Country Lite"** database | [CALL] | Local lookup, so the IP never leaves the server. The data is free under CC BY 4.0, which **requires attribution** (see §14). |
| `python-json-logger` | [CALL] | Structured JSON logs without a heavier framework |
| `typer` for the CLI | [CALL] | Self-documenting `--help` output, matching the "simple and documented" requirement |
| `import-linter` | [CALL] | Enforces module boundaries (§5.3) |
| uvicorn, 4 workers (configurable) | [CALL] | Uses multiple CPU cores. Tuned by load-test results. |

## 6. Key flows

### 6.1 Redirect — the hot path

1. `GET /{code}` arrives through Nginx. Nginx passes the visitor IP in `X-Real-IP`. The app trusts this header **only** from Nginx.
2. `redirect` lowercases the code and calls `links.public.resolve_code(code)`. That is **one indexed query** driven by `short_codes` (primary-key lookup) with a `LEFT JOIN links` and `LEFT JOIN auth_user_status`. A `short_codes` row with no link counts as retired, even if `retired_at` was never set. It returns `Target(link_id, url, version)`, `Unavailable` (for a retired, deleted or disabled link, or an inactive owner) or `NotFound` (no such code).
3. Responses:
   - **302 Found** with `Location: <url>` and `Cache-Control: no-store`. 302 rather than 301 because browsers cache 301 forever, which would hide clicks and break destination edits. **[DECIDED]**
   - **404** if the code never existed.
   - **410 Gone**, with a plain "This link is unavailable" page, if the link is soft-deleted, admin-disabled or owned by a suspended or pending-deletion user, or if the code is retired. The page never says which reason applies. **[DECIDED]**
4. After the response is sent, a FastAPI **BackgroundTask** calls `analytics.public.record_click(link_id, version, ip, user_agent, referer, timestamp)`. **[DECIDED]**
   - The IP exists only in memory. It is converted to a country code and dropped.
   - The user agent is parsed into device type, browser, OS and a bot flag.
   - The referrer is reduced to its host only (`https://mail.google.com/x?token=…` → `mail.google.com`). An empty or invalid referrer becomes `NULL`.
   - One `INSERT` into `clicks`.
   - **Failure policy:** any exception is logged with the link ID and request ID, without the IP, and swallowed. Analytics must never break redirects.
   - **Known trade-off:** if a process crashes in the moment between responding and inserting, that click is lost. Accepted for v1.
5. `HEAD /{code}` behaves the same but **does not** record a click.

**Future seam:** smart routing (Phase 4) will replace step 2's single URL with a rules engine inside `links`. `redirect` and `analytics` stay unchanged. The country and device detection built here is reused.

### 6.2 Create link

1. The user submits `destination_url`, plus an optional `alias` and `title`.
2. The destination is validated (§9.2) and the alias is validated (§9.3).
3. In **one transaction**:
   - insert into `short_codes` (the primary key guarantees a code is never reused, ever)
   - insert into `links`
   - insert version 1 into `link_destinations`
4. A random code that collides is regenerated, up to 5 attempts, then a 500 error is logged.
5. A custom alias that collides returns **409 Conflict** with `code: alias_taken`.

### 6.3 Edit destination [DECIDED]

1. Only the owner can edit (otherwise 404). The new URL is validated with the same rules as creation.
2. In one transaction:
   - insert `link_destinations(link_id, version = current + 1, url, changed_by, created_at)`
   - update `links.destination_url` and `links.destination_version`
   - lock the row with `SELECT … FOR UPDATE` first, so two concurrent edits can't produce the same version
3. The short code and existing analytics are untouched. Every click stores the version it was served, so analytics can be split by version.
4. "Previous URL" for version *n* is version *n−1*. Each history row holds one URL, which avoids duplicated data, and the API returns previous and new side by side.

### 6.4 Delete, restore and purge (lifecycle) [DECIDED]

| Event | Effect |
|---|---|
| Owner deletes a link | `deleted_at = now()`. The redirect returns 410. Visible under the "Deleted" filter. Restorable for **30 days**. |
| Owner restores a link (within 30 days) | `deleted_at = NULL`. Redirect resumes, and all history and analytics are intact. |
| 30 days after deletion | **Purge**: the link row, its destination history, clicks and daily rollups are deleted. `short_codes.retired_at` is set, so the code is **never reusable**. To avoid one huge transaction, clicks are first deleted in batches by `analytics`. Then one transaction retires the code and deletes the link, and cascades remove the rest. |
| User requests account deletion (re-enters password) | `users.status = 'pending_deletion'`. All sessions are revoked. All their links return 410. |
| User logs in during the 30-day window | **[DECIDED — A1]** Login succeeds with a **restricted session**. It is restricted because `users.status = 'pending_deletion'`, so no extra column is needed. It can only call `GET /me`, cancel the deletion and log out. Every other endpoint returns 403 `account_pending_deletion`. The frontend shows only a "Your account will be deleted on <date>. Restore account?" screen. Restoring sets status back to `active`, and links work again. |
| 30 days after the account deletion request | **Purge**, driven by `admin` maintenance: all of the user's links are purged as above, each code explicitly retired, then the user row and sessions are deleted. Only retired codes, which hold no personal data, and admin audit rows, which hold IDs only, remain. |
| Operator disables a link | `links.disabled_at` is set. The redirect returns 410. The owner sees a "Disabled by operator" status and **cannot** re-enable it. |
| Operator suspends a user | `users.status = 'suspended'`. Sessions are revoked, login is refused with a generic message, and all their links return 410. Restoring reverses this. |

Purges run in the hourly maintenance job (§11).

### 6.5 Analytics retention [DECIDED]

- Raw `clicks` are kept for **12 months**.
- The maintenance job rolls each completed day into `click_daily` (totals per link per day), then deletes raw clicks older than 12 months in batches.
- Daily totals live as long as the link.
- Breakdowns (country, browser and so on) are therefore available for the last 12 months. Click totals are available for the link's whole life.

## 7. Data model

*(Skills used: **postgresql-table-design**. Types, constraints, foreign-key indexes and partitioning decisions.)*

**Conventions [CALL]:**

- `snake_case` names, `TIMESTAMPTZ` for times, `TEXT` with `CHECK` limits rather than `VARCHAR`.
- Primary keys:
  - **`UUID DEFAULT uuidv7()`** for users and links. These IDs appear in URLs and API responses, so they must be opaque. Sequential IDs would leak how many users and links exist.
  - `BIGINT GENERATED ALWAYS AS IDENTITY` for high-volume internal tables.
- Every foreign-key column gets an explicit index, because PostgreSQL does not create these automatically.

```sql
-- ── auth ────────────────────────────────────────────────────────────────
CREATE TABLE users (
  id                     UUID PRIMARY KEY DEFAULT uuidv7(),
  name                   TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
  email                  TEXT NOT NULL CHECK (length(email) <= 254),
  password_hash          TEXT NOT NULL,
  status                 TEXT NOT NULL DEFAULT 'active'
                           CHECK (status IN ('active','suspended','pending_deletion')),
  is_operator            BOOLEAN NOT NULL DEFAULT false,
  deletion_requested_at  TIMESTAMPTZ,
  created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK ((status = 'pending_deletion') = (deletion_requested_at IS NOT NULL))
);
CREATE UNIQUE INDEX users_email_lower_uq ON users (lower(email));

-- Published read-only contract used by links.resolve_code() (see §5.3 rule 2)
CREATE VIEW auth_user_status AS
  SELECT id AS user_id, (status = 'active') AS is_active FROM users;

CREATE TABLE sessions (
  token_hash    BYTEA PRIMARY KEY,               -- SHA-256 of the cookie token; raw token never stored
  user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at    TIMESTAMPTZ NOT NULL
);
CREATE INDEX sessions_user_id_idx ON sessions (user_id);
CREATE INDEX sessions_expires_at_idx ON sessions (expires_at);

CREATE TABLE auth_attempts (                     -- login + registration rate limiting; rows deleted after 24h
  id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  kind          TEXT NOT NULL CHECK (kind IN ('login','register')),
  email_lower   TEXT NOT NULL,
  ip_hmac       BYTEA NOT NULL,                  -- HMAC-SHA256(secret, ip): countable, not reversible
  succeeded     BOOLEAN NOT NULL,
  attempted_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX auth_attempts_email_idx ON auth_attempts (kind, email_lower, attempted_at);
CREATE INDEX auth_attempts_ip_idx    ON auth_attempts (kind, ip_hmac, attempted_at);

-- ── links ───────────────────────────────────────────────────────────────
CREATE TABLE short_codes (                       -- every code ever issued; PK guarantees no reuse
  code        TEXT PRIMARY KEY CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$'),  -- 3–50 chars
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  retired_at  TIMESTAMPTZ                          -- set when its link is purged
);

CREATE TABLE links (
  id                   UUID PRIMARY KEY DEFAULT uuidv7(),
  owner_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  code                 TEXT NOT NULL UNIQUE REFERENCES short_codes(code),
  is_custom_alias      BOOLEAN NOT NULL,
  title                TEXT CHECK (length(title) <= 200),
  destination_url      TEXT NOT NULL CHECK (length(destination_url) <= 2048),  -- current (denormalized for the hot path)
  destination_version  INTEGER NOT NULL DEFAULT 1 CHECK (destination_version >= 1),
  deleted_at           TIMESTAMPTZ,              -- owner soft delete
  disabled_at          TIMESTAMPTZ,              -- operator action
  created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX links_owner_created_idx ON links (owner_id, created_at DESC, id DESC);  -- dashboard list + FK
CREATE INDEX links_deleted_at_idx ON links (deleted_at) WHERE deleted_at IS NOT NULL; -- purge job

CREATE TABLE link_destinations (                 -- change history AND version list (one table)
  id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  link_id     UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
  version     INTEGER NOT NULL CHECK (version >= 1),
  url         TEXT NOT NULL CHECK (length(url) <= 2048),
  changed_by  UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (link_id, version)                       -- also serves as the FK index
);

-- ── analytics ───────────────────────────────────────────────────────────
CREATE TABLE clicks (
  id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  link_id              UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
  destination_version  INTEGER NOT NULL,
  clicked_at           TIMESTAMPTZ NOT NULL,
  country              TEXT CHECK (country ~ '^[A-Z]{2}$'),   -- NULL = unknown
  device_type          TEXT NOT NULL CHECK (device_type IN ('desktop','mobile','tablet','bot','other')),
  browser              TEXT NOT NULL CHECK (length(browser) <= 50),
  os                   TEXT NOT NULL CHECK (length(os) <= 50),
  referrer_host        TEXT CHECK (length(referrer_host) <= 253),
  is_bot               BOOLEAN NOT NULL
);
CREATE INDEX clicks_link_time_idx ON clicks (link_id, clicked_at);
CREATE INDEX clicks_time_brin ON clicks USING BRIN (clicked_at);   -- cheap index for retention deletes

CREATE TABLE click_daily (
  link_id     UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
  day         DATE NOT NULL,                       -- UTC day
  clicks      BIGINT NOT NULL CHECK (clicks >= 0),
  bot_clicks  BIGINT NOT NULL CHECK (bot_clicks >= 0),
  PRIMARY KEY (link_id, day)
);

-- ── admin ───────────────────────────────────────────────────────────────
CREATE TABLE admin_audit_log (                   -- IDs only, no emails/URLs; kept 2 years
  id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  operator_id  UUID NOT NULL,                      -- no FK: must survive operator deletion
  action       TEXT NOT NULL CHECK (action IN
                 ('link_disable','link_enable','user_suspend','user_restore',
                  'operator_grant','operator_revoke','password_reset')),
  target_type  TEXT NOT NULL CHECK (target_type IN ('link','user')),
  target_id    UUID NOT NULL,
  reason       TEXT CHECK (length(reason) <= 500),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX admin_audit_target_idx ON admin_audit_log (target_type, target_id);
```

**Notes:**

- **Why the URL is stored twice.** `links.destination_url` duplicates the latest `link_destinations` row on purpose. The redirect then needs one row from one indexed lookup. This is the only denormalization, and it exists to serve the hot path.
- **No partitioning in v1.** `clicks` is the table that will grow. When it gets large (around 100M rows), or when batched retention deletes get slow, the next step is monthly `RANGE` partitioning on `clicked_at`, so whole months can be dropped instead of deleted row by row.
- **Teams later.** A future migration adds `workspaces` and gives every user a personal workspace. It then adds `links.workspace_id`, backfills it, makes it `NOT NULL` and keeps `owner_id` as "created by". There is no polymorphic owner column. **[DECIDED]**

## 8. API design

*(Skill used: **api-design-principles**. Resource naming, HTTP semantics, status codes, pagination, a consistent error format.)*

**Conventions [CALL]:**

- **Versioning:** all JSON endpoints live under `/api/v1`, so breaking changes get `/api/v2`.
- **Format:** JSON uses `snake_case` fields and ISO-8601 UTC timestamps.
- **Auth:** every `/api/v1` endpoint requires a session except register and login. Cookies are sent automatically.
- **Pagination:** cursor-based, with `?limit=` (default 20, max 100) and `?cursor=`. Cursors are stable when new links are added, unlike page numbers.
- **Docs:** FastAPI's OpenAPI docs at `/api/docs`, **in development only**.
- **Ownership:** another user's link always returns **404**, never 403. **[DECIDED]**

### 8.1 Endpoints

| Method & path | Purpose | Success |
|---|---|---|
| `POST /api/v1/auth/register` | `{name, email, password}`. The response is the **same whether or not the email is already registered** (A2, §9.1). There is no automatic login. | 202 `{"message": "Registration received. Log in to continue."}` |
| `POST /api/v1/auth/login` | `{email, password}` | 200 + cookie |
| `POST /api/v1/auth/logout` | Revokes the current session | 204 |
| `GET /api/v1/me` | Current user (`id, name, email, status, deletion_scheduled_for`) | 200 |
| `POST /api/v1/me/password` | `{current_password, new_password}` → changes the password and revokes all *other* sessions | 204 |
| `POST /api/v1/me/deletion-request` | `{password}` → schedules account deletion | 202 |
| `DELETE /api/v1/me/deletion-request` | Cancels it (restores the account) | 204 |
| `POST /api/v1/links` | `{destination_url, alias?, title?}` | 201 |
| `GET /api/v1/links` | `?status=active\|deleted&q=&limit=&cursor=`. `q` searches code, title and destination. | 200 |
| `GET /api/v1/links/{link_id}` | One link | 200 |
| `PATCH /api/v1/links/{link_id}` | `{destination_url?, title?}`. The code is immutable. | 200 |
| `DELETE /api/v1/links/{link_id}` | Soft delete | 204 |
| `POST /api/v1/links/{link_id}/restore` | Undo delete within 30 days | 200 |
| `GET /api/v1/links/{link_id}/history` | Destination versions, each with previous and new URL | 200 |
| `GET /api/v1/links/{link_id}/analytics` | `?range=7d\|30d\|90d\|12m&include_bots=false` → totals, daily series, top 10 per country, device, browser, OS and referrer, and per-version counts | 200 |
| `GET /api/v1/analytics/link-summaries?link_ids=…` | 30-day click counts for up to 100 of the caller's own links, used by the dashboard table. IDs the caller doesn't own are silently left out. | 200 |
| `GET /api/v1/aliases/{alias}/availability` | Live check while typing. Rate-limited (§8.3). | 200 `{available, reason?}` |
| `GET /health/live`, `GET /health/ready` | Liveness; readiness checks the DB | 200 / 503 |
| `GET` / `HEAD /{code}` | Public redirect | 302 / 404 / 410 |

### 8.2 Error format [CALL] — RFC 9457 "Problem Details"

```json
{
  "type": "https://linkforge.local/errors/alias_taken",
  "title": "Alias already taken",
  "status": 409,
  "code": "alias_taken",
  "detail": "The alias 'spring-sale' is already in use. Try another.",
  "errors": [{"field": "alias", "message": "already in use"}],
  "request_id": "01J…"
}
```

| Status | When |
|---|---|
| 400 | Malformed request |
| 401 | Not logged in, or the session expired |
| 404 | Not found, or not yours |
| 403 | Origin check failed, or the account is pending deletion (restricted session) |
| 409 | Alias taken. **Never** used for emails. |
| 410 | Redirect target unavailable |
| 422 | Field validation failed. All field errors are returned at once. |
| 429 | Rate limited, with a `Retry-After` header |
| 500 | Unexpected error. The body has only a generic message and `request_id`. |

### 8.3 Rate limits (in Postgres, no Redis) [CALL]

| Limit | Value |
|---|---|
| Failed logins per email | 5 per 15 minutes |
| Failed logins per IP fingerprint | 20 per 15 minutes |
| Registrations per IP fingerprint | 10 per hour |
| Link creations per user | 100 per hour (counted from `links.created_at`) |
| Destination edits per user | 60 per hour |
| Alias availability checks per user | 60 per minute |

Limits are configurable.

## 9. Authentication and security

### 9.1 Sessions and passwords [DECIDED / CALL]

**Passwords:**

- Must be 8–128 characters. The upper bound stops very long inputs from being used to overload the hashing step.
- Hashed with Argon2id. The raw password is never logged.
- Email is lowercased and trimmed, and given a basic format check.

**Session cookie:** on login a 32-byte random token is generated and only its SHA-256 hash is stored. The cookie `lf_session` is set with:

- `HttpOnly`
- `SameSite=Lax`
- `Path=/`
- `Secure` in production. It is off for plain-HTTP local use, controlled by config.

**Expiry:** a session expires after 7 days of inactivity, and after 30 days in any case. `last_seen_at` is written **at most once every 5 minutes** per session, so not every request triggers a database write.

**Logout and revocation:** logout deletes the session row. Suspension and deletion requests delete **all** of that user's sessions.

**Login failures:** always "Invalid email or password". Suspended users get the same message.

**Login timing:** for an unknown email, the server still runs an Argon2 check against a fixed dummy hash. Response time then can't reveal whether the email exists.

**[DECIDED — A2] Registration never reveals whether an email is registered.**

- **Same answer either way:** `POST /auth/register` always returns the same **202** and message, whether the email is new or already used, including emails of suspended or pending-deletion accounts.
- **New email:** the account is created.
- **Existing email:** nothing changes. The existing account is untouched and the submitted password is discarded.
- **Same timing:** the password is Argon2-hashed in **both** paths, so response time doesn't give the answer away.
- **No automatic login after registering.** Logging someone in only when the email was new would itself reveal the answer. The frontend sends the user to the login page with "Account ready? Log in with your email and password."
- **Rate limits:** registration is limited per IP fingerprint (§8.3).
- **Unique email still enforced by the database:** if two people register the same new email at the same moment, the loser's unique-constraint error is caught and **returns the same 202**, not a 409.
- **Known UX cost:** someone who forgot they already had an account "registers" again, then can't log in with the new password. The login page's failure text therefore adds: "Already registered before? Use your original password, or contact the operator to reset it." The contact detail comes from the `SUPPORT_CONTACT` setting.
- **Later:** when email arrives (Phase 5), the standard pattern replaces this. The existing owner gets an "someone tried to register with your address" email.

**Cross-site request forgery (CSRF):** `SameSite=Lax` already stops cross-site POST requests from carrying the cookie. As a second layer, every state-changing `/api/v1` request must carry an `Origin` header that matches the `ALLOWED_ORIGIN` setting, or it gets a 403. That setting is `http://localhost:8080` for the Compose stack, `http://localhost:5173` for the Vite dev server, and the real HTTPS origin in production.

**CORS:** disabled. It isn't needed because the frontend and API share one origin.

### 9.2 Destination URL validation [DECIDED]

- Must parse as an absolute URL with scheme `http` or `https`. `javascript:`, `data:`, `file:` and every other scheme are rejected.
- Must have a valid hostname. Internationalized hostnames are converted to their ASCII form (punycode) for the check.
- At most 2,048 characters, with no whitespace or control characters.
- The host must not be LinkForge's own public host, to prevent redirect loops.
- **No embedded credentials (owner-approved 2026-11-21).** URLs with a username or password part are rejected with 422 `credentials_not_allowed`, for example `https://paypal.com@evil.example`, which actually opens `evil.example`.
- Destinations are stored exactly as given after validation, except for the hostname normalization.

**[CALL] Private and internal addresses** (`localhost`, `10.x`, `192.168.x`) are **allowed** in v1. LinkForge never fetches the destination, so there is no server-side request forgery (SSRF) risk yet. Phase 4 link-health monitoring *will* fetch destinations, and must add SSRF protection then.

### 9.3 Codes and aliases [CALL]

- **Generated codes:** 7 characters from `a–z0-9`, generated with Python's `secrets` module. That gives about 78 billion combinations.
- **Custom aliases:** 3–50 characters, `a–z`, `0–9` and `-`, not starting or ending with `-`.
- **Case:** aliases are case-insensitive. They are stored lowercase, and `/Sale` and `/sale` are the same link. This avoids look-alike links.
- **Reserved words:** cannot be used as aliases: `api`, `app`, `admin`, `health`, `docs`, `static`, `assets`, `favicon.ico`, `robots.txt`.
- **Frontend under `/app/`:** the whole frontend lives under `/app/`, and `/` redirects to `/app/`. Every other single-segment root path is a short code.
  - This keeps Nginx routing to a fixed list (`/app/`, `/api/`, `/health/`, `/assets/`), and new frontend pages never collide with existing aliases.
  - It is hard to change once links exist, so it is fixed now. **[CALL]**
- **Shared namespace:** generated codes and aliases share one namespace (`short_codes`). Retired codes are never reissued. **[DECIDED]**

### 9.4 Privacy [DECIDED]

- **IP handling:** IPs exist only in memory during a request. They are used for the country lookup and for the login and registration rate-limit fingerprint, which is an irreversible HMAC.
- **Logs:**
  - Nginx and uvicorn access logs are configured **without client IPs**. This is easy to miss, because both log IPs by default.
  - Application logs never include IPs, passwords, session tokens or full referrer URLs.
- **Referrers:** stored as the hostname only.
- **Retention summary:**
  - clicks: 12 months
  - daily totals: for the link's life
  - deleted links and accounts: 30 days, then purged
  - login and registration attempts: 24 hours
  - expired sessions: removed hourly
  - admin audit log: 2 years

### 9.5 Other security measures [CALL]

**Security headers set by Nginx:**

- `Content-Security-Policy`: `default-src 'self'`, scripts from self only, `style-src 'self' 'unsafe-inline'`. The `unsafe-inline` styles are needed because Recharts writes inline style attributes, and inline *styles* carry far less risk than inline scripts.
- `X-Content-Type-Options: nosniff`
- `Referrer-Policy: strict-origin-when-cross-origin`
- `frame-ancestors 'none'`
- HSTS, documented for production

**Secrets and access:**

- Secrets come from a `.env` file. `.env.example` is committed, and `.env` is git-ignored.
- The app refuses to start if `SECRET_KEY` is missing or left at its example value. That is a check against insecure defaults.
- The app's database user is not a superuser and owns only its schema.

**Security review stages:**

- Before release, run **insecure-defaults**, **static-analysis** (Semgrep), **supply-chain-risk-auditor** and `/security-review`.

**Known residual risk:** this is an open redirect by design. That is inherent to any shortener. It is mitigated by required accounts, destination history, rate limits and operator disable.

## 10. Error handling

*(Skill used: **python-error-handling**. Fail fast at the edges, specific exception types, a central mapping.)*

**Exception types** (`core/errors.py`). Every error carries a stable `code`, an HTTP `status` and a human-readable message:

```
AppError
├── ValidationFailed (422)   carries list[{field, message}]
├── NotFound (404)
├── Conflict (409)           alias_taken (never used for emails, see A2)
├── Unauthenticated (401)
├── Forbidden (403)          origin check failure, account_pending_deletion
├── RateLimited (429)        carries retry_after_seconds
└── Gone (410)               redirect module only
```

**How errors flow through the layers:**

- **At the edge:** Pydantic schemas validate requests and convert input into typed values (normalized URL, lowercase alias) before any service code runs.
- **In services:** services raise these errors. They never return error codes, never catch broad `Exception`, and chain causes with `raise … from e`.
- **One central handler:** a single FastAPI exception handler turns any `AppError` into Problem Details (§8.2). Unknown exceptions are logged with a traceback and `request_id`, and the client gets a generic 500.
- **Request IDs:** every request gets an `X-Request-ID` (a new one, or the incoming one if valid). It appears in logs and error bodies, so a user's screenshot can be traced.
- **Database constraints are the final safety net:** a unique violation on `short_codes` becomes a 409, so even a race between two requests still yields a clean error.
- **Background click recording:** catches and logs all errors and never re-raises (§6.1).
- **CLI:** clear messages and non-zero exit codes. A missing target says what was searched for.

## 11. Admin CLI and maintenance [DECIDED]

Invoked inside the API container, for example `docker compose exec api linkforge <command>`:

```
linkforge admin make-operator   --email <email> [--operator <email>]  # see rules below
linkforge admin revoke-operator --email <email>  --operator <email> --reason "<text>"
linkforge admin reset-password  --email <email>  --operator <email> --reason "<text>"
linkforge admin disable-link    --code <code>   --operator <email> --reason "<text>"
linkforge admin enable-link     --code <code>   --operator <email> --reason "<text>"
linkforge admin suspend-user    --email <email> --operator <email> --reason "<text>"
linkforge admin restore-user    --email <email> --operator <email> --reason "<text>"
linkforge admin show-link       --code <code>     # status + destination history, for investigations
linkforge maintenance run                          # purges, rollups, retention; idempotent
```

**Authorization works in two layers:**

1. **Shell access** to the container or host is the real gate.
2. `--operator` must name an `active` user with `is_operator = true`, or the command refuses. Every change writes `admin_audit_log` and the operation itself in **one transaction**.

**Known limit:** someone with full server access could bypass the CLI entirely. This is documented.

**Documentation:** every command has `--help` text. `docs/operations.md` is the operator runbook, with each command, an example, what gets audited, and the first-time bootstrap steps.

**[CALL] Operator management:**

- **Bootstrap:** `make-operator` without `--operator` works **only while no operator exists**. It audits `operator_grant` with the new operator recorded as both the actor and the target.
- **After bootstrap:** `make-operator` requires a valid `--operator`.
- **Revoking:** `revoke-operator` refuses to remove the last remaining operator.

**[CALL] Forgotten passwords (no email in v1):**

- `reset-password` generates a random 16-character temporary password, prints it **once** to the operator's terminal, revokes all of that user's sessions and is audited as `password_reset`.
- The operator passes the password to the user out of band. The user then changes it in Settings (`POST /api/v1/me/password`).
- **Maintenance runs are not audited.** They are routine automated work and are logged to stdout instead.

**[CALL] Maintenance scheduling.** A small `maintenance` service in Docker Compose runs `linkforge maintenance run` every hour, using a simple loop with `sleep`.

- The command takes a Postgres advisory lock, so two runs never overlap.
- It works in batches, for example 5,000 rows per transaction.

Cloud cron or a Kubernetes CronJob replaces this later.

## 12. Frontend

*(Skills used: **frontend-design** for visual direction now. **web-design-guidelines** reviews each page, and **webapp-testing** runs the browser tests.)*

### 12.1 Structure [DECIDED + CALL]

The stack is React 19 (current stable), Vite and TypeScript, with only three runtime libraries:

- `react-router` for pages
- `recharts` for charts (MIT licence)
- `@fontsource/*` to self-host fonts, so there are no Google Fonts requests that leak visitor IPs

Styling uses **CSS Modules** plus one `tokens.css` file, and data loading uses `fetch`. There is no Redux, axios, UI kit or Tailwind.

```
frontend/src/
  app/            router, layout, auth guard, error boundary
  shared/api/     client.ts (fetch wrapper: JSON, credentials, Problem Details → typed ApiError)
  shared/ui/      Button, Input, Table, Dialog, Toast, EmptyState, CopyButton
  features/auth/        LoginPage, RegisterPage, AccountSettingsPage (delete/restore), api.ts
  features/links/       LinksPage (create form + table), LinkDetailPage, EditDestinationDialog, api.ts
  features/analytics/   AnalyticsPanel, charts/*, api.ts
  styles/tokens.css
```

### 12.2 Pages

All routes below sit under `/app` (for example `/app/links`).

| Route | Content |
|---|---|
| `/login`, `/register` | Short forms with inline field errors taken from the API's `errors[]`. After registering, the user is sent to `/login` (no automatic login, see A2). |
| `/links` | A create form at the top: destination, optional alias with a live availability check, optional title. After creation the new short link appears **large with a Copy button**. Below that, the links table shows short link, title, destination (truncated), clicks in the last 30 days, status and created date, with search, Active/Deleted filter and "Load more" pagination. |
| `/links/:id` | Header with the short link and its status. Analytics: clicks over time, version markers where the destination changed, top countries, devices, browsers, OS and referrers, a 7d/30d/90d/12m range switch and an "include bots" toggle. Also: destination history, edit destination, delete or restore. |
| `/settings` | Name and email (read-only in v1), change password, delete account, plus the pending-deletion restore screen |

Every screen has designed empty, loading and error states. An empty dashboard invites the user to shorten their first link.

### 12.3 Visual direction [DECIDED — A3: approved as the initial direction; final look chosen from browser mockups]

**Subject and audience:** people who share links for work, such as marketers and developers. The app's main jobs are to make a link quickly and to see whether it's being clicked.

**Concept, "precise instrument":**

- calm and dense like a good dev tool
- tables first
- one memorable element: the **short link shown as a large typed token**, the thing users actually copy and share

| Token | Value | Use |
|---|---|---|
| Paper | `#F5F7F6` (cool grey-green, not cream) | Page background |
| Ink | `#17211E` | Text |
| Graphite | `#5A6561` | Secondary text |
| Rule | `#D8DEDB` | Table lines, borders |
| Signal | `#1C6B58` (deep teal) | Primary buttons, links, chart series |
| Halt | `#B42318` | Destructive actions and error states only |
| Caution | `#9A6A12` | "Deleted", "Disabled" statuses |

**Type:**

- **Public Sans** for all interface text. It is open-source and designed for dense government UIs, so it is legible in tables, and numbers use tabular figures.
- **JetBrains Mono** *only* for short codes and URLs, because those are literal strings people type and compare.

**Layout and style:**

- Left-aligned, with a top bar and a centred content column of about 1,100 px.
- On mobile, the table becomes stacked rows.
- One border radius for inputs and buttons, and none on tables.
- Charts are single-hue Signal teal: horizontal bars for breakdowns, an area line for time.

**Dark mode [CALL]:** the same tokens are redefined for `prefers-color-scheme: dark`. It is cheap to do because every colour is a token.

**Quality bar:**

- WCAG AA contrast
- visible keyboard focus
- respects reduced-motion settings
- works down to 360 px wide

**Before the frontend is built:** mockups of two or three visual variations are shown in a browser tab for the owner to pick from.

## 13. Testing strategy

*(Skills: **test-driven-development** and **python-testing-patterns** for the backend, **webapp-testing** for end-to-end tests.)*

**Backend tests (pytest + httpx, test first):**

- **Real database:** run against a real Postgres test database in Docker. Each test runs in a rolled-back transaction.
- **Coverage requirement [CALL]:** at least 85% line coverage on `backend/app`. Every row in §6.4's lifecycle table and every §9.2 and §9.3 validation rule has a test.
- **Must-have tests:**
  - ownership isolation: user B gets 404 on every endpoint for user A's link
  - no raw IP in the database or logs after a redirect, by inspecting the rows and the captured log output
  - a retired code can never be reissued
  - a concurrent alias claim produces exactly one 201 and one 409
  - concurrent destination edits produce distinct versions
  - the redirect still succeeds when click recording throws
  - registration returns an identical status, body and cookies for new and existing emails (A2)
  - a pending-deletion session gets 403 on everything except `GET /me`, cancelling the deletion, and logout (A1)
- `import-linter` boundary contracts run as part of the test suite.
- **Two database fixture styles [CALL]:**
  - By default, each test runs in a rolled-back transaction, which is fast.
  - Tests marked `@pytest.mark.committed` use real committed connections and truncate tables afterwards. These are needed for the concurrency tests, the advisory-lock test and the BackgroundTask click-recording tests.

**Frontend tests:**

- **Vitest** unit tests for the API client and form logic.
- **Playwright** end-to-end tests (webapp-testing skill) for the full journey: register → login → shorten → open short link → see the click → edit destination → delete → restore → logout.

**Load tests (Locust)** run against the production-like Compose stack (Nginx + API + Postgres):

- **Data:** 10,000 pre-seeded links.
- **Traffic mix:** 95% redirects (codes chosen in a skewed, Zipf-like pattern, so a few links get most clicks, as in real traffic) and 5% dashboard API calls.
- **Reported metrics:** requests per second, p50, p95 and p99 latency, error rate, CPU and memory per container, and the machine's specifications.
- **Results file:** `docs/benchmarks/` records each run, the bottleneck found and the decision taken. Every result is labelled **"local, indicative — not production proof"**.

## 14. Observability (v1 minimum) [CALL]

- **Logs:** structured JSON to stdout with `request_id`, method, route template, status, duration, user ID when known, and no IPs.
- **Health checks:** `/health/live` and `/health/ready`, used by Docker Compose health checks.
- **Metrics:** Prometheus and Grafana are **deferred** to Phase 2, when there's a deployment worth monitoring. In v1, Locust plus logs give the needed evidence.
- **DB-IP attribution:** the CC BY 4.0 licence requires a credit line: "IP geolocation by DB-IP" in the app footer and the README. **[DECIDED — A4]**

## 15. Local environment and deployment

**`compose.yml` (production-like):**

| Service | Role |
|---|---|
| `nginx` | Serves the built React files and proxies `/api`, `/health` and `/{code}` |
| `api` | FastAPI, uvicorn workers, non-root user |
| `postgres` | Postgres 18, named volume |
| `maintenance` | Hourly CLI job |
| `migrate` | One-shot `alembic upgrade head` before `api` starts |

**`compose.dev.yml` (override):**

- the API runs with auto-reload
- the Vite dev server runs with a proxy to the API on the same origin

**Docker images:**

- multi-stage builds
- pinned base image versions
- non-root users
- health checks

**Rollback (local):**

- Images are tagged by version, so going back means switching to the previous tag.
- Every Alembic migration has a tested `downgrade`.
- Data-changing migrations are written to be backward compatible for one release.

**Production deployment is a future decision [DECIDED]:**

- The architecture is cloud-neutral. Everything is containerized, configured through environment variables, and the app keeps no state on its own servers, because sessions live in Postgres.
- The candidate is AWS: EC2 or ECS with RDS, behind Nginx or an ALB, with HTTPS.
- Its trigger is wanting real production numbers for the 1,000 requests/second, 50 ms p95 goal.

## 16. Phase roadmap (after v1)

| Phase | Adds | Triggered / justified by |
|---|---|---|
| 2 — Performance | Redis for code lookups and rate limits; Approach C redirect container; Prometheus + Grafana | Load-test evidence showing DB-bound redirects or a missed target |
| 3 — Async processing | RabbitMQ + Celery for click ingestion, dead-letter queue (DLQ), retries | Measured click-insert cost on the redirect path, or click-loss requirements |
| 4 — Product | Smart routing, A/B testing, dynamic QR codes, custom domains, link health monitoring (with SSRF protection), URL reputation checks | Product roadmap |
| 5 — Production | Cloud deployment, Kubernetes, CI/CD, backups and disaster recovery (DR), email (verification and reset) | Going live |
| 6 — Benchmarking | Production-grade load validation of 1,000 requests/second with p95 under 50 ms | Phase 5 environment |

Teams and workspaces fit in Phase 4 using the migration in §7.

## 17. Left to the builder

- Exact Pydantic, TypeScript and component names, and internal helper functions.
- Visual details beyond the §12.3 tokens, decided with frontend-design and the mockup review.
- Locust script structure and seed-data generator details.
- Exact uvicorn worker count and database connection-pool sizes, tuned from load tests.

**Settled after the review [CALL]:**

- **Bot clicks:** excluded from every total and chart by default. `include_bots=true` adds them back.
- **Day boundaries:** daily series and `click_daily` use UTC days. The UI labels them "UTC".
- **Disabled links:** owners can't edit a link an operator has disabled, but can still delete it.
- **Deleted links:** their analytics and history stay viewable, read-only, during the 30-day window.

## 18. Owner decisions

| ID | Item | Status |
|---|---|---|
| A1 | Login during the 30-day account deletion window | **Approved.** Restricted session; "Restore account?" screen only (§6.4). |
| A2 | Registration enumeration | **Changed by the owner.** Same 202 response for new and existing emails, same timing, no automatic login, rate-limited (§9.1). |
| A3 | Visual direction | **Approved as the initial direction.** Final look chosen from browser mockups (§12.3). |
| A4 | DB-IP attribution | **Approved.** Footer and README (§14). |
| B1 | No automatic login after registering | **Approved.** After registering, every user goes to the login page. |

## 19. Skills by development stage

| Stage | Skill(s) | Why |
|---|---|---|
| Design (done) | brainstorming, architecture-patterns, api-design-principles, postgresql-table-design, python-error-handling, frontend-design | Requirements, structure, API, schema, errors, visual direction |
| Planning | writing-plans | Turn this document into small, test-first steps |
| Backend build | test-driven-development, python-testing-patterns, async-python-patterns, python-error-handling, supabase-postgres-best-practices | Tests first; correct async code; consistent errors; safe migrations and queries |
| Frontend build | frontend-design → web-design-guidelines → webapp-testing | Design and build each page → review accessibility and UX → browser end-to-end tests |
| Hardening | insecure-defaults, static-analysis, supply-chain-risk-auditor, `/security-review`, python-observability | Security checks on real code; structured logs |
| Load testing | python-performance-optimization | Profile the bottlenecks Locust finds |
| Only if evidence triggers it | redis-core, redis-connections, redis-security, python-background-jobs, python-resilience | Phase 2 and 3 additions (§16) |
| Not expected in v1 | redis-clustering | Only for very large scale |
