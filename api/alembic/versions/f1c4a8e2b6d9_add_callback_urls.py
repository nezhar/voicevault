"""Add callback URLs to entries and upload links.

Revision ID: f1c4a8e2b6d9
Revises: e8b3c5d1f7a2
Create Date: 2026-12-20
"""

import sqlalchemy as sa

from alembic import op

revision = "f1c4a8e2b6d9"
down_revision = "e8b3c5d1f7a2"
branch_labels = None
depends_on = None

TABLES = ("entries", "upload_sessions")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(table, sa.Column("callback_url", sa.String(2048), nullable=True))
        op.add_column(
            table,
            sa.Column("callback_secret", sa.String(255), nullable=True),
        )


def downgrade() -> None:
    for table in TABLES:
        op.drop_column(table, "callback_secret")
        op.drop_column(table, "callback_url")
