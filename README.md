# LinkForge

URL shortener backend: a FastAPI modular monolith on PostgreSQL, behind Nginx.
Design: `docs/superpowers/specs/2026-11-21-linkforge-v1-design.md`. Operator runbook: `docs/operations.md`.

IP geolocation by [DB-IP](https://db-ip.com) (IP to Country Lite, CC BY 4.0).

## Prerequisites

- Docker with Compose v2 and Git Bash (or any POSIX shell). **No local Python is needed**:
  all Python tooling runs in containers.
- Free host ports: `8080` (nginx), `127.0.0.1:8000` and `127.0.0.1:5432` (dev stack only).
  If one is taken, set `NGINX_HOST_PORT` / `POSTGRES_HOST_PORT` in `.env`
  (and change `ALLOWED_ORIGIN` / `PUBLIC_HOST` to match for nginx).

## Environment setup

```bash
cp .env.example .env                                   # .env is git-ignored
python -c "import secrets;print(secrets.token_urlsafe(48))"   # or: openssl rand -base64 48
# paste the result as SECRET_KEY= in .env
openssl rand -hex 24                                   # paste as POSTGRES_ADMIN_PASSWORD= in .env
```

`SECRET_KEY` must be at least 32 characters and not `change-me`; both compose files refuse to
start without it, and without `POSTGRES_ADMIN_PASSWORD` (see "Database roles"). Never commit `.env`.

## Database roles

The app never connects as a superuser (spec 9.5). On first start of a **fresh** database volume,
`infra/postgres/init-app-role.sh` runs as the image's bootstrap superuser `postgres_admin`
(password `POSTGRES_ADMIN_PASSWORD`, used only by this init) and creates:

- the app role `linkforge`: `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE`. Its password is
  `POSTGRES_PASSWORD` in `compose.yml` (default `linkforge`, the same value `DATABASE_URL`
  uses) and the fixed dev credential `linkforge` in `compose.dev.yml`;
- the database `linkforge` (plus `linkforge_test` in `compose.dev.yml`), **owned by** `linkforge`,
  with `CONNECT` revoked from `PUBLIC`. The owner role owns the `public` schema, so alembic
  migrations, the api and the maintenance job all run as `linkforge`.

`smoke.sh` asserts that the role the api connects as is not a superuser.

**Existing volumes are not changed.** Postgres init scripts run only on an empty volume, and on
volumes created before this change `linkforge` is the *bootstrap* superuser, which Postgres
refuses to demote (`ALTER ROLE linkforge NOSUPERUSER` fails: "The bootstrap superuser must
have the SUPERUSER attribute"). Either recreate the volume (deletes local data):

```bash
docker compose -f compose.dev.yml down -v          # dev stack (or: docker compose down -v)
docker compose -f compose.dev.yml up -d postgres
```

or keep the data with a dump and restore into a fresh volume (`--no-owner` restores every object
as owned by the new non-superuser `linkforge`):

```bash
docker compose exec -T postgres pg_dump -U linkforge --no-owner --no-privileges linkforge > linkforge.sql
docker compose down -v
docker compose up -d postgres                       # fresh volume: init creates the roles
docker compose exec -T postgres psql -U linkforge -d linkforge -v ON_ERROR_STOP=1 < linkforge.sql
docker compose up -d
```

Verify with `docker compose exec -T postgres psql -U linkforge -d linkforge -tAc "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"`
(expect `f`).

## GeoIP database (optional)

Without it the app runs and country is simply `NULL`. To download the DB-IP Country Lite file
into `backend/data/` (git-ignored, mounted read-only into the containers, never baked into the image):

```bash
docker compose -f compose.dev.yml run --rm api python scripts/fetch_geoip.py
```

Re-run monthly; restart `api` and `maintenance` to pick up a new file.

## Development

```bash
docker compose -f compose.dev.yml up -d postgres
docker compose -f compose.dev.yml run --rm api alembic upgrade head
docker compose -f compose.dev.yml up api               # hot reload on 127.0.0.1:8000, docs at /api/docs
```

### Tests

```bash
docker compose -f compose.dev.yml run --rm api pytest -v     # coverage gate: 85% on app/
docker compose -f compose.dev.yml run --rm api lint-imports  # module boundaries
```

## Production-like stack

nginx (`http://localhost:8080`) -> api -> postgres, plus a `migrate` one-shot and an hourly
`maintenance` loop. Only nginx is published; the API port is deliberately not.

```bash
docker compose up -d --build
docker compose logs -f nginx api
docker compose down            # add -v to also delete the database volume
bash scripts/smoke.sh          # end-to-end check; prints SMOKE OK, tears the stack down
```

Each smoke run registers one account from the same client address, and registration is limited
to 10 per hour per IP (`REGISTER_PER_IP_LIMIT`). The stack keeps its database volume between runs,
so more than 10 runs in an hour fail at the register step with `429`. Wait for the window, delete
the volume (`docker compose down -v`), or for local testing only raise the limit in `.env`
(e.g. `REGISTER_PER_IP_LIMIT=100`; `compose.yml` passes it to the api, default 10) and rerun.
Never raise it in production.

Open `http://localhost:8080/` (redirects to `/app/`). The `/app/` page is a static placeholder
until the web app lands. Privacy: nginx and uvicorn access logs contain no client IPs.

### Bootstrap the first operator

Register a user through the API, then:

```bash
docker compose exec api linkforge admin make-operator --email you@example.com
```

See `docs/operations.md` for all admin commands.

## Rollback

- **Application:** images are tagged `linkforge-api:${LINKFORGE_TAG:-local}`. Build each release
  with a distinct tag (`LINKFORGE_TAG=v1.2 docker compose up -d --build`); to roll back set
  `LINKFORGE_TAG` to the previous tag and `docker compose up -d` (no `--build`).
- **Schema:** if the release added a migration, first run
  `docker compose run --rm migrate alembic downgrade -1` using the NEW image, then switch the tag
  (the old image does not contain the newer migration files).
- Maintenance purges are permanent by design; only a database backup restores purged rows.

## Before production

- Terminate real **HTTPS** in front of nginx and enable the commented `Strict-Transport-Security`
  header in `infra/nginx/nginx.conf`.
- Set `ENV=prod` (the app then refuses to start with the dev `DATABASE_URL` credentials or
  `COOKIE_SECURE=false`; API docs are disabled), `COOKIE_SECURE=true`, and
  `ALLOWED_ORIGIN=https://your.domain`, `PUBLIC_HOST=your.domain`.
- Set a strong `POSTGRES_PASSWORD` (the postgres port is not published) and a unique `SECRET_KEY`.
  `compose.yml` pastes `POSTGRES_PASSWORD` verbatim into `DATABASE_URL`, so use only URL-safe
  characters (`A-Z a-z 0-9 - . _ ~`, e.g. `openssl rand -hex 32`) or percent-encode it in the URL;
  `@ : / ? # %` would otherwise break the connection string.
- The app must connect as a **non-superuser** role that owns only its database (spec 9.5). The
  compose stacks do this on a fresh volume (see "Database roles"); on a managed database (e.g.
  RDS) create an equivalent dedicated role and never use the master user. Set a strong
  `POSTGRES_ADMIN_PASSWORD` too.
- Keep the API port unpublished: the app trusts `X-Real-IP`, which only nginx may set.
- nginx error logs are limited to `crit` so client IPs stay out of logs (a `crit` line may still
  include one; see the comment in `nginx.conf`).

## Attribution

IP geolocation by [DB-IP](https://db-ip.com), licensed under CC BY 4.0.
