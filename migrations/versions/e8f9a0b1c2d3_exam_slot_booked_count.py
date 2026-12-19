"""Add booked_count to exam_slot so seats can be claimed atomically.

Revision ID: e8f9a0b1c2d3
Revises: a1b2c3d4e5f6
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "e8f9a0b1c2d3"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    cols = {c["name"] for c in sa.inspect(bind).get_columns("exam_slot")}
    if "booked_count" not in cols:
        with op.batch_alter_table("exam_slot") as batch_op:
            batch_op.add_column(sa.Column("booked_count", sa.Integer(), nullable=False, server_default="0"))
    bind.execute(
        sa.text(
            "UPDATE exam_slot SET booked_count = "
            "(SELECT COUNT(*) FROM slot_booking WHERE slot_booking.slot_id = exam_slot.id AND slot_booking.status = 'booked')"
        )
    )
    bind.execute(sa.text("UPDATE exam_slot SET status = 'closed' WHERE status = 'open' AND booked_count >= capacity"))


def downgrade():
    bind = op.get_bind()
    bind.execute(sa.text("UPDATE exam_slot SET status = 'open' WHERE status = 'closed'"))
    with op.batch_alter_table("exam_slot") as batch_op:
        batch_op.drop_column("booked_count")
