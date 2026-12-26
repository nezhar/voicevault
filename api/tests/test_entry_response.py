"""Fields of the entry response that the list cards show."""

import os
import sys
from pathlib import Path
from unittest import TestCase

sys.path.append(str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LLM_BASE_URL", "http://llm.invalid/v1")
os.environ.setdefault("LLM_MODEL", "test")

from sqlite_support import sqlite_sessionmaker

from app.models.entry import Entry, EntryStatus, SourceType
from app.models.schemas import EntryResponse


class EntryDurationTests(TestCase):
    def setUp(self):
        self.Session = sqlite_sessionmaker(self)

    def response_for(self, **values):
        with self.Session() as db:
            entry = Entry(
                title="Call",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                **values,
            )
            db.add(entry)
            db.commit()
            return EntryResponse.model_validate(entry).model_dump(mode="json")

    def test_the_stored_duration_is_returned(self):
        body = self.response_for(duration_seconds=754.5)
        self.assertEqual(body["duration_seconds"], 754.5)

    def test_an_untranscribed_entry_has_none(self):
        body = self.response_for()
        self.assertIn("duration_seconds", body)
        self.assertIsNone(body["duration_seconds"])
