import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.services.worker_service import WorkerService


class LogPrivacyTests(IsolatedAsyncioTestCase):
    """Logs often leave the server, so they name entries by id only."""

    def setUp(self):
        with patch("app.services.worker_service.DownloadService"):
            self.worker = WorkerService()
        self.entry = SimpleNamespace(
            id=uuid.uuid4(),
            title="Layoffs in March",
            source_url="https://media.example.com/layoffs.mp3?key=abc",
            file_path="files/a.mp3",
        )
        self.entries = MagicMock()
        self.entries.update_entry_status = AsyncMock()
        self.lines = []
        sink = logger.add(self.lines.append, level="DEBUG", format="{message}")
        self.addCleanup(logger.remove, sink)

    def check(self):
        log = "".join(self.lines)
        self.assertIn(str(self.entry.id), log)
        for private in ("Layoffs", "layoffs", "key=abc"):
            self.assertNotIn(private, log)

    async def test_download(self):
        self.worker.download_service.download_from_url = AsyncMock(
            return_value=(False, None, "HTTP error downloading file: 404"),
        )
        self.worker.download_service.is_permanent_error.return_value = False
        with patch.object(self.entries, "retry_or_fail", AsyncMock(), create=True):
            await self.worker.process_download_entry(self.entry, self.entries)
        self.check()
        self.assertIn("media.example.com", "".join(self.lines))

    async def test_transcription(self):
        self.worker.asr_service = MagicMock()
        self.worker.asr_service.validate_audio_file.return_value = (False, "broken")
        await self.worker.process_asr_entry(self.entry, self.entries)
        self.check()
