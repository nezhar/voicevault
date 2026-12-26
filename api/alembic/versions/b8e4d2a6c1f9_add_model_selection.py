"""Add model selection columns: requested ASR model, actual transcription and summary models.

Revision ID: b8e4d2a6c1f9
Revises: a7d2e9c4f1b3
Create Date: 2026-12-26
"""

import sqlalchemy as sa

from alembic import op

revision = "b8e4d2a6c1f9"
down_revision = "a7d2e9c4f1b3"
branch_labels = None
depends_on = None

ENTRY_COLUMNS = (
    ("asr_model", 255),
    ("transcription_provider", 50),
    ("transcription_model", 255),
    ("summary_model", 255),
)


def upgrade() -> None:
    for name, length in ENTRY_COLUMNS:
        op.add_column("entries", sa.Column(name, sa.String(length), nullable=True))
    op.add_column(
        "upload_sessions",
        sa.Column("asr_model", sa.String(255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("upload_sessions", "asr_model")
    for name, _ in reversed(ENTRY_COLUMNS):
        op.drop_column("entries", name)
