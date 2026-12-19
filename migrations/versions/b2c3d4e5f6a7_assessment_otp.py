"""Add start_otp and finish_otp to assessment.

Revision ID: b2c3d4e5f6a7
Revises: e8f9a0b1c2d3
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f6a7"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade():
    cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("assessment")}
    with op.batch_alter_table("assessment") as batch_op:
        for name in ("start_otp", "finish_otp"):
            if name not in cols:
                batch_op.add_column(sa.Column(name, sa.String(8), nullable=True))


def downgrade():
    with op.batch_alter_table("assessment") as batch_op:
        batch_op.drop_column("finish_otp")
        batch_op.drop_column("start_otp")
