"""admin: admin_audit_log (spec section 7)

Revision ID: 0005
Revises: 0004

The plan calls this migration 0004_admin; numbering shifted by two (0001 is the
empty baseline, auth/links/analytics follow). DDL is copied verbatim from the spec.
operator_id has no FK on purpose: audit rows must survive operator deletion.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        r"""
        CREATE TABLE admin_audit_log (
          id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          operator_id  UUID NOT NULL,
          action       TEXT NOT NULL CHECK (action IN
                         ('link_disable','link_enable','user_suspend','user_restore',
                          'operator_grant','operator_revoke','password_reset')),
          target_type  TEXT NOT NULL CHECK (target_type IN ('link','user')),
          target_id    UUID NOT NULL,
          reason       TEXT CHECK (length(reason) <= 500),
          created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX admin_audit_target_idx ON admin_audit_log (target_type, target_id)"
    )


def downgrade() -> None:
    op.execute("DROP TABLE admin_audit_log")
