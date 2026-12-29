"""Make the point ledger award index unique only among active (not reversed) rows.

The old index covered reversed rows too, so a re-grade could never add the corrected
row after reversing the old one: the insert hit the index and the award was lost.
Reversed rows stay in the table; only the uniqueness rule changes.

Revision ID: c3d4e5f9a0b1
Revises: b2c3d4e5f8a9
Create Date: 2026-12-29
"""
from alembic import op
import sqlalchemy as sa

revision = "c3d4e5f9a0b1"
down_revision = "b2c3d4e5f8a9"
branch_labels = None
depends_on = None

COLUMNS = ["student_id", "transaction_type", "reference_type", "reference_id"]


def upgrade():
    op.drop_index("uq_point_ledger_award", table_name="point_ledger")
    where = sa.text("reference_id IS NOT NULL AND is_reversed = false")
    op.create_index(
        "uq_point_ledger_award", "point_ledger", COLUMNS, unique=True,
        postgresql_where=where, sqlite_where=sa.text("reference_id IS NOT NULL AND is_reversed = 0"),
    )


def downgrade():
    # Fails if a student now has a reversed and an active row for the same reference.
    op.drop_index("uq_point_ledger_award", table_name="point_ledger")
    op.create_index(
        "uq_point_ledger_award", "point_ledger", COLUMNS, unique=True,
        postgresql_where=sa.text("reference_id IS NOT NULL"),
    )
