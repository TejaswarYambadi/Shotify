"""LinkForge load test (spec section 13): 95% redirects (Zipf s=1.1), 5% dashboard.

Env: LF_ORIGIN (Origin header for POSTs; must equal the stack's ALLOWED_ORIGIN),
     LF_PASSWORD (matches seed.py), LF_RESULTS (dir holding codes.txt / hot_link_id.txt).
Run: see docs/benchmarks/README.md. Results are "local, indicative - not production proof".
"""

import os
import random
from itertools import accumulate
from pathlib import Path

from locust import HttpUser, between, task

RESULTS = Path(os.environ.get("LF_RESULTS", Path(__file__).resolve().parent / "results"))
ORIGIN = os.environ.get("LF_ORIGIN", "http://localhost:8080")
EMAIL = "loadtest@example.com"
PASSWORD = os.environ.get("LF_PASSWORD", "loadtest-password-123")
ZIPF_S = 1.1
# Diagnostic only: LF_REDIRECT_METHOD=HEAD skips click recording (HEAD never records a click),
# isolating lookup cost from click-insert cost. The default, GET, is the real traffic mix.
REDIRECT_METHOD = os.environ.get("LF_REDIRECT_METHOD", "GET").upper()

CODES = RESULTS.joinpath("codes.txt").read_text(encoding="utf-8").split()
HOT_LINK_ID = RESULTS.joinpath("hot_link_id.txt").read_text(encoding="utf-8").strip()
# Zipf: weight of rank k is 1/k^s; cumulative weights make each pick a bisect.
CUM_WEIGHTS = list(accumulate(1.0 / (k**ZIPF_S) for k in range(1, len(CODES) + 1)))

# Small realistic UA pool: cache-friendly for the lru-cached UA parser on purpose.
# A flood of unique UAs would defeat that cache (see docs/benchmarks).
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64; rv:125.0) Gecko/20100101 Firefox/125.0",
    "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
]
REFERRERS = ["https://www.google.com/", "https://twitter.com/", "https://news.ycombinator.com/", None]


class RedirectUser(HttpUser):
    weight = 95
    wait_time = between(0.05, 0.25)

    @task
    def redirect(self) -> None:
        code = random.choices(CODES, cum_weights=CUM_WEIGHTS, k=1)[0]
        headers = {"User-Agent": random.choice(USER_AGENTS)}
        ref = random.choice(REFERRERS)
        if ref:
            headers["Referer"] = ref
        # allow_redirects=False: measure our 302, not the destination. 302 = success.
        with self.client.request(
            REDIRECT_METHOD,
            f"/{code}",
            headers=headers,
            allow_redirects=False,
            name=f"{REDIRECT_METHOD} /{{code}}",
            catch_response=True,
        ) as resp:
            if resp.status_code == 302:
                resp.success()
            else:
                resp.failure(f"expected 302, got {resp.status_code}")


class DashboardUser(HttpUser):
    weight = 5
    wait_time = between(1, 3)

    def on_start(self) -> None:
        with self.client.post(
            "/api/v1/auth/login",
            json={"email": EMAIL, "password": PASSWORD},
            headers={"Origin": ORIGIN},
            name="POST /api/v1/auth/login",
            catch_response=True,
        ) as resp:
            if resp.status_code == 200:
                resp.success()
            else:
                resp.failure(f"login failed: {resp.status_code}")

    @task(3)
    def list_links(self) -> None:
        self.client.get("/api/v1/links?limit=20", name="GET /api/v1/links")

    @task(1)
    def analytics_12m(self) -> None:
        # 12m report scans raw clicks twice (carried-forward item): recorded separately.
        self.client.get(
            f"/api/v1/links/{HOT_LINK_ID}/analytics?range=12m",
            name="GET /api/v1/links/{id}/analytics?range=12m",
        )

    @task(1)
    def analytics_30d(self) -> None:
        self.client.get(
            f"/api/v1/links/{HOT_LINK_ID}/analytics?range=30d",
            name="GET /api/v1/links/{id}/analytics?range=30d",
        )
