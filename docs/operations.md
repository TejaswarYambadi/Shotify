# LinkForge operator runbook

All commands run inside the API container (or any host with the app installed and
`DATABASE_URL` / `SECRET_KEY` set):

```bash
docker compose exec api linkforge admin <command> ...      # production
docker compose -f compose.dev.yml run --rm api linkforge admin <command> ...   # dev
```

Every command has `--help`.

## Security model: shell access is the real gate

1. **Shell access** to the container or host is the real gate. Anyone who can run
   `linkforge` can already reach the database, so they could also bypass the CLI
   entirely (edit tables, read the secret key). Restrict who gets a shell.
2. **`--operator <email>`** must name an **active** user with the operator role,
   otherwise the command refuses (exit 2). This is an accountability layer, not
   authentication: the CLI cannot prove who typed the email.

Every change and its `admin_audit_log` row are written in **one transaction**: if
anything fails, neither is saved. Audit rows hold IDs only (`operator_id`,
`target_type`, `target_id`, `action`, `reason`, `created_at`), never emails or URLs, and
are kept 730 days. `--reason` is required (except on `make-operator`), at most 500
characters; a longer or blank reason is rejected (exit 2), never truncated.

## First-time bootstrap

1. Register the future operator normally (web app or `POST /api/v1/auth/register`).
2. Grant the first operator, without `--operator`:

   ```bash
   linkforge admin make-operator --email ada@example.com
   ```

   This works **only while no ACTIVE operator exists** (exit 2 afterwards): operators
   who are suspended or pending deletion cannot act, so they do not count. It audits
   `operator_grant` with the new operator as both actor and target.
3. From then on every command needs `--operator ada@example.com`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success, or an idempotent no-op (already in the requested state; **no audit row**) |
| 1 | Target (link code or user email) not found |
| 2 | Unauthorized operator, invalid state, or bad `--reason`. Typer/Click **usage errors** (unknown option, missing required option) also exit 2, so exit 2 alone does not prove an authorization problem: read the message |
| 3 | Unexpected internal error (nothing changed). The terminal line names only the exception type; the full traceback is written as a JSON log line to **stderr** (SQL parameters are hidden, exception messages are not) |

Errors and JSON log lines go to stderr; stdout carries only results. Emails and codes are
trimmed and lowercased.

## Commands

### make-operator

```bash
linkforge admin make-operator --email bob@example.com --operator ada@example.com [--reason "on-call"]
```

Grants the operator role to an **active** user. Audits `operator_grant` (target = user).
Already an operator: exit 0, no audit. Target not active: exit 2.

### revoke-operator

```bash
linkforge admin revoke-operator --email bob@example.com --operator ada@example.com --reason "left the team"
```

Removes the role. Audits `operator_revoke`. **Refuses to remove the last ACTIVE operator**
(exit 2); revoking an inactive (suspended) operator is always allowed. Target not an
operator: exit 0, no audit.

### reset-password

```bash
linkforge admin reset-password --email user@example.com --operator ada@example.com --reason "ticket 123"
```

Sets a random 16-character temporary password (letters and digits), revokes **all** of
the user's sessions, audits `password_reset`. The password is printed **once** to
stdout (and nowhere else: not logged, not audited, not recoverable); explanatory text
goes to stderr, so `pw=$(linkforge admin reset-password ...)` captures only the
password. Pass it to the user out of band; they then change it in Settings
(`POST /api/v1/me/password`). There is no email in v1.

### disable-link / enable-link

```bash
linkforge admin disable-link --code abc1234 --operator ada@example.com --reason "phishing report"
linkforge admin enable-link  --code abc1234 --operator ada@example.com --reason "false positive"
```

A disabled link answers `410` on `/{code}`; enabling restores the redirect. Audits
`link_disable` / `link_enable` (target = link id). Disabling a disabled link or
enabling a link that is not disabled: exit 0, no audit. Disabling a link its owner
deleted: exit 2. Re-disabling never changes the original `disabled_at`. Enabling a link
that is disabled **and** deleted by its owner clears the disable, but the output says
it still answers `410` (the owner deletion remains); `show-link` shows
`status: disabled (also deleted by owner)`.

### suspend-user / restore-user

```bash
linkforge admin suspend-user --email user@example.com --operator ada@example.com --reason "abuse"
linkforge admin restore-user --email user@example.com --operator ada@example.com --reason "appeal accepted"
```

Suspending revokes all sessions and makes all the user's links answer `410`; restoring
reverses it (links redirect again; sessions are not recreated, so the user logs in
again). Audits `user_suspend` / `user_restore` (target = user id). Already in the
requested state: exit 0, no audit. A user with a **pending account deletion** is
refused (exit 2), because changing status would silently cancel the deletion.
**Suspending the last active operator is refused** (exit 2), so the operator role can
not be locked out through the CLI (see "Recovering from an operator lockout" below).

### show-link

```bash
linkforge admin show-link --code abc1234
```

Prints status (`active`, `disabled`, `deleted`), owner id, current destination and the
full destination history (newest first) for investigations. Read-only; needs no
`--operator`; **not audited**.

### maintenance run

```bash
linkforge maintenance run
```

The hourly purge / rollup / retention job (scheduled by the compose `maintenance`
service). Idempotent: run it again at any time, a crashed run is finished by the next.
It takes the Postgres advisory lock `hashtext('linkforge_maintenance')` for the whole
run; if another run holds it, this one does nothing and exits 0 ("skipped"). Steps, in
order, deleting in batches of 5,000 rows per transaction:

1. **Links deleted more than 30 days ago** (no longer restorable): their clicks are
   deleted in batches, then one transaction sets `short_codes.retired_at` and deletes
   the link (destination history and daily totals cascade). The `short_codes` row is
   kept forever, so the code/alias can **never** be issued again (redirect: 410).
2. **Accounts pending deletion for 30+ days**: every link purged as in 1, then the
   user row (sessions cascade). The user is re-checked and row-locked in each
   transaction, so a deletion cancelled mid-run stops the purge.
3. **Analytics**: completed UTC days are rolled up into `click_daily`, and only then are
   raw clicks older than 365 days (day-aligned, UTC) deleted.
4. **Sessions** past expiry / idle limit and **auth attempts** older than 24 hours.
5. **Admin audit rows** older than 730 days.

Output: one line on stdout (`maintenance done: links_purged=... failures=0`) and one
JSON `maintenance_run` log line on stderr with the same counts (never IDs, emails,
codes or URLs). Exit 0 on success or skip; **exit 3** on an unexpected error or when
some items failed (`failures>0`; the other items still ran, each failure is logged as
`maintenance_item_failed` with its step, exception type and, for database errors, the
5-character SQLSTATE only: no message text and no traceback, because Postgres `DETAIL`
text can contain row IDs; the next run retries). The compose `maintenance` service runs
`while true; do linkforge maintenance run || true; sleep 3600; done`, so a non-zero exit
never stops the hourly loop.
Maintenance runs are not audited (spec 11).

Rollback: purges are permanent by design (retention/privacy); there is no undo other
than a database restore from backup. To stop the job, stop the `maintenance` service.

## Recovering from an operator lockout

The CLI refuses to revoke or suspend the last **active** operator, but a lockout can
still happen outside it (the last operator requests account deletion in the web app,
or someone edits the database). Recovery, preferred first:

1. **Bootstrap again (audited).** `make-operator` without `--operator` works whenever no
   *active* operator exists, so grant the role to an active user:

   ```bash
   linkforge admin make-operator --email ada@example.com
   ```

   Then, if wanted, restore the old operator with
   `linkforge admin restore-user --email old-op@example.com --operator ada@example.com --reason "..."`.
2. **SQL, last resort (NOT audited — record who/why in your ticket).** Only if no user
   can be made an operator through the CLI. Take the same advisory lock the CLI uses
   (`0x4C464F50` = `1279676240`) so a concurrent CLI grant/revoke/suspend cannot interleave:

   ```sql
   BEGIN;
   SELECT pg_advisory_xact_lock(1279676240);
   UPDATE users SET status = 'active', is_operator = true, updated_at = now()
    WHERE email = 'ada@example.com' AND status = 'suspended';   -- expect: UPDATE 1
   COMMIT;
   ```

   Never set `status = 'active'` on a `pending_deletion` user this way (it would need
   `deletion_requested_at` cleared too, and silently cancels their deletion).

## Rollback notes

Audit rows and changes are transactional, so a failed command leaves no partial state.
To undo a mistaken action, run the opposite command (`enable-link`, `restore-user`,
`make-operator` / `revoke-operator`); each is itself audited. A password reset cannot
be undone, only superseded by another reset.

## Known limitations

### Registration limit counts blocked attempts (shared-NAT lockout)

Registration is limited to `REGISTER_PER_IP_LIMIT` (10) attempts per hour per IP
fingerprint, and **every** attempt counts, including ones that were themselves refused
with `429`. Consequence: clients behind one shared address (an office or carrier-grade
NAT, a VPN exit) share one budget, and one abusive client that keeps retrying can keep
everyone else behind that address unable to register until it stops for a full window.

This is deliberate, a fail-closed choice: every allowed registration costs an Argon2
hash, so the limiter must hold against a flood. Counting only successful or allowed
attempts would let a burst of concurrent requests all pass the check before any of
them is recorded (the limiter commits the attempt row before counting it precisely to
prevent that). Login does not have this problem: blocked login attempts delete their
own row and do not extend the lockout.

Mitigations if it bites: wait for the window to pass; raise `REGISTER_PER_IP_LIMIT`
for the affected deployment; or (later) move rate limiting to Redis with a token
bucket per spec Phase 2. Existing accounts are unaffected: login and all signed-in
actions use separate limits.
