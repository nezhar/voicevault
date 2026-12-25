"""Flag entries to summarise once they are ready (SUMMARY_ON_READY).

Revision ID: c3e9a1d4b7f2
Revises: f1c4a8e2b6d9
Create Date: 2026-12-25
"""

import sqlalchemy as sa

from alembic import op

revision = "c3e9a1d4b7f2"
down_revision = "f1c4a8e2b6d9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "entries",
        sa.Column(
            "summary_pending",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("entries", "summary_pending")
