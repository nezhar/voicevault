"""SUMMARY_ON_READY: summarise new entries as soon as their transcript is ready.

Entries created while the setting is on carry `summary_pending`. This loop,
started by the API's lifespan, claims one READY entry at a time, writes its
summary with the stored summary prompt and clears the flag. Claiming is a
conditional update, so several API replicas never summarise the same entry.
The summary is only stored while the entry still has the transcript it was
written from: retranscribing flags the entry again instead. A failed summary
is not retried: POST /api/entries/{id}/summary still works.
"""

import asyncio
from types import SimpleNamespace

from loguru import logger
from sqlalchemy import update

from app.db.database import SessionLocal
from app.models.entry import Entry, EntryStatus
from app.services.chat_service import ChatService
from app.services.system_prompt_service import SystemPromptService

INTERVAL_SECONDS = 15
DONE = (EntryStatus.READY, EntryStatus.COMPLETE)


def _claim(db) -> tuple[SimpleNamespace | None, str | None]:
    """The next pending entry with a transcript, and the summary prompt."""

    # An entry that failed will never be ready.
    db.execute(
        update(Entry)
        .where(Entry.summary_pending.is_(True), Entry.status == EntryStatus.ERROR)
        .values(summary_pending=False),
    )
    db.commit()
    candidates = (
        db.query(Entry.id)
        .filter(Entry.summary_pending.is_(True), Entry.status.in_(DONE))
        .order_by(Entry.created_at)
        .limit(10)
        .all()
    )
    for (entry_id,) in candidates:
        entry = _take(db, entry_id)
        if entry is not None:
            return entry, SystemPromptService(db).get_prompt("summary")
    return None, None


def _take(db, entry_id) -> SimpleNamespace | None:
    """Clear the flag of an entry that is still pending and ready; a snapshot of it."""

    claimed = db.execute(
        update(Entry)
        .where(
            Entry.id == entry_id,
            Entry.summary_pending.is_(True),
            # A retranscription queued since the candidates were read has
            # flagged the entry again: that flag belongs to the coming transcript.
            Entry.status.in_(DONE),
        )
        .values(summary_pending=False),
    ).rowcount
    db.commit()
    if not claimed:
        return None  # another replica took it, or it is being retranscribed
    entry = db.get(Entry, entry_id)
    if entry is None or not entry.transcript:
        return None
    return SimpleNamespace(
        id=entry.id,
        title=entry.title,
        transcript=entry.transcript,
        speakers=entry.speakers,
        additional_context=entry.additional_context,
    )


async def summarize_next() -> bool:
    """Summarise one pending entry; False when none is waiting."""

    db = SessionLocal()
    try:
        entry, prompt_body = _claim(db)
    finally:
        db.close()
    if entry is None:
        return False

    # No database session is held open while the LLM works.
    try:
        chat_service = ChatService()
        summary = await chat_service.generate_summary(entry, prompt_body=prompt_body)
    except Exception as e:
        logger.warning(f"Automatic summary for entry {entry.id} failed: {e}")
        return True

    db = SessionLocal()
    try:
        stored = db.execute(
            update(Entry)
            .where(Entry.id == entry.id, Entry.transcript == entry.transcript)
            .values(summary=summary, summary_model=chat_service.model),
        ).rowcount
        db.commit()
    finally:
        db.close()
    if stored:
        logger.info(f"Automatic summary stored for entry {entry.id}")
    else:
        logger.info(
            f"Automatic summary for entry {entry.id} dropped: its transcript changed",
        )
    return True


async def run(interval: float = INTERVAL_SECONDS) -> None:
    logger.info("SUMMARY_ON_READY: new entries are summarised once ready")
    while True:
        try:
            while await summarize_next():
                pass
        except Exception as e:
            logger.error(f"Automatic summaries stopped for this round: {e}")
        await asyncio.sleep(interval)
