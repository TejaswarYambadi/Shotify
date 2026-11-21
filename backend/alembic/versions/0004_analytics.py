"""analytics: clicks, click_daily (spec section 7)

Revision ID: 0004
Revises: 0003

The plan calls this migration 0003_analytics; numbering shifted by one (0001 is
the empty baseline). DDL is copied verbatim from the spec. clicks holds no IP,
user agent or full referrer column by design (spec 9.4).
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        r"""
        CREATE TABLE clicks (
          id                   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          link_id              UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
          destination_version  INTEGER NOT NULL,
          clicked_at           TIMESTAMPTZ NOT NULL,
          country              TEXT CHECK (country ~ '^[A-Z]{2}$'),
          device_type          TEXT NOT NULL CHECK (device_type IN ('desktop','mobile','tablet','bot','other')),
          browser              TEXT NOT NULL CHECK (length(browser) <= 50),
          os                   TEXT NOT NULL CHECK (length(os) <= 50),
          referrer_host        TEXT CHECK (length(referrer_host) <= 253),
          is_bot               BOOLEAN NOT NULL
        )
        """
    )
    # Also serves as the FK index on link_id (leading column).
    op.execute("CREATE INDEX clicks_link_time_idx ON clicks (link_id, clicked_at)")
    # Cheap index for retention deletes (append-only, time-correlated rows).
    op.execute("CREATE INDEX clicks_time_brin ON clicks USING BRIN (clicked_at)")
    op.execute(
        """
        CREATE TABLE click_daily (
          link_id     UUID NOT NULL REFERENCES links(id) ON DELETE CASCADE,
          day         DATE NOT NULL,
          clicks      BIGINT NOT NULL CHECK (clicks >= 0),
          bot_clicks  BIGINT NOT NULL CHECK (bot_clicks >= 0),
          PRIMARY KEY (link_id, day)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE click_daily")
    op.execute("DROP TABLE clicks")
