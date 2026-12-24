"""portfolio snapshot (DEGIRO import)

Revision ID: c41d7a9e5b02
Revises: 7fa52ce1cdb9
Create Date: 2026-12-24

"""

import sqlalchemy as sa
from alembic import op

revision = "c41d7a9e5b02"
down_revision = "7fa52ce1cdb9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "portfolio_snapshot",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("household_id", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("positions_json", sa.Text(), nullable=False),
        sa.Column("cash_cents", sa.Integer(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["household_id"], ["household.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("household_id", "source", "date", name="uq_snapshot_source_date"),
    )
    op.create_index(
        "ix_portfolio_snapshot_household_id", "portfolio_snapshot", ["household_id"], unique=False
    )


def downgrade():
    op.drop_index("ix_portfolio_snapshot_household_id", table_name="portfolio_snapshot")
    op.drop_table("portfolio_snapshot")
