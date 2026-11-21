# LinkForge v1 - local baseline (2026-11-21)

**Local, indicative — not production proof. The 1,000 RPS / p95 < 50 ms target is a future production validation goal.**

Commit measured: `28b3f2b` (includes the `click_daily(day)` index, migration 0006). All numbers below are copied
from the Locust CSVs and `docker stats` snapshots of this session. Each step was run once (u25 twice), so expect
run-to-run noise; see "Caveats".

## Environment

| Item | Value |
|---|---|
| CPU | 12th Gen Intel Core i5-1235U (10 cores / 12 threads; a 15 W mobile part, hybrid P+E cores) |
| RAM | 15.7 GB host; Docker Desktop VM sees 12 CPUs and 8,163,368,960 bytes (7.6 GiB) |
| OS | Windows 11 Pro, build 26200; Docker Desktop 29.2.1 (WSL2 backend, kernel 6.6.87.2-microsoft-standard-WSL2) |
| Stack | `compose.yml` prod image: nginx 1.27.3-alpine -> api (uvicorn, `UVICORN_WORKERS=2`) -> postgres:18 (18.7) |
| Postgres | default config: `shared_buffers` 128MB, `max_connections` 100, `synchronous_commit` on |
| App pool | SQLAlchemy defaults (pool_size 5 + max_overflow 10 per worker, 30 s timeout); asyncpg 0.32.0, SQLAlchemy 2.1.9, uvicorn 0.54.0, ua-parser 1.0.2 |
| GeoIP | **.mmdb absent** (DB-IP download returned HTTP 403): `country` is NULL for every click and no GeoIP lookup cost is included |
| Load generator | `locustio/locust:2.32.5` container on the compose network, target `http://nginx:8080`, one process (one run with 4) |
| Data | 10,000 links seeded directly in Postgres (`loadtest/seed.py`); 1 load-test user. `clicks` grew from ~1 to 107,938 rows over the session |
| Rate-limit overrides | none |

Other containers on the machine were idle; the dev Postgres from `compose.dev.yml` was stopped for the runs. Windows,
the browser and the IDE were not controlled for.

## Method

- Traffic: 95% `RedirectUser` (Zipf s = 1.1, GET `/{code}`, 302 = success, six-entry user-agent pool, random referrer),
  5% `DashboardUser` (login once; `GET /api/v1/links`, analytics `range=12m`, analytics `range=30d`, both for the hottest link,
  weights 3:1:1). Think time: redirect 0.05-0.25 s, dashboard 1-3 s. The load is closed-loop (fixed users), not a fixed arrival rate.
- Each step: 60 s measured after ramp-up (`--reset-stats`), except the check run (30 s). Spawn rate = users / 5.
- `docker stats --no-stream` snapshot taken about 60% into each run. CPU% is per-core (100% = one core), so the api
  figure sums its two workers (ceiling about 200%). A single snapshot is not an average.
- Percentiles are exactly what Locust reports (it rounds above 100 ms).
- Commands: `bash loadtest/run_step.sh <name> <users> <rate> <duration>`; see `docs/benchmarks/README.md`.

## Results

### Check run (30 s, 50 users, rate 10)

0 failures out of 5,307 requests (0.00%). Redirect: 197.6 RPS, p50 51 ms, p95 230 ms, p99 380 ms.

### Redirects (`GET /{code}`), 60 s steps

| Step (users) | RPS (redirects) | RPS (all) | p50 ms | p95 ms | p99 ms | Failures |
|---|---|---|---|---|---|---|
| 10 | 54.4 | 54.9 | 8 | 15 | 26 | 0 |
| 15 | 84.2 | 84.7 | 8 | 20 | 40 | 0 |
| 20 | 110.4 | 110.9 | 10 | 42 | 110 | 0 |
| 25 (run 1) | 135.8 | 136.3 | 11 | 65 | 150 | 0 |
| 25 (run 2) | 132.6 | n/a | 11 | 100 | 230 | 0 |
| 50 | 189.3 | 190.8 | 62 | 240 | 380 | 0 |
| 100 | 215.1 | 217.3 | 160 | 610 | 2,800 | 0 |
| 200 | 210.8 | 214.3 | 450 | 1,000 | 6,600 | 0 |
| 400 | 207.5 | 213.2 | 1,200 | 2,100 | 8,700 | 143 of 12,162 (1.18%), see below |
| 200, Locust `--processes 4` | 201.8 | 205.6 | 330 | 1,200 | 11,000 | 8 of 11,746 (0.07%), all HTTP 500 |

Highest step with redirect p95 under 50 ms: **20 users, 110.4 RPS, p95 42 ms**. At 25 users p95 was 65 ms and 100 ms in two runs.
Throughput stops growing at about 215 RPS from 100 users up; more users only add queueing delay.

### Container CPU / memory snapshot (CPU% per core; Mem = MiB)

| Step | locust CPU | nginx CPU | api CPU | postgres CPU | api Mem | postgres Mem |
|---|---|---|---|---|---|---|
| 10 | 11.80% | 4.76% | 50.60% | 13.78% | 159 | 64.31 |
| 15 | 22.14% | 7.12% | 70.08% | 20.90% | 221.8 | 84.23 |
| 20 | 29.96% | 10.49% | 97.20% | 31.16% | 221.8 | 79.36 |
| 25 (run 1) | 39.96% | 15.17% | 161.90% | 133.31% | 159 | 62.88 |
| 25 (run 2) | 38.20% | 13.36% | 127.96% | 57.10% | 232.3 | 80.13 |
| 50 | 72.59% | 29.05% | 207.30% | 173.81% | 159.3 | 64.85 |
| 100 | 83.10% | 32.58% | 211.16% | 135.91% | 178.3 | 127 |
| 200 | 79.41% | 30.50% | 211.07% | 118.99% | 202 | 131.6 |
| 400 | 86.71% | 28.40% | 217.17% | 95.94% | 222.3 | 141.2 |
| 200 (4 Locust procs) | 108.80% | 31.92% | 211.81% | 123.23% | 225.8 | 146.1 |
| check (50, 30 s) | 78.10% | 29.16% | 210.20% | 231.95% | 158.8 | 63.19 |

Postgres CPU is noisy (u25 run 1 vs run 2: 133.31% vs 57.10% at the same load); read it as "well below saturation of the
12 available cores", not as a precise figure. The maintenance container was 0.00% throughout.

### Dashboard endpoints (p50 / p95 ms, number of requests; very small samples at low load)

| Step | `GET /api/v1/links` | analytics `range=12m` | analytics `range=30d` |
|---|---|---|---|
| 10 | 11 / 30 (n=16) | 21 / 29 (n=7) | 22 / 51 (n=7) |
| 15 | 14 / 20 (n=17) | 27 / 71 (n=9) | 23 / 24 (n=3) |
| 20 | 16 / 65 (n=18) | 41 / 160 (n=4) | 49 / 62 (n=7) |
| 25 (run 1) | 15 / 300 (n=17) | 37 / 44 (n=6) | 58 / 59 (n=3) |
| 50 | 86 / 340 (n=49) | 130 / 370 (n=17) | 140 / 380 (n=14) |
| 100 | 150 / 560 (n=73) | 230 / 880 (n=29) | 260 / 640 (n=21) |
| 200 | 440 / 980 (n=120) | 540 / 1,600 (n=40) | 580 / 980 (n=40) |
| 400 | 1,200 / 2,000 (n=186, 80 failed) | 1,200 / 2,000 (n=61, 29 failed) | 1,300 / 2,100 (n=69, 25 failed) |

The 12-month report is not visibly worse than the 30-day report at these data sizes: at the end of the session the hottest
link had 16,262 of the 107,938 raw clicks. Samples are too small to separate the two below 50 users, and under saturation
all three endpoints are dominated by queueing. A larger click table is needed before the 12-month double scan can be judged.

### Failures at 400 users

- 8 of 21 logins got `429` (login limiter: it counts an attempt as failed until it succeeds, and slow logins for the single
  shared test email overlapped). Those Locust users then sent unauthenticated requests: all 134 dashboard failures are `401`s
  (80 + 29 + 25) plus the 8 login `429`s. This is partly an artifact of one shared test user; it is not an API bug claim.
- 1 redirect returned `500`. The API log shows `sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached,
  connection timed out, timeout 30.00`.
- The api log also shows `click_record_failed` (`TimeoutError`, same pool) 3 + 15 + 18 times in the minutes covering the 200- and
  400-user steps (01:51-01:53) and 72 times during the 4-process run (01:58). Those redirects still returned 302 (as designed),
  so Locust counts them as successes: **clicks were silently dropped under saturation and the error rate does not show it.**

## Diagnostics (single 30 s runs at 25 users; for attribution only)

| Run | Redirect RPS | Redirect p50 / p95 / p99 ms | api CPU | postgres CPU |
|---|---|---|---|---|
| Normal GET (click recorded), `diag25` | 139.2 | n/a (not recorded) | 123.69% | 63.15% |
| HEAD (no click recorded) | 151.1 | 7 / 15 / 29 | 65.87% | 20.02% |
| GET with `synchronous_commit = off` (database setting, api restarted, reverted afterwards) | 141.2 | 9 / 30 / 66 | 100.72% | 29.73% |

These are separate short runs, each once, and the 25-user level is where the system leaves its linear region, so treat
the gaps as strong hints rather than exact ratios. The `synchronous_commit` setting was a diagnostic only; it was reset
(`ALTER DATABASE linkforge RESET synchronous_commit`, verified `on`) and is not a recommendation.

## Bottleneck analysis

Evidence, in order:

1. **The ceiling is about 215 RPS and it is server-side.** Throughput is flat from 100 to 400 users while api CPU sits at
   207-217% (two uvicorn workers, about one core each) and Locust stays at 79-87% of one core. Re-running the 200-user step
   with 4 Locust processes did not raise throughput (201.8 vs 210.8 redirects/s), so the load generator is not the limit.
   Locust was above 70% of a core from 50 users up, so the single-process numbers at 50+ users are close to generator-limited;
   the 4-process run is the evidence that the server limit is real.
2. **The API workers are CPU-bound at saturation; Postgres is not.** Postgres stayed at 96-174% of 12 cores, nginx at 28-33%.
3. **Click recording is the dominant cost per redirect, not the code lookup.** With HEAD (lookup only, no click) at 25 users the api
   used 65.87% CPU and Postgres 20.02%; with GET (lookup plus click INSERT and commit) 123.69-161.90% and 57.10-133.31% across
   runs. The lookup query itself is cheap: `EXPLAIN (ANALYZE, BUFFERS)` shows three index scans and an execution time of 0.098 ms.
   With `synchronous_commit` off, Postgres CPU fell to 29.73% and p95 to 30 ms at the same user count, which points at the
   per-click commit (WAL flush on Docker Desktop's virtualized disk) as the main Postgres cost. That is a hypothesis supported
   by one run, and a laptop WSL2 disk is not representative of production storage.
4. **Connection-pool exhaustion appears once the queue gets long.** At 200+ users the default pool (15 connections per worker)
   timed out: redirect `500`s and dropped clicks.
5. **Latency already exceeds 50 ms at 25 users** (p95 65 ms and 100 ms), well below the saturation point, because each redirect
   also does click work in the same worker process.

Not measured: the UA-parsing cost under a unique-user-agent flood. The pool of six agents keeps the lru cache (4,096 entries) warm.
A real flood of distinct agents defeats the cache and parses on the event loop at about 0.6 ms each (figure carried from earlier
development notes, not re-measured here). If it turns out to be CPU-bound, the options are `ua-parser[regex]` or moving the parse to
`asyncio.to_thread`; neither was implemented.

## Decision / Phase 2 recommendation

- **Redis for code lookups: not justified yet.** The lookup is a single indexed query (0.098 ms in `EXPLAIN`), and removing the click
  write (HEAD run) cut api CPU by roughly half and Postgres CPU by about two thirds at 25 users. A cache would only remove the lookup
  part of that cost, and the measured limit is api CPU plus the per-click write.
- **The Phase 3 trigger is met locally: "measured click-insert cost on the redirect path".** Next experiment, before adding RabbitMQ and
  Celery: batch click writes (in-process buffer with a bulk INSERT, or a lightweight queue) and rerun this exact benchmark. The
  decision criterion should be the 50-user and 100-user steps: redirect p95 and Postgres CPU compared with the numbers above.
- **Cheap tuning to try first, each as its own rerun** (not implemented): more uvicorn workers (api is the CPU-bound tier and the
  host has idle cores), a larger SQLAlchemy pool or shorter pool timeout so overload fails fast instead of queueing for 30 s, and a
  look at whether the login limiter should count in-flight attempts as failures.
- **Rate-limit Redis (spec Phase 2) is unrelated to this evidence** and stays deferred until there is a reason.
- The 1,000 RPS / p95 < 50 ms target is not met on this laptop (about 215 RPS ceiling with 2 workers), and this file does not say
  whether a production environment would meet it. That validation belongs to Phase 6.

## Caveats

- Single runs per step (u25 twice); the u25 pair already differs (p95 65 vs 100 ms, Postgres CPU 133.31% vs 57.10%).
- `docker stats` is one snapshot per step; Docker Desktop CPU accounting on WSL2 is approximate.
- Laptop CPU with turbo/thermal behaviour and a background OS; Windows bind mounts and a virtualized disk affect fsync cost.
- GeoIP lookup not included (database file unavailable), so click recording here is slightly cheaper than it will be in production.
- Closed-loop load with think time, a small user-agent pool, one shared dashboard user, and a Zipf distribution over 10,000 links that
  fits easily in `shared_buffers`; none of that models a real internet audience.
- The Locust single-process generator was at 72-87% of one core from 50 users up (see bottleneck item 1).
