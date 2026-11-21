# LinkForge v1 - local baseline (2026-11-21)

**Local, indicative — not production proof. The 1,000 RPS / p95 < 50 ms target is a future production validation goal.**

Commit measured: `28b3f2b` (includes the `click_daily(day)` index, migration 0006). Most numbers below are copied
from the Locust CSVs and `docker stats` snapshots of this session, which are retained in the data folder. A few were
read during the session from the api log or a terminal and were **not retained**; each one is labelled where it is used:
the click-drop counts and HTTP 500 log counts (api log, hand-transcribed), the `EXPLAIN` execution time (0.098 ms) and the
hottest link's click count (16,262 of 107,938). Each step was run once (u25 twice), so expect run-to-run noise; see "Caveats".

**Read this first: a 0 in a failure column does not mean nothing went wrong.** Under overload this version has two
defects that the Locust error rate does not (fully) show: (1) the database connection pool times out, which returns
HTTP 500 on the redirect path and silently drops clicks (the redirect still returns 302, so Locust counts it a success);
(2) a valid user can be rate-limited by their own in-flight login attempts (HTTP 429). Details in "Defects found".

Raw data for every table cell is in [`2026-11-21-local-baseline-data/`](2026-11-21-local-baseline-data/):
`<step>_stats.csv` (Locust per-endpoint rows), `<step>_failures.csv`, `<step>_docker_stats.txt`, `<step>_locust.log`
(steps `check`, `u10` ... `u400`, `u200p4`, `u25b`, and the diagnostics `diag25`, `head25`, `syncoff25`).
The load-test database was deleted at teardown (`docker compose down -v`), so click counts cannot be reconciled
against request counts after the fact.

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
- Each step: Locust was started with `-t 60s` (check run `-t 30s`), spawn rate = users / 5. `-t` includes the ramp-up, and
  `--reset-stats` discards the ramp-up, so the measured window is shorter than the nominal time. Measured windows, from
  the "Resetting stats" and "run-time limit reached" timestamps in each `<step>_locust.log` (1 s resolution):
  check 26 s; u10 60 s; u15 59 s; u20 58 s; u25 57 s; u25b 58 s; u50 57 s; u100 58 s; u200 57 s; u400 58 s; u200p4 57 s.
  The docker stats snapshot falls inside the window for the same reason.
- `docker stats --no-stream` snapshot taken about 60% into each run. CPU% is per-core (100% = one core), so the api
  figure sums its two workers (ceiling about 200%). A single snapshot is not an average.
- Percentiles are exactly what Locust reports (it rounds above 100 ms).
- Commands: `bash loadtest/run_step.sh <name> <users> <rate> <duration>`; see `docs/benchmarks/README.md`.

## Results

### Check run (26 s measured window, 50 users, rate 10)

0 failures out of 5,307 requests (0.00%), all request types. Redirect: 197.6 RPS, p50 51 ms, p95 230 ms, p99 380 ms.
(No click-drop or HTTP 500 entries were seen in the api log in that minute; see `click-drop-observations.txt`.)

### Redirects (`GET /{code}`), measured windows 57-60 s

Failure columns are split: "redirect failures" counts only `GET /{code}` requests (Locust: not 302); "all-request failures"
counts every request type (redirects, dashboard calls, login). **Neither column counts dropped clicks** (see the next column).

| Step (users) | RPS (redirects) | RPS (all) | p50 ms | p95 ms | p99 ms | Redirect failures | All-request failures | Clicks dropped (api log; hand-transcribed, log not retained) |
|---|---|---|---|---|---|---|---|---|
| 10 | 54.4 | 54.9 | 8 | 15 | 26 | 0 of 3,288 | 0 of 3,319 | none logged |
| 15 | 84.2 | 84.7 | 8 | 20 | 40 | 0 of 5,009 | 0 of 5,038 | none logged |
| 20 | 110.4 | 110.9 | 10 | 42 | 110 | 0 of 6,352 | 0 of 6,381 | none logged |
| 25 (run 1) | 135.8 | 136.3 | 11 | 65 | 150 | 0 of 7,824 | 0 of 7,850 | none logged |
| 25 (run 2) | 132.6 | 133.1 | 11 | 100 | 230 | 0 of 7,515 | 0 of 7,542 | none logged |
| 50 | 189.3 | 190.8 | 62 | 240 | 380 | 0 of 10,797 | 0 of 10,878 | none logged |
| 100 | 215.1 | 217.3 | 160 | 610 | 2,800 | 0 of 12,248 | 0 of 12,372 | none logged |
| 200 | 210.8 | 214.3 | 450 | 1,000 | 6,600 | 0 of 12,011 | 0 of 12,213 | **yes: 3 logged in 01:51 (after u100 ended, so during the u200 ramp or window), more in 01:52 that cannot be assigned**; 1 HTTP 500 logged at 01:52:11, after the window ended |
| 400 | 207.5 | 213.2 | 1,200 | 2,100 | 8,700 | 1 of 11,833 (0.0085%) | 143 of 12,162 (1.18%) | **yes: 18 logged in 01:53 and part of the 15 in 01:52, not separable** |
| 200, Locust `--processes 4` | 201.8 | 205.6 | 330 | 1,200 | 11,000 | 8 of 11,529 (0.069%), all HTTP 500 on `GET /{code}` | 8 of 11,746 (0.068%) | **yes: 72 logged in 01:58**; 9 HTTP 500s logged |

At 400 users the 142 non-redirect failures are all in dashboard traffic: 80 + 29 + 25 `401`s and 8 login `429`s, out of 186 + 61 + 69 + 13
= 329 dashboard and login requests (43.2%). The redirect failure rate at that step is the 1 request above.

Click-drop counts come from the api container log read during the session; the logs were not saved. They are
hand-transcribed in `2026-11-21-local-baseline-data/click-drop-observations.txt`. The 10-100-user steps and the diagnostic runs
had no `click_record_failed` entries in that log; the 01:51 minute holds 3 entries logged after u100 ended (01:51:04), so they belong to the
200-user run (ramp or window, 01:51:08-01:52:10). The 01:52 (15) and 01:53 (18) minutes straddle the end of u200 and the u400 run
(01:52:23-01:53:21) and the gap between them, so they cannot be split by step. Total across the session: 3 + 15 + 18 + 72 = 108 dropped
clicks logged (a lower bound only for what the pool dropped silently; there is no other count).

Highest step with redirect p95 under 50 ms: **20 users, 110.4 RPS, p95 42 ms**. At 25 users p95 was 65 ms and 100 ms in two runs.
Redirect throughput from 100 to 400 users, 1 Locust process, measured: 215.1, 210.8 and 207.5 RPS (all-request 217.3, 214.3, 213.2);
the 4-process run measured 201.8 (205.6 all). More users only add queueing delay.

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
link had 16,262 of the 107,938 raw clicks (source: terminal during session, not retained). Samples are too small to separate the two below 50 users, and under saturation
all three endpoints are dominated by queueing. A larger click table is needed before the 12-month double scan can be judged.

## Defects found (not fixed; this task measured only)

1. **Connection-pool exhaustion under overload returns HTTP 500 on the redirect path and drops clicks silently.** With the
   default SQLAlchemy pool (5 + 10 per worker, 30 s timeout) the api log showed
   `sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 10 reached, connection timed out, timeout 30.00`.
   Two effects: (a) redirects return `500` (400-user step: 1 of 11,833 redirects; 4-process 200-user step: 8 of 11,529, all on
   `GET /{code}`; the api log showed 9 `500`s in that minute, hand-transcribed, log not retained); (b) `record_click` swallows the same timeout and logs
   `click_record_failed`, so the redirect returns `302` and Locust counts it a success. Dropped clicks logged (api log, hand-transcribed, log not retained): 3 (01:51), 15 (01:52),
   18 (01:53), 72 (01:58), total 108 (assignment to steps in the Results section). This is a correctness defect on the redirect
   path (a user-visible 500) and a data-loss defect (lost analytics), triggered only by sustained overload in this run
   (200 users and up). The reconciliation of `count(clicks)` against 302 responses is not possible: the database was deleted at
   teardown, and the log counts above are all that was retained.
2. **The login limiter can rate-limit a valid user with their own in-flight attempts.** In `auth/service.py` the login path records each attempt as
   failed (`succeeded=False`) before the password check, then counts failed attempts for that email and IP.
   When logins are slow, concurrent logins for one email accumulate "failed" rows and hit the 5-per-email limit. In the 400-user step
   8 of the 13 login requests in the measured window returned `429`, although every one used the correct password. Each of those
   Locust users then sent unauthenticated requests: 80 + 29 + 25 dashboard `401`s. One shared test email made this likelier than
   real traffic would, but the mechanism is in the limiter, not the test: a legitimate user (or several users behind one NAT address, which
   shares the per-IP limit) can lock themselves out by retrying a slow login. Treat as an availability and correctness bug.

## Diagnostics (single 30 s runs at 25 users; for attribution only)

| Run | Redirect RPS | Redirect p50 / p95 / p99 ms | api CPU | postgres CPU |
|---|---|---|---|---|
| Normal GET (click recorded), `diag25` | 139.2 | 9 / 44 / 140 | 123.69% | 63.15% |
| HEAD (no click recorded) | 151.1 | 7 / 15 / 29 | 65.87% | 20.02% |
| GET with `synchronous_commit = off` (database setting, api restarted, reverted afterwards) | 141.2 | 9 / 30 / 66 | 100.72% | 29.73% |

These are separate short runs, each once, and the 25-user level is where the system leaves its linear region, so treat
the gaps as strong hints rather than exact ratios. The `synchronous_commit` setting was a diagnostic only; it was reset
(`ALTER DATABASE linkforge RESET synchronous_commit`, verified `on`) and is not a recommendation.

## Bottleneck analysis

Evidence, in order:

1. **The ceiling is 207.5-215.1 redirects/s (1 Locust process, 100-400 users) and it is server-side.** Throughput is flat while api CPU sits at
   207-217% (two uvicorn workers, about one core each) and Locust stays at 79-87% of one core. Re-running the 200-user step
   with 4 Locust processes did not raise throughput (201.8 vs 210.8 redirects/s), so the load generator is not the limit.
   Locust was above 70% of a core from 50 users up, so the single-process numbers at 50+ users are close to generator-limited;
   the 4-process run is the evidence that the server limit is real.
2. **The API workers are CPU-bound at saturation; Postgres is not.** Postgres stayed at 96-174% of 12 cores, nginx at 28-33%.
3. **Click recording is the dominant cost per redirect, not the code lookup.** With HEAD (lookup only, no click) at 25 users the api
   used 65.87% CPU and Postgres 20.02%; with GET (lookup plus click INSERT and commit) 123.69-161.90% and 57.10-133.31% across
   runs. The lookup query itself is cheap: `EXPLAIN (ANALYZE, BUFFERS)` shows three index scans and an execution time of 0.098 ms
   (source: terminal during session, not retained).
   With `synchronous_commit` off, Postgres CPU fell to 29.73% and p95 to 30 ms at the same user count, which points at the
   per-click commit (WAL flush on Docker Desktop's virtualized disk) as the main Postgres cost. That is a hypothesis supported
   by one run, and a laptop WSL2 disk is not representative of production storage.
4. **Connection-pool exhaustion appears once the queue gets long (defect 1).** At 200+ users the default pool (15 connections per worker)
   timed out: redirect `500`s and dropped clicks.
5. **Latency already exceeds 50 ms at 25 users** (p95 65 ms and 100 ms), well below the saturation point, because each redirect
   also does click work in the same worker process.

Not measured: the UA-parsing cost under a unique-user-agent flood. The pool of six agents keeps the lru cache (4,096 entries) warm.
A real flood of distinct agents defeats the cache and parses on the event loop at about 0.6 ms each (figure carried from earlier
development notes, not re-measured here). If it turns out to be CPU-bound, the options are `ua-parser[regex]` or moving the parse to
`asyncio.to_thread`; neither was implemented.

## Decision / Phase 2 recommendation

- **Redis for code lookups: not justified yet.** The lookup is a single indexed query (0.098 ms in `EXPLAIN`; terminal output, not retained), and removing the click
  write (HEAD run) cut api CPU from 123.69% to 65.87% and Postgres CPU from 63.15% to 20.02% (diag25 vs head25, 30 s runs at 25 users). A cache would only remove the lookup
  part of that cost, and the measured limit is api CPU plus the per-click write.
- **The Phase 3 trigger is met locally: "measured click-insert cost on the redirect path".** Next experiment, before adding RabbitMQ and
  Celery: batch click writes (in-process buffer with a bulk INSERT, or a lightweight queue) and rerun this exact benchmark. The
  decision criterion should be the 50-user and 100-user steps: redirect p95 and Postgres CPU compared with the numbers above.
- **Fix before any further load testing or launch (defects, not tuning):**
  1. Pool exhaustion must not produce a user-visible `500` on `GET /{code}` nor silently lose clicks. Decide the behaviour
     (separate pool or bounded in-process queue for click writes, shorter pool timeout so overload fails fast, and a counter or
     log metric for dropped clicks) and rerun the 200- and 400-user steps; the acceptance check is zero `500`s and zero
     `click_record_failed` entries, verified from the api log and from `count(clicks)` against 302 responses, which this baseline
     could not do (database deleted at teardown; keep the database until reconciled next time).
  2. The login limiter must not count a user's own in-flight attempt, or a successful login, against their failed-login budget
     (for example record the failure only after the password check fails). Add a test with concurrent valid logins for one email,
     then rerun the 400-user step; acceptance is no `429` on correct credentials.
- **Status after Task 16a (mitigations, not the fix; the load steps above were NOT rerun):** the redirect now answers
  `503` with `Retry-After: 1` and `Cache-Control: no-store` when it cannot get a pooled connection (pool checkout timeout or failed
  connect) instead of `500`; the pool is configurable (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW`, `DB_POOL_TIMEOUT_SECONDS`, defaults
  unchanged); and every `click_record_failed` log line carries `dropped_clicks_total`, a per-worker running count of lost clicks.
  Clicks are still lost under overload. **Phase 3 (batched click writes, taking the per-click INSERT off the pooled connection
  path) is the real fix** and is not implemented here. The login limiter (defect 2) was fixed in Task 16a: completed failures
  only per email, serialized by a per-email advisory lock, with a pending-plus-failed cap per IP.
- **Cheap tuning to try next, each as its own rerun** (not implemented): more uvicorn workers (api is the CPU-bound tier and the
  host has idle cores), a larger SQLAlchemy pool or shorter pool timeout so overload fails fast instead of queueing for 30 s.
- **Rate-limit Redis (spec Phase 2) is unrelated to this evidence** and stays deferred until there is a reason.
- The 1,000 RPS / p95 < 50 ms target is not met on this laptop (207.5-215.1 redirects/s from 100 to 400 users with 2 workers), and this file does not say
  whether a production environment would meet it. That validation belongs to Phase 6.

## Caveats

- Single runs per step (u25 twice); the u25 pair already differs (p95 65 vs 100 ms, Postgres CPU 133.31% vs 57.10%).
- `docker stats` is one snapshot per step; Docker Desktop CPU accounting on WSL2 is approximate.
- Laptop CPU with turbo/thermal behaviour and a background OS; Windows bind mounts and a virtualized disk affect fsync cost.
- GeoIP lookup not included (database file unavailable), so click recording here is slightly cheaper than it will be in production.
- Closed-loop load with think time, a small user-agent pool, one shared dashboard user, and a Zipf distribution over 10,000 links that
  fits easily in `shared_buffers`; none of that models a real internet audience.
- The Locust single-process generator was at 72-87% of one core from 50 users up (see bottleneck item 1).
