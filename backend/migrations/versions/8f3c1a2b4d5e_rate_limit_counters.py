"""rate limit counters

Revision ID: 8f3c1a2b4d5e
Revises: 46f2c6f2c92b
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa


revision = "8f3c1a2b4d5e"
down_revision = "46f2c6f2c92b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_counters",
        sa.Column("key", sa.String(length=255), primary_key=True, nullable=False),
        sa.Column("window_start", sa.DateTime(), primary_key=True, nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_rate_limit_counters_window_start",
        "rate_limit_counters",
        ["window_start"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_rate_limit_counters_window_start",
        table_name="rate_limit_counters",
    )
    op.drop_table("rate_limit_counters")
