"""Add firebase_uid column and unique index to user table (safe, reversible).

Revision ID: d4e6f8a0b2c4
Revises: c3d5e7f9a1b2
"""
from alembic import op
import sqlalchemy as sa

revision = "d4e6f8a0b2c4"
down_revision = "c3d5e7f9a1b2"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_user_firebase_uid"


def _column_exists(bind, column_name: str) -> bool:
    return any(col["name"] == column_name for col in sa.inspect(bind).get_columns("user"))


def _index_exists(bind, index_name: str) -> bool:
    return any(ix["name"] == index_name for ix in sa.inspect(bind).get_indexes("user"))


def upgrade():
    bind = op.get_bind()
    if not _column_exists(bind, "firebase_uid"):
        op.add_column("user", sa.Column("firebase_uid", sa.String(length=128), nullable=True))
    if not _index_exists(bind, INDEX_NAME):
        op.create_index(INDEX_NAME, "user", ["firebase_uid"], unique=True)


def downgrade():
    bind = op.get_bind()
    if _index_exists(bind, INDEX_NAME):
        op.drop_index(INDEX_NAME, table_name="user")
    if _column_exists(bind, "firebase_uid"):
        op.drop_column("user", "firebase_uid")
