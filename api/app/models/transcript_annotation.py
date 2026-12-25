import uuid

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.core.timeutils import utcnow
from app.db.database import Base


class TranscriptAnnotation(Base):
    """One manual change to one line of an entry's transcript.

    Every edit adds a row and none is ever rewritten, so the table is the full
    history of corrections: the latest active row of a line gives its text.
    `original_text` is the ASR text of the line and `previous_text` what the
    line read before this edit. A retranscription deactivates the entry's rows:
    they stay as a record of past corrections but no longer apply.
    """

    __tablename__ = "transcript_annotations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    entry_id = Column(
        UUID(as_uuid=True),
        ForeignKey("entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    line_index = Column(Integer, nullable=False)
    # Timecode of the line in seconds; NULL for transcripts without timestamps.
    start = Column(Float, nullable=True)
    end = Column(Float, nullable=True)
    original_text = Column(Text, nullable=False)
    previous_text = Column(Text, nullable=False)
    text = Column(Text, nullable=False)
    active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)

    author = relationship("User", lazy="joined")
