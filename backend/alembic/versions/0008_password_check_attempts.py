"""auth_attempts kind 'password_check' (current-password check limiter)

Revision ID: 0008
Revises: 0007

Change-password and deletion-request verify the current password with Argon2. With
no limiter, a stolen session allowed unlimited guessing of the real password.
Their checks are recorded as kind 'password_check' (same table, same 24h purge).
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 0002 created the CHECK inline, so Postgres named it auth_attempts_kind_check.
    op.execute("ALTER TABLE auth_attempts DROP CONSTRAINT auth_attempts_kind_check")
    op.execute(
        "ALTER TABLE auth_attempts ADD CONSTRAINT auth_attempts_kind_check "
        "CHECK (kind IN ('login','register','password_check'))"
    )


def downgrade() -> None:
    # Rate-limit bookkeeping only (24h retention): nothing durable is lost.
    op.execute("DELETE FROM auth_attempts WHERE kind = 'password_check'")
    op.execute("ALTER TABLE auth_attempts DROP CONSTRAINT auth_attempts_kind_check")
    op.execute(
        "ALTER TABLE auth_attempts ADD CONSTRAINT auth_attempts_kind_check "
        "CHECK (kind IN ('login','register'))"
    )
