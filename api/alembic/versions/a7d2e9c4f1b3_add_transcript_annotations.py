"""Keep manual transcript edits as annotations and the ASR original beside them.

Revision ID: a7d2e9c4f1b3
Revises: c3e9a1d4b7f2
Create Date: 2026-12-25
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "a7d2e9c4f1b3"
down_revision = "c3e9a1d4b7f2"
branch_labels = None
depends_on = None

ORIGINAL_COLUMNS = (
    "original_transcript",
    "original_transcript_words",
    "original_transcript_segments",
)


def upgrade() -> None:
    for column in ORIGINAL_COLUMNS:
        op.add_column("entries", sa.Column(column, sa.Text(), nullable=True))
    op.create_table(
        "transcript_annotations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("entries.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("line_index", sa.Integer(), nullable=False),
        sa.Column("start", sa.Float(), nullable=True),
        sa.Column("end", sa.Float(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("previous_text", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_transcript_annotations_entry_id",
        "transcript_annotations",
        ["entry_id"],
    )
    op.create_index(
        "ix_transcript_annotations_created_at",
        "transcript_annotations",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_transcript_annotations_created_at",
        table_name="transcript_annotations",
    )
    op.drop_index(
        "ix_transcript_annotations_entry_id",
        table_name="transcript_annotations",
    )
    op.drop_table("transcript_annotations")
    for column in reversed(ORIGINAL_COLUMNS):
        op.drop_column("entries", column)
