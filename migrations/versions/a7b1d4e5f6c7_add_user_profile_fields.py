"""Add handle, headline, skills, education and visibility to user.

Revision ID: a7b1d4e5f6c7
Revises: f6a0c3d4e5b6
"""
from alembic import op
import sqlalchemy as sa

revision = "a7b1d4e5f6c7"
down_revision = "f6a0c3d4e5b6"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    existing = {c["name"] for c in inspector.get_columns("user")}
    with op.batch_alter_table("user") as batch:
        if "handle" not in existing:
            batch.add_column(sa.Column("handle", sa.String(length=30), nullable=True))
        if "headline" not in existing:
            batch.add_column(sa.Column("headline", sa.String(length=160), nullable=True))
        if "skills" not in existing:
            batch.add_column(sa.Column("skills", sa.Text(), nullable=True))
        if "education" not in existing:
            batch.add_column(sa.Column("education", sa.Text(), nullable=True))
        if "profile_visibility" not in existing:
            batch.add_column(
                sa.Column("profile_visibility", sa.String(length=20), nullable=False, server_default="signed_in")
            )
    indexes = {i["name"] for i in inspector.get_indexes("user")}
    if "ix_user_handle" not in indexes:
        op.create_index("ix_user_handle", "user", ["handle"], unique=True)


def downgrade():
    op.drop_index("ix_user_handle", table_name="user")
    with op.batch_alter_table("user") as batch:
        for col in ("profile_visibility", "education", "skills", "headline", "handle"):
            batch.drop_column(col)
