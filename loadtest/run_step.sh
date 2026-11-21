#!/usr/bin/env bash
# One Locust step against the compose stack, with a docker stats snapshot taken mid-run.
#   bash loadtest/run_step.sh <name> <users> <spawn-rate> <run-time e.g. 60s> [extra locust args]
# Output (git-ignored): loadtest/results/<name>_stats.csv, <name>_stats_history.csv,
# <name>_docker_stats.txt (all containers incl. locust) and <name>_locust.log.
# Needs the stack up (docker compose up -d) and loadtest/results/codes.txt from seed.py.
set -euo pipefail
export MSYS_NO_PATHCONV=1   # Git Bash must not rewrite container paths
cd "$(dirname "$0")/.."

NAME="${1:?name}"; USERS="${2:?users}"; RATE="${3:?spawn rate}"; DURATION="${4:?run time}"; shift 4
ORIGIN="${LF_ORIGIN:-$(sed -n 's/^ALLOWED_ORIGIN=//p' .env | tail -n1)}"
ORIGIN="${ORIGIN:-http://localhost:8080}"
LOCUST_IMAGE="locustio/locust:2.32.5"
NET="${COMPOSE_PROJECT_NAME:-linkforge}_default"
SECS="${DURATION%s}"
OUT="loadtest/results"
CID="locust-$NAME"

docker rm -f "$CID" >/dev/null 2>&1 || true
# --reset-stats drops the ramp-up period so the CSVs describe steady state only.
docker run -d --name "$CID" --network "$NET" --user root \
  -e LF_ORIGIN="$ORIGIN" -e LF_RESULTS=/mnt/locust/results \
  -e LF_REDIRECT_METHOD="${LF_REDIRECT_METHOD:-GET}" \
  -v "$(pwd -W 2>/dev/null || pwd)/loadtest:/mnt/locust" -w /mnt/locust \
  "$LOCUST_IMAGE" -f /mnt/locust/locustfile.py --headless --host http://nginx:8080 \
  -u "$USERS" -r "$RATE" -t "$DURATION" --reset-stats \
  --csv "/mnt/locust/results/$NAME" --only-summary "$@" >/dev/null

# Snapshot container CPU/mem about 60% into the run (steady state, ramp finished).
sleep $(( SECS * 6 / 10 + 2 ))
docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}' \
  > "$OUT/${NAME}_docker_stats.txt"
cat "$OUT/${NAME}_docker_stats.txt"

docker wait "$CID" >/dev/null
docker logs "$CID" > "$OUT/${NAME}_locust.log" 2>&1
docker rm "$CID" >/dev/null
tail -n 30 "$OUT/${NAME}_locust.log"
