#!/bin/bash
# Manual equivalent of insecure-defaults:audit-pipeline sweeps (Workflow tool unavailable).
REF=C:/Users/Admin/.claude/plugins/cache/trailofbits/insecure-defaults/2.0.3/references
cd /c/Users/Admin/Desktop/Short
FILES=$(git ls-files backend infra scripts compose.yml compose.dev.yml | grep -v '^backend/tests/')
NFILES=$(echo "$FILES" | wc -l)
echo "# insecure-defaults manual sweep  (plugin 2.0.3 corpus; HEAD $(git rev-parse --short HEAD))"
echo "# scope: backend/ (excl. backend/tests), infra/, compose.yml, compose.dev.yml, scripts/  files=$NFILES"
run() { # category label pattern
  local out; out=$(grep -nHE -- "$3" $FILES 2>/dev/null)
  local n=0; [ -n "$out" ] && n=$(echo "$out" | wc -l)
  echo; echo "## [$1] ($2) hits=$n :: $3"; [ -n "$out" ] && echo "$out" | cut -c1-220
}
for cat in debug-features default-credentials fail-open-security fallback-secrets permissive-access weak-crypto; do
  # seeds from the corpus json (one per line between the seeds brackets)
  node -e 'for (const s of JSON.parse(require("fs").readFileSync(process.argv[1])).seeds) console.log(s)' "$REF/$cat.json" | tr -d '' | while IFS= read -r p; do run "$cat" seed "$p"; done
done
# Derived patterns for THIS stack (pydantic-settings, compose ${VAR:-default}, nginx, uvicorn, SQLAlchemy, FastAPI)
run fallback-secrets derived ':-[^}]+\}'
run fallback-secrets derived '(SECRET_KEY|DATABASE_URL|PASSWORD)[A-Z_]*:[[:space:]]*str[[:space:]]*=' 
run default-credentials derived 'POSTGRES_(PASSWORD|USER)'
run debug-features derived '(docs_url|redoc_url|openapi_url|echo=True|--reload|hide_parameters|server_tokens|autoindex|access_log|LOG_LEVEL|log_level)'
run fail-open-security derived '(COOKIE_SECURE|secure=|httponly|samesite|ENV[[:space:]]*:[[:space:]]*Literal|ENV:-|ENV=)'
run fail-open-security derived '(except[[:space:]]+Exception|except:|pass$|return True)'
run permissive-access derived '(ports:|"[0-9]+:[0-9]+"|listen[[:space:]]|proxy-headers|forwarded-allow-ips|--host|ALLOWED_ORIGIN|allow_)'
run permissive-access derived '(USER[[:space:]]|chown|user:)'
run weak-crypto derived '(hashlib\.|hmac\.|secrets\.|random\.|argon2|PasswordHasher|token_urlsafe|compare_digest)'
