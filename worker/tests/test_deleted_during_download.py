import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.models.entry import EntryStatus
from app.services.worker_service import WorkerService

logger.remove()


class DeletedDuringDownloadTests(IsolatedAsyncioTestCase):
    def setUp(self):
        with patch("app.services.worker_service.DownloadService"):
            self.worker = WorkerService()
        self.entry = SimpleNamespace(
            id=uuid.uuid4(),
            source_url="https://media.example.com/a.mp3",
        )
        self.key = f"files/{self.entry.id}/{self.entry.id}.mp3"
        self.worker.download_service.download_from_url = AsyncMock(
            return_value=(True, (self.key, "a.mp3", 1000), None),
        )
        self.storage = self.worker.download_service.s3_service
        self.entries = MagicMock()
        self.entries.update_entry_file_path = AsyncMock(return_value=True)
        self.entries.update_entry_status = AsyncMock(return_value=True)

    async def test_the_recording_of_a_deleted_entry_is_removed(self):
        self.entries.get_entry_by_id = AsyncMock(return_value=None)

        self.assertFalse(
            await self.worker.process_url_download(self.entry, self.entries),
        )

        self.storage.delete_file.assert_called_once_with(self.key)
        self.entries.update_entry_status.assert_not_awaited()

    async def test_the_recording_of_an_existing_entry_stays(self):
        self.entries.get_entry_by_id = AsyncMock(return_value=self.entry)

        self.assertTrue(
            await self.worker.process_url_download(self.entry, self.entries),
        )

        self.storage.delete_file.assert_not_called()
        self.entries.update_entry_status.assert_awaited_once_with(
            self.entry.id,
            EntryStatus.IN_PROGRESS,
        )
