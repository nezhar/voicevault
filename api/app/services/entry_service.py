from sqlalchemy import or_
from sqlalchemy.orm import Session
from uuid import UUID

from app.core.config import settings
from app.models.entry import Entry, EntryStatus, SourceType
from app.models.user import User
from app.services.authz import viewable_entries_filter
from app.services.entry_metrics import count_words
from app.services.s3_service import S3Service
from app.services.transcript_edit_service import forget_edits


class RecordingNotDeleted(Exception):
    """Storage did not delete an entry's recording, so the entry was kept."""


class EntryService:
    def __init__(self, db: Session):
        self.db = db

    def create_entry(
        self,
        title: str,
        source_type: SourceType,
        source_url: str | None = None,
        filename: str | None = None,
        status: EntryStatus = EntryStatus.NEW,
        transcript: str | None = None,
        language: str | None = None,
        user_id: UUID | None = None,
        project_id: UUID | None = None,
        file_size_bytes: int | None = None,
        word_count: int | None = None,
        callback_url: str | None = None,
        callback_secret: str | None = None,
        asr_model: str | None = None,
    ) -> Entry:
        """Create a new entry"""

        entry = Entry(
            title=title,
            source_type=source_type,
            source_url=source_url,
            filename=filename,
            status=status,
            transcript=transcript,
            language=language,
            asr_model=asr_model,
            user_id=user_id,
            project_id=project_id,
            file_size_bytes=file_size_bytes,
            word_count=word_count,
            callback_url=callback_url,
            callback_secret=callback_secret,
            summary_pending=settings.summary_on_ready,
        )

        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def create_transcript_entry(
        self,
        title: str,
        transcript: str,
        language: str | None = None,
        user_id: UUID | None = None,
        project_id: UUID | None = None,
    ) -> Entry:
        """Create a ready entry from an existing transcript.

        `duration_seconds` stays NULL on purpose: a pasted transcript has no
        audio, so there is no honest duration to record.
        """

        return self.create_entry(
            title=title,
            source_type=SourceType.UPLOAD,
            status=EntryStatus.READY,
            transcript=transcript,
            language=language,
            user_id=user_id,
            project_id=project_id,
            word_count=count_words(transcript, None),
        )

    def get_entry(self, entry_id: UUID) -> Entry | None:
        """Get entry by ID"""
        return self.db.query(Entry).filter(Entry.id == entry_id).first()

    def get_entries(
        self,
        user: User,
        page: int = 1,
        per_page: int = 10,
        search: str | None = None,
        archived: bool = False,
        project_id: UUID | None = None,
        private_only: bool = False,
        owner_only: bool = False,
        allowed_projects: set[UUID] | None = None,
        include_private: bool = True,
    ) -> tuple[list[Entry], int]:
        """Visible entries (own + shared via project membership), newest first.

        allowed_projects / include_private narrow the result to where the caller
        holds entries.view: None means every project.
        """

        query = self.db.query(Entry).filter(Entry.archived.is_(archived))
        query = query.filter(
            viewable_entries_filter(user, allowed_projects, include_private),
        )

        if project_id is not None:
            query = query.filter(Entry.project_id == project_id)
        if private_only:
            query = query.filter(Entry.project_id.is_(None))
        if owner_only:
            query = query.filter(Entry.user_id == user.id)

        if search:
            search_pattern = f"%{search}%"
            query = query.filter(
                or_(
                    Entry.title.ilike(search_pattern),
                    Entry.transcript.ilike(search_pattern),
                    Entry.summary.ilike(search_pattern),
                ),
            )

        total = query.count()
        offset = (page - 1) * per_page
        entries = (
            query.order_by(Entry.created_at.desc(), Entry.id.desc())
            .offset(offset)
            .limit(per_page)
            .all()
        )
        return entries, total

    def set_entry_project(self, entry: Entry, project_id: UUID | None) -> Entry:
        """Move an entry into a project (or back to private with None)."""

        entry.project_id = project_id
        self.db.commit()
        self.db.refresh(entry)
        return entry

    def set_entry_archived(self, entry_id: UUID, archived: bool) -> Entry | None:
        """Update archive state for an entry"""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        if archived and entry.status != EntryStatus.READY:
            raise ValueError("Only READY entries can be archived")

        entry.archived = archived
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_file_path(self, entry_id: UUID, file_path: str) -> Entry | None:
        """Update entry file path"""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.file_path = file_path
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_status(self, entry_id: UUID, status: EntryStatus) -> Entry | None:
        """Update entry status"""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.status = status
        if status in (EntryStatus.NEW, EntryStatus.IN_PROGRESS):
            # Back in a worker's queue: the transcript it produces replaces the
            # edited one, so the edits must not be applied to it.
            forget_edits(self.db, entry)
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_transcript(self, entry_id: UUID, transcript: str) -> Entry | None:
        """Update entry transcript"""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.transcript = transcript
        entry.status = EntryStatus.READY
        # No audio behind an API-side transcript update, so only the word count
        # is derivable; duration_seconds is left untouched.
        entry.word_count = count_words(transcript, None)
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def requeue_for_transcription(
        self,
        entry_id: UUID,
        asr_model: str | None = None,
    ) -> Entry | None:
        """Clear transcript artifacts and put the entry back in the ASR worker's queue.

        asr_model is the model to transcribe with (None: the worker's default).
        """

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.transcript = None
        entry.transcript_words = None
        entry.transcript_segments = None
        # Manual edits belong to the transcript being replaced.
        forget_edits(self.db, entry)
        entry.summary = None
        entry.summary_model = None
        entry.asr_model = asr_model
        # The worker records these again for the new transcript.
        entry.transcription_provider = None
        entry.transcription_model = None
        # Metrics describe the discarded transcript; leaving them non-NULL would
        # keep reporting words/duration for a transcript that no longer exists
        # and would hide the row from the backfill script.
        entry.duration_seconds = None
        entry.word_count = None
        entry.error_message = None
        entry.status = EntryStatus.IN_PROGRESS
        # The new transcript gets its automatic summary like a new entry would.
        entry.summary_pending = settings.summary_on_ready
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_summary(
        self,
        entry_id: UUID,
        summary: str,
        model: str | None = None,
    ) -> Entry | None:
        """Store a summary and the LLM model that wrote it."""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.summary = summary
        entry.summary_model = model
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_metadata(
        self,
        entry_id: UUID,
        speakers: str | None,
        additional_context: str | None,
        title: str | None = None,
        language: str | None = None,
        update_language: bool = False,
    ) -> Entry | None:
        """Update title and custom metadata (speakers, additional context, language) for an entry."""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        if title is not None:
            entry.title = title
        entry.speakers = speakers
        entry.additional_context = additional_context
        if update_language:
            entry.language = language
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def update_entry_error(self, entry_id: UUID, error_message: str) -> Entry | None:
        """Update entry with error message"""

        entry = self.get_entry(entry_id)
        if not entry:
            return None

        entry.error_message = error_message
        entry.status = EntryStatus.NEW  # Reset to NEW for retry
        self.db.commit()
        self.db.refresh(entry)

        return entry

    def delete_entry(self, entry_id: UUID) -> bool:
        """Delete an entry and its recording.

        The recording goes first: when storage refuses, RecordingNotDeleted is
        raised and the entry stays, so it can be deleted again instead of leaving
        audio behind that nobody can find.
        """

        entry = self.get_entry(entry_id)
        if not entry:
            return False

        if entry.file_path:
            try:
                deleted = S3Service().delete_file(entry.file_path)
            except Exception:  # storage unreachable; S3Service has logged why
                deleted = False
            if not deleted:
                raise RecordingNotDeleted(entry.file_path)

        self.db.delete(entry)
        self.db.commit()

        return True
