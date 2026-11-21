"""click_daily(day) index for the maintenance max(day) lookup

Revision ID: 0006
Revises: 0005

The primary key is (link_id, day), so SELECT max(day) FROM click_daily cannot use
it and scans the table on every maintenance run. A plain index on day makes it an
index-only backward scan. Found during the Task 15 load-test review.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE INDEX click_daily_day_idx ON click_daily (day)")


def downgrade() -> None:
    op.execute("DROP INDEX click_daily_day_idx")
