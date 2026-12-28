from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum as SQLEnum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from datetime import datetime
from enum import Enum
import uuid

from app.db.database import Base


class EntryStatus(str, Enum):
    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    READY = "READY"
    COMPLETE = "COMPLETE"
    ERROR = "ERROR"


class SourceType(str, Enum):
    UPLOAD = "upload"
    URL = "url"


class Entry(Base):
    __tablename__ = "entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title = Column(String(255), nullable=False)
    source_type = Column(SQLEnum(SourceType), nullable=False)
    source_url = Column(String(1024), nullable=True)
    file_path = Column(String(512), nullable=True)
    filename = Column(String(255), nullable=True)
    status = Column(SQLEnum(EntryStatus), default=EntryStatus.NEW)
    archived = Column(Boolean, nullable=False, default=False)
    user_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=True,  # NULL only for legacy rows
        index=True,
    )
    project_id = Column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,  # NULL = private
        index=True,
    )
    transcript = Column(Text, nullable=True)
    transcript_words = Column(Text, nullable=True)
    transcript_segments = Column(Text, nullable=True)
    # The ASR output, kept once a transcript line is edited by hand: the three
    # columns above then hold the edited, final version that everything reads
    # (chat, summary, subtitles, MCP, search). NULL while nothing was edited.
    original_transcript = Column(Text, nullable=True)
    original_transcript_words = Column(Text, nullable=True)
    original_transcript_segments = Column(Text, nullable=True)
    summary = Column(Text, nullable=True)
    # Set at creation while SUMMARY_ON_READY is on; app/services/summary_on_ready.py
    # summarises the entry once it is READY and clears it.
    summary_pending = Column(Boolean, nullable=False, default=False)
    # The LLM model that wrote `summary` (NULL for summaries from before #23).
    summary_model = Column(String(255), nullable=True)
    speakers = Column(Text, nullable=True)
    additional_context = Column(Text, nullable=True)
    language = Column(String(16), nullable=True)
    # ASR model asked for at upload or retranscription (one of ASR_MODELS); NULL
    # means the worker's default. The worker records what it actually used in
    # transcription_provider/transcription_model once the transcript is stored.
    asr_model = Column(String(255), nullable=True)
    transcription_provider = Column(String(50), nullable=True)
    transcription_model = Column(String(255), nullable=True)
    # Consumption metrics, aggregated by the admin dashboard. Nullable because
    # entries that never reach READY legitimately have no duration or words,
    # and historic rows stay NULL until the backfill script runs.
    file_size_bytes = Column(BigInteger, nullable=True)
    duration_seconds = Column(Float, nullable=True)
    word_count = Column(Integer, nullable=True)
    error_message = Column(Text, nullable=True)
    # Failed downloads and transcriptions since the entry was queued; the workers
    # give up after MAX_RETRIES retries, and queueing it again starts from 0
    failed_attempts = Column(Integer, nullable=False, default=0)
    # Called by the worker once processing ends (READY or ERROR); never returned
    # by the API. The secret signs the callback (Standard Webhooks format).
    callback_url = Column(String(2048), nullable=True)
    callback_secret = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    owner = relationship("User", lazy="joined")
