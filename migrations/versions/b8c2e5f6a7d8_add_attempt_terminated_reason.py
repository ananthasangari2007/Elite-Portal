"""Add terminated_reason to assessment_attempt.

Revision ID: b8c2e5f6a7d8
Revises: a7b1d4e5f6c7
"""
from alembic import op
import sqlalchemy as sa

revision = "b8c2e5f6a7d8"
down_revision = "a7b1d4e5f6c7"
branch_labels = None
depends_on = None


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("assessment_attempt")}
    if "terminated_reason" not in existing:
        with op.batch_alter_table("assessment_attempt") as batch:
            batch.add_column(sa.Column("terminated_reason", sa.String(length=200), nullable=True))


def downgrade():
    with op.batch_alter_table("assessment_attempt") as batch:
        batch.drop_column("terminated_reason")
