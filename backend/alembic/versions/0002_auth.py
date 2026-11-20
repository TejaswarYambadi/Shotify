"""auth: users, auth_user_status view, sessions, auth_attempts (spec section 7)

Revision ID: 0002
Revises: 0001

The plan calls this migration 0001_auth; 0001 is already the empty baseline
from Task 1, so the auth schema is 0002 and the chain stays linear.
DDL is copied verbatim from the spec. uuidv7() requires PostgreSQL 18.
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE users (
          id                     UUID PRIMARY KEY DEFAULT uuidv7(),
          name                   TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 100),
          email                  TEXT NOT NULL CHECK (length(email) <= 254),
          password_hash          TEXT NOT NULL,
          status                 TEXT NOT NULL DEFAULT 'active'
                                   CHECK (status IN ('active','suspended','pending_deletion')),
          is_operator            BOOLEAN NOT NULL DEFAULT false,
          deletion_requested_at  TIMESTAMPTZ,
          created_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at             TIMESTAMPTZ NOT NULL DEFAULT now(),
          CHECK ((status = 'pending_deletion') = (deletion_requested_at IS NOT NULL))
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX users_email_lower_uq ON users (lower(email))")

    # Published read-only contract used by links.resolve_code() (spec 5.3 rule 2).
    op.execute(
        """
        CREATE VIEW auth_user_status AS
          SELECT id AS user_id, (status = 'active') AS is_active FROM users
        """
    )

    op.execute(
        """
        CREATE TABLE sessions (
          token_hash    BYTEA PRIMARY KEY,
          user_id       UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
          last_seen_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
          expires_at    TIMESTAMPTZ NOT NULL
        )
        """
    )
    op.execute("CREATE INDEX sessions_user_id_idx ON sessions (user_id)")
    op.execute("CREATE INDEX sessions_expires_at_idx ON sessions (expires_at)")

    # Login + registration rate limiting; rows deleted after 24h.
    op.execute(
        """
        CREATE TABLE auth_attempts (
          id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          kind          TEXT NOT NULL CHECK (kind IN ('login','register')),
          email_lower   TEXT NOT NULL,
          ip_hmac       BYTEA NOT NULL,
          succeeded     BOOLEAN NOT NULL,
          attempted_at  TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX auth_attempts_email_idx ON auth_attempts (kind, email_lower, attempted_at)"
    )
    op.execute(
        "CREATE INDEX auth_attempts_ip_idx ON auth_attempts (kind, ip_hmac, attempted_at)"
    )


def downgrade() -> None:
    # Reverse dependency order: dependents (view, FK tables) before users.
    op.execute("DROP TABLE auth_attempts")
    op.execute("DROP TABLE sessions")
    op.execute("DROP VIEW auth_user_status")
    op.execute("DROP TABLE users")
