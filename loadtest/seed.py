"""Seed the load-test user and N links straight into Postgres (bypasses the API quota).

Run inside a container on the compose network (see docs/benchmarks/README.md):
    python /loadtest/seed.py --links 10000

Needs DATABASE_URL (the compose api service already sets it). Writes, next to
this script in results/ (git-ignored):
    codes.txt         one short code per line, rank order (line 1 = hottest in Locust's Zipf)
    hot_link_id.txt   id of the rank-1 link (the dashboard analytics target)
Re-running replaces the previous load-test user and everything it owned.
"""

import argparse
import asyncio
import os
import secrets
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import asyncpg
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

EMAIL = "loadtest@example.com"
PASSWORD = os.environ.get("LF_PASSWORD", "loadtest-password-123")  # throwaway local credential
ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789"
RESULTS = Path(os.environ.get("LF_RESULTS", Path(__file__).resolve().parent / "results"))


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(7))


def pg_dsn() -> str:
    url = os.environ["DATABASE_URL"]
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def seed(n_links: int) -> None:
    password_hash = PasswordHash((Argon2Hasher(),)).hash(PASSWORD)
    codes: list[str] = []
    seen: set[str] = set()
    while len(codes) < n_links:  # 36^7 space; collisions are rare but checked
        c = new_code()
        if c not in seen:
            seen.add(c)
            codes.append(c)

    conn = await asyncpg.connect(pg_dsn())
    try:
        async with conn.transaction():
            # Replace any previous load-test user (links/destinations/clicks cascade).
            old = await conn.fetchval("SELECT id FROM users WHERE email = $1", EMAIL)
            if old:
                old_codes = [
                    r["code"]
                    for r in await conn.fetch("SELECT code FROM links WHERE owner_id = $1", old)
                ]
                await conn.execute("DELETE FROM users WHERE id = $1", old)
                await conn.execute("DELETE FROM short_codes WHERE code = ANY($1::text[])", old_codes)
            user_id = await conn.fetchval(
                "INSERT INTO users (name, email, password_hash) "
                "VALUES ('Load Test', $1, $2) RETURNING id",
                EMAIL,
                password_hash,
            )
            now = datetime.now(timezone.utc)
            link_ids = [uuid.uuid4() for _ in codes]
            await conn.copy_records_to_table(
                "short_codes",
                columns=["code", "created_at"],
                records=[(c, now) for c in codes],
            )
            await conn.copy_records_to_table(
                "links",
                columns=["id", "owner_id", "code", "is_custom_alias", "destination_url",
                         "destination_version", "created_at", "updated_at"],
                records=[
                    (i, user_id, c, False, f"https://example.org/loadtest/{c}", 1, now, now)
                    for i, c in zip(link_ids, codes)
                ],
            )
            await conn.copy_records_to_table(
                "link_destinations",
                columns=["link_id", "version", "url", "changed_by", "created_at"],
                records=[
                    (i, 1, f"https://example.org/loadtest/{c}", user_id, now)
                    for i, c in zip(link_ids, codes)
                ],
            )
        count = await conn.fetchval("SELECT count(*) FROM links WHERE owner_id = $1", user_id)
    finally:
        await conn.close()

    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "codes.txt").write_text("\n".join(codes) + "\n", encoding="utf-8")
    (RESULTS / "hot_link_id.txt").write_text(str(link_ids[0]) + "\n", encoding="utf-8")
    print(f"seeded user {EMAIL} with {count} links; wrote {RESULTS / 'codes.txt'}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--links", type=int, default=10_000)
    args = ap.parse_args()
    if args.links < 1:
        print("--links must be >= 1", file=sys.stderr)
        return 2
    try:
        asyncio.run(seed(args.links))
    except KeyError:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    except (asyncpg.PostgresError, OSError) as exc:
        print(f"seed failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
