"""Optional speaker labels on transcript words and segments."""

import json
import os
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LLM_BASE_URL", "http://llm.invalid/v1")
os.environ.setdefault("LLM_MODEL", "test")

from fastapi.testclient import TestClient
from sqlite_support import sqlite_sessionmaker

from app.core import auth as auth_module
from app.core.config import AuthMode
from app.db.database import get_db
from app.main import app
from app.models.entry import Entry, EntryStatus, SourceType
from app.models.schemas import EntryResponse, TranscriptSegment, TranscriptWord
from app.models.user import User
from app.services.session_service import SESSION_COOKIE_NAME, SessionService

WORDS = [
    {"word": "Hello", "start": 0.0, "end": 0.5, "speaker": "S1"},
    {"word": "Hi", "start": 1.5, "end": 2.0, "speaker": "S2"},
]
SEGMENTS = [
    {"text": "Hello there.", "start": 0.0, "end": 1.2, "speaker": "S1"},
    {"text": "Hi.", "start": 1.5, "end": 2.0, "speaker": "S2"},
]


def without_speakers(items):
    return [{k: v for k, v in item.items() if k != "speaker"} for item in items]


class SchemaTests(TestCase):
    def test_speaker_round_trips(self):
        word = TranscriptWord.model_validate(WORDS[0])
        segment = TranscriptSegment.model_validate(SEGMENTS[0])
        self.assertEqual(word.speaker, "S1")
        self.assertEqual(word.model_dump(), WORDS[0])
        self.assertEqual(json.loads(segment.model_dump_json()), SEGMENTS[0])

    def test_unset_speaker_is_left_out(self):
        word = TranscriptWord(word="Hello", start=0.0, end=0.5)
        segment = TranscriptSegment(text="Hello", start=0.0, end=0.5, speaker=None)
        self.assertIsNone(word.speaker)
        self.assertEqual(word.model_dump(), {"word": "Hello", "start": 0.0, "end": 0.5})
        self.assertNotIn("speaker", json.loads(segment.model_dump_json()))


class EntryRouteTests(TestCase):
    def setUp(self):
        self.Session = sqlite_sessionmaker(self)
        for name, value in (
            ("auth_mode", AuthMode.OIDC),
            ("admin_emails", "admin@test"),
        ):
            patcher = patch.object(auth_module.settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        def override_db():
            db = self.Session()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        self.addCleanup(app.dependency_overrides.pop, get_db, None)

        with self.Session() as db:
            user = User(
                email="admin@test",
                display_name="admin",
                issuer="i",
                subject="admin@test",
            )
            db.add(user)
            db.flush()
            self.user = user.id
            db.commit()
            _, token = SessionService(db).create_session(self.user)
        self.client = TestClient(app)
        self.client.cookies.set(SESSION_COOKIE_NAME, token)

    def add_entry(self, words, segments):
        with self.Session() as db:
            entry = Entry(
                title="Call",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                transcript="Hello there. Hi.",
                transcript_words=json.dumps(words),
                transcript_segments=json.dumps(segments),
                user_id=self.user,
            )
            db.add(entry)
            db.commit()
            return entry.id

    def get(self, entry_id):
        response = self.client.get(f"/api/entries/{entry_id}")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_stored_speakers_are_returned(self):
        body = self.get(self.add_entry(WORDS, SEGMENTS))
        self.assertEqual(body["transcript_words"], WORDS)
        self.assertEqual(body["transcript_segments"], SEGMENTS)

    def test_transcripts_without_speakers_are_unchanged(self):
        words, segments = without_speakers(WORDS), without_speakers(SEGMENTS)
        body = self.get(self.add_entry(words, segments))
        self.assertEqual(body["transcript_words"], words)
        self.assertEqual(body["transcript_segments"], segments)
        # Only the speaker key is dropped; other unset fields are still null
        self.assertIn("summary", body)
        self.assertIsNone(body["summary"])

    def test_openapi_lists_the_optional_field(self):
        schemas = app.openapi()["components"]["schemas"]
        for name, required in (
            ("TranscriptWord", ["word", "start", "end"]),
            ("TranscriptSegment", ["text", "start", "end"]),
        ):
            schema = next(
                value
                for key, value in schemas.items()
                if key == name or key.startswith(f"{name}-")
            )
            self.assertIn("speaker", schema["properties"])
            self.assertEqual(schema["required"], required)

    def test_entry_response_validates_stored_json(self):
        with self.Session() as db:
            entry = db.get(Entry, self.add_entry(WORDS, SEGMENTS))
            response = EntryResponse.model_validate(entry)
        self.assertEqual(
            [word.speaker for word in response.transcript_words],
            ["S1", "S2"],
        )
