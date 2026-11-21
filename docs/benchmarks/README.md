# Benchmarks

Every result here is **local, indicative - not production proof.** Run on a laptop through Docker
Desktop; the 1,000 RPS / p95 < 50 ms target is a future production validation goal (spec section 16, Phase 6).

Each run gets its own dated file (`YYYY-MM-DD-<name>.md`) with the machine specs, exact commands, raw
numbers, the bottleneck found and the decision taken. Never round or estimate numbers; copy them as measured.

## How to rerun

Prerequisites: the root `.env` from the main README, Docker Desktop, Git Bash. No host Python or Locust
install: seeding runs in the api image and Locust runs from the pinned `locustio/locust:2.32.5` image.

```bash
# 1. production-like stack (nginx -> api -> postgres)
docker compose up -d --build
until curl -sf localhost:${NGINX_HOST_PORT:-8080}/health/ready >/dev/null; do sleep 1; done

# 2. seed 10,000 links straight into Postgres (the API's 100 links/hour quota is bypassed on purpose).
#    Runs on the compose network; root is only needed to write loadtest/results/ on a Windows bind mount.
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -u root \
  -v "$(pwd -W 2>/dev/null || pwd)/loadtest:/loadtest" api python /loadtest/seed.py --links 10000

# 3. one step: <name> <users> <spawn-rate> <duration>   (targets http://nginx:8080 inside the compose network)
bash loadtest/run_step.sh check 50 10 30s      # sanity run: must show 0 failures
bash loadtest/run_step.sh u100 100 20 60s      # then step the user count up and keep every step

# 4. tear down (add -v to delete the database volume, which also removes the seeded data and clicks)
docker compose down
```

`run_step.sh` writes to `loadtest/results/` (git-ignored): Locust CSVs, a `docker stats --no-stream`
snapshot taken about 60% into the run (steady state), and the Locust log. `--reset-stats` drops the
ramp-up from the CSVs, so the measured window is shorter than `-t` (read it from the log). Copy the CSVs, docker stats and logs
you cite into a `<dated-file>-data/` folder next to the benchmark file, and keep the database until click counts are reconciled.

Useful variants (env vars read by `run_step.sh`):

- `LF_REDIRECT_METHOD=HEAD`: diagnostic. HEAD never records a click, so the run isolates lookup cost from
  click-recording cost. Real traffic is GET (the default).
- Extra Locust arguments go after the four positionals, e.g. `--processes 4` to rule out the load
  generator as the limit.

## Traffic model

`loadtest/locustfile.py`: `RedirectUser` (weight 95) picks codes with a Zipf distribution (s = 1.1) over
the seeded codes (`codes.txt` is in rank order) and counts a 302 as success (`allow_redirects=False`).
`DashboardUser` (weight 5) logs in once, then calls `GET /api/v1/links`, and the analytics endpoint for the
hottest link with `range=12m` and `range=30d` (reported as separate rows).

User agents come from a pool of six, which keeps the lru-cached UA parser warm. A flood of unique user
agents would defeat that cache and put UA parsing back on the event loop for every click; this is not
measured here.

## Rate limits and repeated runs

- The load run needs no rate-limit overrides: the dashboard users log in as the seeded user and nobody registers.
- Registration is limited to 10 per hour per IP fingerprint (`REGISTER_PER_IP_LIMIT`). `scripts/smoke.sh`
  registers once per run, so repeated smoke runs from one machine can hit it. `compose.yml` does not forward
  the rate-limit settings to the containers, so they cannot be overridden from `.env`. To reset between runs:

  ```bash
  docker compose exec postgres psql -U linkforge -d linkforge -c "DELETE FROM auth_attempts"
  ```

  (or `docker compose down -v` for a clean database). Never do this against a real deployment.
- The login limiter counts an attempt as failed until it succeeds. When logins are slow (a saturated API),
  many simultaneous logins for the same email can hit the 5-failures-per-email limit and get `429`; this
  happened in the 400-user step (see the baseline file). Keep the dashboard user count small, or use more
  than one seeded user, when you need clean dashboard numbers at saturation.

## Index

- [2026-11-21 local baseline](2026-11-21-local-baseline.md)
