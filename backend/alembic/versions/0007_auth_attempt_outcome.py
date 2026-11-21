"""auth_attempts.outcome: pending / failed / succeeded

Revision ID: 0007
Revises: 0006

Task 15 load test: a login was recorded as failed BEFORE its Argon2 verify, so a
user's own concurrent in-flight logins counted against them. An explicit outcome
lets the per-email limiter count only completed failures ('failed'), while the
per-IP cap counts 'pending' + 'failed' so a concurrent burst stays bounded.

auth_attempts holds at most 24h of rows (maintenance purge), so the table rewrite
caused by ADD COLUMN + UPDATE is small.
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE auth_attempts ADD COLUMN outcome TEXT")
    op.execute(
        "UPDATE auth_attempts "
        "SET outcome = CASE WHEN succeeded THEN 'succeeded' ELSE 'failed' END"
    )
    op.execute("ALTER TABLE auth_attempts ALTER COLUMN outcome SET NOT NULL")
    op.execute(
        "ALTER TABLE auth_attempts ADD CONSTRAINT auth_attempts_outcome_check "
        "CHECK (outcome IN ('pending','failed','succeeded'))"
    )
    op.execute("ALTER TABLE auth_attempts DROP COLUMN succeeded")


def downgrade() -> None:
    op.execute("ALTER TABLE auth_attempts ADD COLUMN succeeded BOOLEAN")
    # 'pending' has no old equivalent; the old code stored in-flight attempts as failed.
    op.execute("UPDATE auth_attempts SET succeeded = (outcome = 'succeeded')")
    op.execute("ALTER TABLE auth_attempts ALTER COLUMN succeeded SET NOT NULL")
    op.execute("ALTER TABLE auth_attempts DROP COLUMN outcome")
