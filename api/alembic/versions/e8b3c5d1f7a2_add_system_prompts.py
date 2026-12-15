"""Add editable system prompts for chat and summaries.

Revision ID: e8b3c5d1f7a2
Revises: d9f2b7c4e8a1
Create Date: 2026-12-15
"""

import sqlalchemy as sa

from alembic import op

revision = "e8b3c5d1f7a2"
down_revision = "d9f2b7c4e8a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "system_prompts",
        sa.Column("task", sa.String(50), primary_key=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("system_prompts")
