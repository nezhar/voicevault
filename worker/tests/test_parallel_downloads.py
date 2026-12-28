import asyncio
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import yt_dlp
from loguru import logger
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

sys.path.append(str(Path(__file__).resolve().parents[1]))
sys.path.append(str(Path(__file__).resolve().parent))

from app.core.config import settings
from app.models.entry import Base, Entry, EntryStatus, SourceType
from app.services.download_service import DownloadService
from app.services.worker_service import WorkerService
from test_retries import AsyncFacade

logger.remove()

ALICE, BOB = uuid.uuid4(), uuid.uuid4()


class QueueTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.engine = create_engine(f"sqlite:///{temp.name}/test.db")
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.created = datetime(2026, 1, 1)

        test = self

        class SessionScope:
            async def __aenter__(self):
                self.session = Session(test.engine, expire_on_commit=False)
                return AsyncFacade(self.session)

            async def __aexit__(self, *exc):
                self.session.close()

        for patcher in (
            patch("app.services.worker_service.AsyncSessionLocal", SessionScope),
            patch.object(settings, "download_concurrency", 3),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        with patch("app.services.worker_service.DownloadService"):
            self.worker = WorkerService()

        self.release = asyncio.Event()
        self.started = []

        async def download(url, entry_id):
            self.started.append(url)
            if "slow" in url:
                await self.release.wait()
            return True, (f"files/{entry_id}.mp3", "a.mp3", 10), None

        self.worker.download_service.download_from_url = download

    def add(self, name, owner=ALICE, source_type=SourceType.URL):
        self.created += timedelta(seconds=1)
        url = source_type == SourceType.URL
        entry = Entry(
            id=uuid.uuid4(),
            title=name,
            source_type=source_type,
            source_url=name if url else None,
            file_path=None if url else name,
            status=EntryStatus.NEW,
            user_id=owner,
            created_at=self.created,
        )
        with Session(self.engine) as db:
            db.add(entry)
            db.commit()
            return entry.id

    def status(self, entry_id):
        with Session(self.engine) as db:
            return db.get(Entry, entry_id).status

    async def cycle(self):
        await self.worker.process_download_entries()
        for _ in range(20):
            await asyncio.sleep(0)

    async def finish(self):
        self.release.set()
        await asyncio.gather(*(task for task, _ in self.worker.downloads.values()))

    async def test_a_slow_download_holds_up_nobody(self):
        self.add("slow")
        await self.cycle()
        upload = self.add("uploads/b.mp3", BOB, SourceType.UPLOAD)
        fast = self.add("fast", BOB)
        await self.cycle()

        self.assertEqual(self.status(upload), EntryStatus.IN_PROGRESS)
        self.assertEqual(self.started, ["slow", "fast"])
        self.assertEqual(self.status(fast), EntryStatus.IN_PROGRESS)
        self.assertEqual(len(self.worker.downloads), 1)
        await self.finish()
        self.assertEqual(self.worker.downloads, {})

    async def test_one_user_cannot_take_every_slot(self):
        for number in range(5):
            self.add(f"slow-{number}")
        await self.cycle()
        await self.cycle()
        self.assertEqual(self.started, ["slow-0", "slow-1"])

        self.add("slow-bob", BOB)
        self.add("slow-nobody", None)
        await self.cycle()
        self.assertEqual(self.started, ["slow-0", "slow-1", "slow-bob"])

        await self.finish()
        await self.cycle()
        self.assertEqual(len(self.started), 6)

    async def test_a_crash_frees_the_slot(self):
        self.add("a")
        self.worker.process_download_entry = AsyncMock(side_effect=RuntimeError)
        await self.cycle()
        self.assertEqual(self.worker.downloads, {})


class TimeoutTests(IsolatedAsyncioTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for patcher in (
            patch("app.services.download_service.S3Service"),
            patch("app.services.download_service.AudioConversionService"),
            patch.object(settings, "download_dir", temp.name),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.service = DownloadService()

    async def test_a_download_that_takes_too_long_ends_in_a_permanent_error(self):
        async def forever(url, entry_id):
            await asyncio.sleep(60)

        self.service._download_direct_file = forever
        with patch.object(settings, "download_timeout", 0.01):
            success, _, error = await self.service.download_from_url(
                "https://media.example.com/a.mp3",
                "entry",
            )
        self.assertFalse(success)
        self.assertIn("longer than", error)
        self.assertTrue(self.service.is_permanent_error(error))

    async def test_a_timeout_of_the_connection_is_not_the_limit(self):
        self.service._download_direct_file = AsyncMock(side_effect=TimeoutError("read"))
        _, _, error = await self.service.download_from_url(
            "https://media.example.com/a.mp3",
            "entry",
        )
        self.assertFalse(self.service.is_permanent_error(error))

    async def test_yt_dlp_stops_at_the_limit(self):
        hook = self.service._get_ydl_opts("entry")["progress_hooks"][0]
        hook({"status": "downloading"})
        with patch.object(settings, "download_timeout", -1):
            late = self.service._get_ydl_opts("entry")["progress_hooks"][0]
        with self.assertRaises(yt_dlp.utils.DownloadCancelled):
            late({"status": "downloading"})
