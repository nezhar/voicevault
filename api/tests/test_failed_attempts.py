import sys
from pathlib import Path
from unittest import TestCase

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.models.entry import Entry, EntryStatus, SourceType
from app.services.entry_service import EntryService
from tests.sqlite_support import sqlite_sessionmaker


class FailedAttemptsTests(TestCase):
    """Queueing an entry again gives the workers their full number of retries."""

    def setUp(self):
        self.db = sqlite_sessionmaker(self)()
        self.addCleanup(self.db.close)
        entry = Entry(
            title="Weekly sync",
            source_type=SourceType.UPLOAD,
            file_path="uploads/a.mp3",
            status=EntryStatus.ERROR,
            failed_attempts=4,
        )
        self.db.add(entry)
        self.db.commit()
        self.entry_id = entry.id
        self.service = EntryService(self.db)

    def test_retranscribing_starts_from_zero(self):
        entry = self.service.requeue_for_transcription(self.entry_id)
        self.assertEqual(entry.failed_attempts, 0)

    def test_setting_a_queue_status_starts_from_zero(self):
        for status, expected in (
            (EntryStatus.COMPLETE, 4),
            (EntryStatus.NEW, 0),
        ):
            with self.subTest(status=status):
                entry = self.service.update_entry_status(self.entry_id, status)
                self.assertEqual(entry.failed_attempts, expected)
