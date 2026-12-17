"""Add user_preference table for student settings.

Revision ID: e5f9b2c3d4a5
Revises: d4e8a1b2c3f4
"""
from alembic import op
import sqlalchemy as sa

revision = "e5f9b2c3d4a5"
down_revision = "d4e8a1b2c3f4"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("user_preference"):
        op.create_table(
            "user_preference",
            sa.Column("user_id", sa.Integer(), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
            sa.PrimaryKeyConstraint("user_id"),
        )


def downgrade():
    op.drop_table("user_preference")
