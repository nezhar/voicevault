from sqlalchemy import Column, DateTime, String, Text

from app.core.timeutils import utcnow
from app.db.database import Base


class SystemPrompt(Base):
    """The editable system prompt of one LLM task (chat, summary)."""

    __tablename__ = "system_prompts"

    task = Column(String(50), primary_key=True)
    body = Column(Text, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
