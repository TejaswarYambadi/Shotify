"""links: short_codes, links, link_destinations (spec section 7)

Revision ID: 0003
Revises: 0002

The plan calls this migration 0002_links; 0001 is the empty baseline and 0002
is auth, so the links schema is 0003 and the chain stays linear.
DDL is copied verbatim from the spec.
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Every code ever issued; PK guarantees no reuse.
    op.execute(
        r"""
        CREATE TABLE short_codes (
          code        TEXT PRIMARY KEY CHECK (code ~ '^[a-z0-9][a-z0-9-]{1,48}[a-z0-9]$'),
          created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
          retired_at  TIMESTAMPTZ
        )
        """
    )
    op.execute(
        """
        CREATE TABLE links (
          id                   UUID PRIMARY KEY DEFAULT uuidv7(),
          owner_id             UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          code                 TEXT NOT NULL UNIQUE REFERENCES short_codes(code),
          is_custom_alias      BOOLEAN NOT NULL,
          title                TEXT CHECK (length(title) <= 200),
          destination_url      TEXT NOT NULL CHECK (length(destination_url) <= 2048),
          destination_version  INTEGER NOT NULL DEFAULT 1 CHECK (destination_version >= 1),
          deleted_at           TIMESTAMPTZ,
          disabled_at          TIMESTAMPTZ,
          created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
          updated_at           TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE INDEX links_owner_created_idx ON links (owner_id, created_at DESC, id DESC)"
    )
    op.execute(
        "CREATE INDEX links_deleted_at_idx ON links (deleted_at) WHERE deleted_at IS NOT NULL"
    )
    op.execute(
        """
        CREATE TABLE link_destinations (
          id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          link_id     UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
          version     INTEGER NOT NULL CHECK (version >= 1),
          url         TEXT NOT NULL CHECK (length(url) <= 2048),
          changed_by  UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
          UNIQUE (link_id, version)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE link_destinations")
    op.execute("DROP TABLE links")
    op.execute("DROP TABLE short_codes")
