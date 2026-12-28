from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import or_, select, update
from datetime import datetime, timedelta
from collections.abc import Collection
from typing import Any
from uuid import UUID
import json
from loguru import logger

from app.models.entry import Entry, EntryStatus, SourceType
from app.core.config import settings
from app.services.callback_service import CallbackDispatcher, callbacks
from app.services.entry_metrics import count_words, duration_from_segments


def _due():
    """Never failed, or RETRY_DELAY has passed since (updated_at)."""

    return or_(
        Entry.failed_attempts == 0,
        Entry.updated_at <= datetime.utcnow() - timedelta(seconds=settings.retry_delay),
    )


# What the callback of a finished entry needs
CALLBACK_COLUMNS = (
    Entry.id,
    Entry.title,
    Entry.status,
    Entry.source_type,
    Entry.language,
    Entry.duration_seconds,
    Entry.word_count,
    Entry.error_message,
    Entry.callback_url,
    Entry.callback_secret,
)


class EntryService:
    def __init__(
        self,
        db: AsyncSession,
        callback_dispatcher: CallbackDispatcher | None = None,
    ):
        self.db = db
        self.callbacks = callback_dispatcher or callbacks

    async def fetch_new_entries_for_download(
        self,
        limit: int = None,
        skip_entries: Collection[UUID] = (),
        skip_owners: Collection[UUID] = (),
    ) -> list[Entry]:
        """Fetch NEW entries with URLs for download processing, oldest first"""

        if limit is None:
            limit = settings.batch_size

        query = (
            select(Entry)
            .where(
                Entry.status == EntryStatus.NEW,
                _due(),
                Entry.source_type == SourceType.URL,
                Entry.source_url.isnot(None),
                Entry.id.notin_(skip_entries),
                or_(Entry.user_id.is_(None), Entry.user_id.notin_(skip_owners)),
            )
            .order_by(Entry.created_at)
            .limit(limit)
        )

        result = await self.db.execute(query)
        entries = result.scalars().all()

        logger.debug(f"Fetched {len(entries)} NEW URL entries for download")
        return list(entries)

    async def fetch_new_uploads_for_processing(self, limit: int = None) -> list[Entry]:
        """Fetch NEW upload entries and move them to IN_PROGRESS"""

        if limit is None:
            limit = settings.batch_size

        query = (
            select(Entry)
            .where(
                Entry.status == EntryStatus.NEW,
                _due(),
                Entry.source_type == SourceType.UPLOAD,
                Entry.file_path.isnot(None),
            )
            .order_by(Entry.created_at)
            .limit(limit)
        )

        result = await self.db.execute(query)
        entries = result.scalars().all()

        # Move upload entries directly to IN_PROGRESS
        for entry in entries:
            await self.update_entry_status(entry.id, EntryStatus.IN_PROGRESS)

        logger.info(f"Moved {len(entries)} NEW upload entries to IN_PROGRESS")
        return list(entries)

    async def fetch_in_progress_entries(self, limit: int = None) -> list[Entry]:
        """Fetch IN_PROGRESS entries for ASR processing"""

        if limit is None:
            limit = settings.batch_size

        query = (
            select(Entry)
            .where(
                Entry.status == EntryStatus.IN_PROGRESS,
                Entry.file_path.isnot(None),
            )
            .order_by(Entry.created_at)
            .limit(limit)
        )

        result = await self.db.execute(query)
        entries = result.scalars().all()

        logger.info(f"Fetched {len(entries)} IN_PROGRESS entries for ASR")
        return list(entries)

    async def update_entry_status(
        self,
        entry_id: UUID,
        status: EntryStatus,
        error_message: str | None = None,
    ) -> bool:
        """Update entry status and optional error message"""

        try:
            update_data = {"status": status}
            if error_message:
                update_data["error_message"] = error_message
            else:
                # Clear error message when status changes successfully
                update_data["error_message"] = None

            query = update(Entry).where(Entry.id == entry_id).values(**update_data)

            await self.db.execute(query)
            await self.db.commit()

            logger.info(f"Updated entry {entry_id} status to {status}")
        except Exception as e:
            logger.error(f"Failed to update entry {entry_id}: {str(e)}")
            await self.db.rollback()
            return False

        if status == EntryStatus.ERROR:
            await self._entry_finished(entry_id)
        return True

    async def retry_or_fail(self, entry_id: UUID, error_message: str) -> bool:
        """After a temporary error: queue the entry again, or end it in ERROR.

        Downloads and transcriptions share the count, because a failed
        transcription of a URL entry downloads it again.
        """

        try:
            result = await self.db.execute(
                update(Entry)
                .where(Entry.id == entry_id)
                .values(failed_attempts=Entry.failed_attempts + 1)
                .returning(Entry.failed_attempts)
                .execution_options(synchronize_session=False),
            )
            attempts = result.scalar_one_or_none()
        except Exception as e:
            logger.error(f"Failed to count the attempt for entry {entry_id}: {e}")
            await self.db.rollback()
            return False

        if attempts is None:
            logger.warning(f"Entry {entry_id} no longer exists, nothing to retry")
            await self.db.rollback()
            return False

        # update_entry_status commits the count together with the status
        if attempts > settings.max_retries:
            logger.error(f"Entry {entry_id} failed {attempts} times, giving up")
            return await self.update_entry_status(
                entry_id,
                EntryStatus.ERROR,
                error_message=f"{error_message} (gave up after {attempts} "
                f"attempt{'' if attempts == 1 else 's'})",
            )

        logger.info(
            f"Entry {entry_id} will be retried "
            f"({attempts} of {settings.max_retries} retries)",
        )
        return await self.update_entry_status(
            entry_id,
            EntryStatus.NEW,
            error_message=error_message,
        )

    async def _entry_finished(self, entry_id: UUID) -> None:
        """Start the entry's callback, if it has one; never fails the caller."""

        try:
            result = await self.db.execute(
                select(*CALLBACK_COLUMNS).where(Entry.id == entry_id),
            )
            row = result.first()
            if row is not None and row.callback_url:
                self.callbacks.entry_finished(dict(row._mapping))
        except Exception as e:
            logger.error(f"Could not start the callback for entry {entry_id}: {e}")
            await self.db.rollback()

    async def update_entry_file_path(
        self,
        entry_id: UUID,
        file_path: str,
        filename: str | None = None,
        file_size_bytes: int | None = None,
    ) -> bool:
        """Update entry with downloaded file path"""

        try:
            update_data = {"file_path": file_path}
            if filename:
                update_data["filename"] = filename
            if file_size_bytes is not None:
                update_data["file_size_bytes"] = file_size_bytes

            query = update(Entry).where(Entry.id == entry_id).values(**update_data)

            await self.db.execute(query)
            await self.db.commit()

            logger.info(f"Updated entry {entry_id} file path: {file_path}")
            return True

        except Exception as e:
            logger.error(f"Failed to update file path for entry {entry_id}: {str(e)}")
            await self.db.rollback()
            return False

    async def get_entry_by_id(self, entry_id: UUID) -> Entry | None:
        """Get entry by ID"""

        query = select(Entry).where(Entry.id == entry_id)
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def update_entry_transcript(
        self,
        entry_id: UUID,
        transcript: str,
        transcript_words: list[dict[str, Any]] | None = None,
        transcript_segments: list[dict[str, Any]] | None = None,
        transcription_provider: str | None = None,
        transcription_model: str | None = None,
    ) -> bool:
        """Update entry transcript plus word/segment timestamps, then mark as READY.

        transcription_provider/transcription_model record what made it (the
        model is None for providers that ignore it, such as whisper_asr).
        """

        try:
            values: dict[str, Any] = {
                "transcript": transcript,
                "status": EntryStatus.READY,
                "error_message": None,  # Clear any previous errors
                "failed_attempts": 0,
                "transcript_words": (
                    json.dumps(transcript_words, ensure_ascii=False)
                    if transcript_words
                    else None
                ),
                "transcript_segments": (
                    json.dumps(transcript_segments, ensure_ascii=False)
                    if transcript_segments
                    else None
                ),
                # Recorded here so an entry is never READY with missing metrics.
                "duration_seconds": duration_from_segments(transcript_segments),
                "word_count": count_words(transcript, transcript_words),
                "transcription_provider": transcription_provider,
                "transcription_model": transcription_model,
            }

            query = update(Entry).where(Entry.id == entry_id).values(**values)

            await self.db.execute(query)
            await self.db.commit()

            logger.info(
                f"Updated entry {entry_id} transcript and marked as READY "
                f"({len(transcript)} chars, "
                f"{len(transcript_words) if transcript_words else 0} words, "
                f"{len(transcript_segments) if transcript_segments else 0} segments, "
                f"{values['duration_seconds'] or 0:.1f}s audio)",
            )

        except Exception as e:
            logger.error(f"Failed to update transcript for entry {entry_id}: {str(e)}")
            await self.db.rollback()
            return False

        await self._entry_finished(entry_id)
        return True
