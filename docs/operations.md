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

   This works **only while no operator exists** (exit 2 afterwards). It audits
   `operator_grant` with the new operator as both actor and target.
3. From then on every command needs `--operator ada@example.com`.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Success, or an idempotent no-op (already in the requested state; **no audit row**) |
| 1 | Target (link code or user email) not found |
| 2 | Unauthorized operator, invalid state, or bad `--reason` |
| 3 | Unexpected internal error (nothing changed; details in the log) |

Errors go to stderr. Emails and codes are trimmed and lowercased.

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

Removes the role. Audits `operator_revoke`. **Refuses to remove the last operator**
(exit 2). Target not an operator: exit 0, no audit.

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
deleted: exit 2. Re-disabling never changes the original `disabled_at`.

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

### show-link

```bash
linkforge admin show-link --code abc1234
```

Prints status (`active`, `disabled`, `deleted`), owner id, current destination and the
full destination history (newest first) for investigations. Read-only; needs no
`--operator`; **not audited**.

### maintenance run

`linkforge maintenance run` is reserved for the scheduled purge/rollup job and is not
implemented yet (exits 2). Maintenance runs are not audited; they will log to stdout.

## Rollback notes

Audit rows and changes are transactional, so a failed command leaves no partial state.
To undo a mistaken action, run the opposite command (`enable-link`, `restore-user`,
`make-operator` / `revoke-operator`); each is itself audited. A password reset cannot
be undone, only superseded by another reset.
