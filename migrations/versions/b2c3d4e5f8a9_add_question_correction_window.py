"""Add active_from and active_until to assessment_question for question corrections.

Both stay NULL on existing rows, which means "original and still current".

Revision ID: b2c3d4e5f8a9
Revises: a1b2c3d4e5f7
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa

revision = "b2c3d4e5f8a9"
down_revision = "a1b2c3d4e5f7"
branch_labels = None
depends_on = None

COLUMNS = ("active_from", "active_until")


def _existing_columns() -> set:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns("assessment_question")}


def upgrade():
    existing = _existing_columns()
    for name in COLUMNS:
        if name not in existing:
            op.add_column("assessment_question", sa.Column(name, sa.DateTime(), nullable=True))


def downgrade():
    existing = _existing_columns()
    with op.batch_alter_table("assessment_question") as batch_op:
        for name in COLUMNS:
            if name in existing:
                batch_op.drop_column(name)
