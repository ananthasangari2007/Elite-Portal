"""Add exam_slot and slot_booking tables.

Revision ID: f6a0c3d4e5b6
Revises: e5f9b2c3d4a5
"""
from alembic import op
import sqlalchemy as sa

revision = "f6a0c3d4e5b6"
down_revision = "e5f9b2c3d4a5"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("exam_slot"):
        op.create_table(
            "exam_slot",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("domain_id", sa.Integer(), nullable=False),
            sa.Column("assessment_id", sa.Integer(), nullable=False),
            sa.Column("starts_at", sa.DateTime(), nullable=False),
            sa.Column("ends_at", sa.DateTime(), nullable=False),
            sa.Column("capacity", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("created_by", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["domain_id"], ["domain.id"]),
            sa.ForeignKeyConstraint(["assessment_id"], ["assessment.id"]),
            sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_exam_slot_domain_id", "exam_slot", ["domain_id"])
        op.create_index("ix_exam_slot_assessment_id", "exam_slot", ["assessment_id"])
        op.create_index("ix_exam_slot_starts_at", "exam_slot", ["starts_at"])
    if not inspector.has_table("slot_booking"):
        op.create_table(
            "slot_booking",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("slot_id", sa.Integer(), nullable=False),
            sa.Column("student_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("released_at", sa.DateTime(), nullable=True),
            sa.Column("released_by", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["slot_id"], ["exam_slot.id"]),
            sa.ForeignKeyConstraint(["student_id"], ["user.id"]),
            sa.ForeignKeyConstraint(["released_by"], ["user.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("slot_id", "student_id", name="uq_slot_booking_student"),
        )
        op.create_index("ix_slot_booking_slot_id", "slot_booking", ["slot_id"])
        op.create_index("ix_slot_booking_student_id", "slot_booking", ["student_id"])


def downgrade():
    op.drop_table("slot_booking")
    op.drop_table("exam_slot")
