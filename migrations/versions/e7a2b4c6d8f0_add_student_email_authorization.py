"""Add student_email_authorization table and backfill existing student emails.

Revision ID: e7a2b4c6d8f0
Revises: d4e6f8a0b2c4
"""
from alembic import op
import sqlalchemy as sa

revision = "e7a2b4c6d8f0"
down_revision = "d4e6f8a0b2c4"
branch_labels = None
depends_on = None

TABLE_NAME = "student_email_authorization"
UQ_EMAIL_INDEX = "uq_student_email_authorization_email"
IX_ACTIVE_INDEX = "ix_student_email_authorization_is_active"
IX_CREATED_BY_INDEX = "ix_student_email_authorization_created_by"


def _table_exists(bind, table_name: str) -> bool:
    return sa.inspect(bind).has_table(table_name)


def _index_exists(bind, table_name: str, index_name: str) -> bool:
    return any(ix["name"] == index_name for ix in sa.inspect(bind).get_indexes(table_name))


def upgrade():
    bind = op.get_bind()
    if not _table_exists(bind, TABLE_NAME):
        op.create_table(
            TABLE_NAME,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(length=160), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("user.id"), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
            sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        )

    if not _index_exists(bind, TABLE_NAME, UQ_EMAIL_INDEX):
        op.create_index(UQ_EMAIL_INDEX, TABLE_NAME, ["email"], unique=True)
    if not _index_exists(bind, TABLE_NAME, IX_ACTIVE_INDEX):
        op.create_index(IX_ACTIVE_INDEX, TABLE_NAME, ["is_active"], unique=False)
    if not _index_exists(bind, TABLE_NAME, IX_CREATED_BY_INDEX):
        op.create_index(IX_CREATED_BY_INDEX, TABLE_NAME, ["created_by"], unique=False)

    # Backfill existing student accounts so deployed active students retain access.
    if _table_exists(bind, "user"):
        bind.execute(
            sa.text(
                f"""
                INSERT INTO {TABLE_NAME} (email, is_active, created_at, updated_at)
                SELECT LOWER(TRIM(u.email)), u.is_active_account, u.created_at, u.created_at
                FROM "user" u
                WHERE u.role = 'student'
                  AND u.email IS NOT NULL
                  AND TRIM(u.email) <> ''
                  AND NOT EXISTS (
                      SELECT 1 FROM {TABLE_NAME} sea
                      WHERE LOWER(sea.email) = LOWER(TRIM(u.email))
                  )
                """
            )
        )


def downgrade():
    bind = op.get_bind()
    if _table_exists(bind, TABLE_NAME):
        for idx in (IX_CREATED_BY_INDEX, IX_ACTIVE_INDEX, UQ_EMAIL_INDEX):
            if _index_exists(bind, TABLE_NAME, idx):
                op.drop_index(idx, table_name=TABLE_NAME)
        op.drop_table(TABLE_NAME)
