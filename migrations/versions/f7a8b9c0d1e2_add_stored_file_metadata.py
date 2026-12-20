"""Add stored_file table for persistent Cloudinary asset metadata.

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa

revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "stored_file" not in inspector.get_table_names():
        op.create_table(
            "stored_file",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("file_key", sa.String(length=500), nullable=False),
            sa.Column("asset_id", sa.String(length=120), nullable=True),
            sa.Column("public_id", sa.String(length=500), nullable=True),
            sa.Column("resource_type", sa.String(length=30), nullable=False),
            sa.Column("delivery_type", sa.String(length=30), nullable=False),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("file_format", sa.String(length=30), nullable=True),
            sa.Column("file_size", sa.BigInteger(), nullable=False),
            sa.Column("content_type", sa.String(length=120), nullable=True),
            sa.Column("storage_provider", sa.String(length=30), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["uploaded_by"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_stored_file_file_key", "stored_file", ["file_key"], unique=True)
        op.create_index("ix_stored_file_asset_id", "stored_file", ["asset_id"], unique=False)
        op.create_index("ix_stored_file_public_id", "stored_file", ["public_id"], unique=False)
        op.create_index("ix_stored_file_uploaded_by", "stored_file", ["uploaded_by"], unique=False)


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "stored_file" in inspector.get_table_names():
        op.drop_index("ix_stored_file_uploaded_by", table_name="stored_file")
        op.drop_index("ix_stored_file_public_id", table_name="stored_file")
        op.drop_index("ix_stored_file_asset_id", table_name="stored_file")
        op.drop_index("ix_stored_file_file_key", table_name="stored_file")
        op.drop_table("stored_file")
