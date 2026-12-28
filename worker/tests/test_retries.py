import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from loguru import logger
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.models.entry import Base, Entry, EntryStatus, SourceType
from app.services.entry_service import EntryService
from app.services.worker_service import WorkerService

logger.remove()


@compiles(PGUUID, "sqlite")
def _sqlite_uuid(type_, compiler, **kwargs):
    return "CHAR(32)"


class AsyncFacade:
    """The part of AsyncSession the entry service uses, over a plain session."""

    def __init__(self, session):
        self.session = session

    async def execute(self, statement):
        return self.session.execute(statement)

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()


class RetryTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = create_engine(f"sqlite:///{temp.name}/test.db")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.addCleanup(self.session.close)
        self.callbacks = MagicMock()
        self.service = EntryService(AsyncFacade(self.session), self.callbacks)

        for name, value in (("max_retries", 3), ("retry_delay", 60)):
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        with (
            patch("app.services.worker_service.DownloadService"),
            patch("app.services.worker_service.ASRService"),
        ):
            self.worker = WorkerService()
        self.worker.asr_service = MagicMock()
        self.worker.asr_service.validate_audio_file.return_value = (True, None)
        self.worker.asr_service.is_permanent_error.return_value = False
        self.worker.download_service.is_permanent_error.return_value = False

    def add(self, source_type=SourceType.UPLOAD, **values):
        entry = Entry(
            id=uuid.uuid4(),
            title="Weekly sync",
            source_type=source_type,
            status=EntryStatus.NEW,
            **values,
        )
        self.session.add(entry)
        self.session.commit()
        return entry.id

    def stored(self, entry_id):
        with Session(self.engine) as db:
            return db.get(Entry, entry_id)

    def wait(self, entry_id, seconds):
        """Move the entry's last change into the past."""

        with Session(self.engine) as db:
            db.query(Entry).filter(Entry.id == entry_id).update(
                {"updated_at": datetime.utcnow() - timedelta(seconds=seconds)},
            )
            db.commit()

    async def transcribe(self, entry_id):
        """One pass of the queue: the entry is due and the ASR worker takes it."""

        self.wait(entry_id, 61)
        self.session.expire_all()
        await self.service.fetch_new_uploads_for_processing()
        self.session.expire_all()
        for entry in await self.service.fetch_in_progress_entries():
            await self.worker.process_asr_entry(entry, self.service)

    async def test_ends_in_error_once_the_retries_are_used_up(self):
        entry_id = self.add(file_path="uploads/a.mp3", callback_url="https://x.test")
        self.worker.asr_service.transcribe_file = AsyncMock(
            return_value=(False, None, None, None, "connection refused"),
        )
        for attempt in (1, 2, 3):
            await self.transcribe(entry_id)
            entry = self.stored(entry_id)
            self.assertEqual(entry.status, EntryStatus.NEW)
            self.assertEqual(entry.failed_attempts, attempt)
            self.assertEqual(entry.error_message, "connection refused")
        self.callbacks.entry_finished.assert_not_called()

        await self.transcribe(entry_id)
        entry = self.stored(entry_id)
        self.assertEqual(entry.status, EntryStatus.ERROR)
        self.assertEqual(
            entry.error_message,
            "connection refused (gave up after 4 attempts)",
        )
        self.callbacks.entry_finished.assert_called_once()

        await self.transcribe(entry_id)
        self.assertEqual(self.worker.asr_service.transcribe_file.await_count, 4)

    async def test_exceptions_count_too(self):
        entry_id = self.add(file_path="uploads/a.mp3")
        self.worker.asr_service.transcribe_file = AsyncMock(
            side_effect=RuntimeError("boom"),
        )
        for _ in range(4):
            await self.transcribe(entry_id)
        self.assertEqual(self.stored(entry_id).status, EntryStatus.ERROR)

    async def test_success_clears_the_count(self):
        entry_id = self.add(file_path="uploads/a.mp3", failed_attempts=3)
        provider = self.worker.asr_service.provider_for.return_value
        provider.name = "openai"
        provider.model_used = "whisper"
        self.worker.asr_service.transcribe_file = AsyncMock(
            return_value=(True, "Hello.", None, None, None),
        )
        await self.transcribe(entry_id)
        entry = self.stored(entry_id)
        self.assertEqual(entry.status, EntryStatus.READY)
        self.assertEqual(entry.failed_attempts, 0)

    async def test_zero_retries_fail_at_once(self):
        entry_id = self.add(file_path="uploads/a.mp3")
        with patch.object(settings, "max_retries", 0):
            await self.service.retry_or_fail(entry_id, "timeout")
        entry = self.stored(entry_id)
        self.assertEqual(entry.status, EntryStatus.ERROR)
        self.assertEqual(entry.error_message, "timeout (gave up after 1 attempt)")

    async def test_a_retry_waits_for_the_delay(self):
        upload = self.add(file_path="uploads/a.mp3")
        url = self.add(SourceType.URL, source_url="https://x.test/a.mp3")
        for entry_id in (upload, url):
            await self.service.retry_or_fail(entry_id, "timeout")
            self.wait(entry_id, 30)
        self.assertEqual(await self.service.fetch_new_uploads_for_processing(), [])
        self.assertEqual(await self.service.fetch_new_entries_for_download(), [])

        for entry_id in (upload, url):
            self.wait(entry_id, 61)
        uploads = await self.service.fetch_new_uploads_for_processing()
        urls = await self.service.fetch_new_entries_for_download()
        self.assertEqual([entry.id for entry in uploads], [upload])
        self.assertEqual([entry.id for entry in urls], [url])

    async def test_downloads_and_transcriptions_share_the_count(self):
        entry_id = self.add(SourceType.URL, source_url="https://x.test/a.mp3")
        download = self.worker.download_service
        download.download_from_url = AsyncMock(
            return_value=(True, ("uploads/a.mp3", "a.mp3", 10), None),
        )
        self.worker.asr_service.transcribe_file = AsyncMock(
            return_value=(False, None, None, None, "connection refused"),
        )
        for _ in range(6):
            self.wait(entry_id, 61)
            self.session.expire_all()
            for entry in await self.service.fetch_new_entries_for_download():
                await self.worker.process_download_entry(entry, self.service)
            self.session.expire_all()
            for entry in await self.service.fetch_in_progress_entries():
                await self.worker.process_asr_entry(entry, self.service)
        self.assertEqual(self.stored(entry_id).status, EntryStatus.ERROR)
        self.assertEqual(download.download_from_url.await_count, 4)

    async def test_an_entry_deleted_meanwhile_is_left_alone(self):
        self.assertFalse(await self.service.retry_or_fail(uuid.uuid4(), "timeout"))
