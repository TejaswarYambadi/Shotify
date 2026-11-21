#!/usr/bin/env bash
# End-to-end smoke test of the production-like stack (compose.yml). Run from anywhere:
#   bash scripts/smoke.sh
# Prints SMOKE OK and exits 0, or exits non-zero on the first failed check.
# Requires a root .env with SECRET_KEY (see README). Tears the stack down on exit.
set -euo pipefail
cd "$(dirname "$0")/.."

# Host port (default 8080; override NGINX_HOST_PORT in env or .env if 8080 is taken,
# and set ALLOWED_ORIGIN / PUBLIC_HOST in .env to match).
PORT="${NGINX_HOST_PORT:-$(sed -n 's/^NGINX_HOST_PORT=//p' .env 2>/dev/null | tail -n1)}"
PORT="${PORT:-8080}"
BASE="http://localhost:$PORT"
ORIGIN="Origin: $BASE"   # R4: state-changing requests need the allowed Origin
SPOOF_IP="203.0.113.77"                  # documentation address; must never reach the app or logs
JAR="$(mktemp)"
WAIT_SECONDS=120

cleanup() { rc=$?; rm -f "$JAR"; docker compose down >/dev/null 2>&1 || true; exit $rc; }
trap cleanup EXIT
fail() { echo "SMOKE FAIL: $*" >&2; docker compose ps >&2 || true; exit 1; }

# curl wrapper: prints "<status>" on the last line of the response body output
http() { curl -sS -m 15 -w '\n%{http_code}' "$@"; }
status_of() { tail -n1 <<<"$1"; }
body_of() { sed '$d' <<<"$1"; }
expect() { [ "$(status_of "$2")" = "$1" ] || fail "$3: expected HTTP $1, got $(status_of "$2"): $(body_of "$2")"; }

echo "== up --build"
docker compose up -d --build || fail "docker compose up"

echo "== wait for health (max ${WAIT_SECONDS}s)"
deadline=$((SECONDS + WAIT_SECONDS))
until [ "$(curl -s -o /dev/null -m 3 -w '%{http_code}' "$BASE/health/ready" || true)" = "200" ]; do
  [ $SECONDS -lt $deadline ] || fail "stack not healthy within ${WAIT_SECONDS}s"
  sleep 2
done

EMAIL="smoke-$(date +%s)-$RANDOM@example.com"
PASSWORD="smoke-password-123"

echo "== register / login / create link"
r=$(http -X POST "$BASE/api/v1/auth/register" -H "$ORIGIN" -H "X-Real-IP: $SPOOF_IP" \
  -H 'Content-Type: application/json' \
  -d "{\"name\":\"Smoke\",\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}")
expect 202 "$r" register
r=$(http -X POST "$BASE/api/v1/auth/login" -H "$ORIGIN" -c "$JAR" \
  -H 'Content-Type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}")
expect 200 "$r" login
r=$(http -X POST "$BASE/api/v1/links" -H "$ORIGIN" -b "$JAR" \
  -H 'Content-Type: application/json' \
  -d '{"destination_url":"https://example.org/smoke"}')
expect 201 "$r" "create link"
CODE=$(body_of "$r" | sed -n 's/.*"code" *: *"\([^"]*\)".*/\1/p' | head -n1)
[ -n "$CODE" ] || fail "no code in create-link response"

echo "== redirect /$CODE"
headers=$(curl -sS -m 15 -D - -o /dev/null "$BASE/$CODE")
grep -q '^HTTP/[0-9.]* 302' <<<"$headers" || fail "expected 302 for /$CODE: $headers"
grep -qi '^location: https://example.org/smoke' <<<"$headers" || fail "wrong Location: $headers"

echo "== security headers (on a proxied and a static response)"
for path in "/health/live" "/app/"; do
  h=$(curl -sS -m 15 -D - -o /dev/null "$BASE$path")
  grep -qi "^content-security-policy: .*frame-ancestors 'none'" <<<"$h" || fail "CSP missing on $path"
  grep -qi '^x-content-type-options: nosniff' <<<"$h" || fail "nosniff missing on $path"
  grep -qi '^referrer-policy: strict-origin-when-cross-origin' <<<"$h" || fail "Referrer-Policy missing on $path"
done
echo "== /app (no slash) redirects to /app/ with a relative Location"
h=$(curl -sS -m 15 -D - -o /dev/null "$BASE/app")
grep -q '^HTTP/[0-9.]* 301' <<<"$h" || fail "expected 301 for /app: $h"
grep -Eqi '^location: /app/[[:space:]]*$' <<<"$h" || fail "wrong Location for /app: $h"

page=$(curl -sS -m 15 "$BASE/app/")
grep -q 'IP geolocation by' <<<"$page" && grep -q 'db-ip.com' <<<"$page" || fail "DB-IP attribution missing on /app/"

echo "== API port not published; nginx overwrites X-Real-IP"
if docker compose ps api --format '{{.Ports}}' | grep -q -- '->'; then fail "api port 8000 is published to the host"; fi
conf=$(docker compose exec -T nginx nginx -T 2>/dev/null)
grep -q 'proxy_set_header X-Real-IP \$remote_addr;' <<<"$conf" || fail "nginx does not overwrite X-Real-IP"
grep -q 'proxy_set_header X-Forwarded-For "";' <<<"$conf" || fail "nginx forwards X-Forwarded-For"
# (Config assertion rather than a rate-limit probe: a probe would burn the per-IP
# registration budget and make repeated smoke runs flaky.)

echo "== app connects as a non-superuser role (spec 9.5)"
# Uses the api container's own DATABASE_URL, i.e. exactly the role the app runs as.
# Prints only the boolean, never the URL.
super=$(docker compose exec -T api python - <<'PY' 2>&1 | tr -d '\r' | tail -n1
import asyncio, os
import asyncpg

async def main():
    url = os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(url)
    try:
        print(await conn.fetchval(
            "SELECT rolsuper FROM pg_roles WHERE rolname = current_user"))
    finally:
        await conn.close()

asyncio.run(main())
PY
)
[ "$super" = "False" ] || fail "app DB role is a superuser or the check failed: $super"

echo "== logs contain no client IPs"
logs=$(docker compose logs --no-color nginx api maintenance 2>&1)
grep -q 'rid=' <<<"$logs" || fail "no nginx access-log lines captured (check would be vacuous)"
# strip the benign bind address printed by uvicorn, then look for any IPv4
bad=$(sed 's/0\.0\.0\.0//g' <<<"$logs" | grep -Eo '([0-9]{1,3}\.){3}[0-9]{1,3}' | sort -u || true)
[ -z "$bad" ] || fail "IP address(es) found in logs: $bad"
grep -q "$SPOOF_IP" <<<"$logs" && fail "spoofed X-Real-IP appears in logs"
grep -Eq '127\.0\.0\.1|172\.[0-9]+\.[0-9]+\.[0-9]+' <<<"$logs" && fail "127.0.0.1 / 172.x in logs"

echo "SMOKE OK"
