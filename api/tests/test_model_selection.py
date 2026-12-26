"""Choosing the LLM and ASR model per request (LLM_MODELS / ASR_MODELS, #23)."""

import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock, patch
from uuid import UUID

sys.path.append(str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from app.api.routes import models
from app.core.config import Settings, settings
from app.core.model_options import ModelOption, choose, parse_model_options
from app.models.entry import Entry, EntryStatus, SourceType
from tests.test_uploads import UploadTestCase

ASSEMBLYAI = "assemblyai-stt-3-7,universal-2"


class ParseModelOptionsTests(TestCase):
    def test_comma_separated_ids(self):
        self.assertEqual(
            parse_model_options(" a , b,,a ", "LLM_MODELS"),
            [ModelOption("a", "a"), ModelOption("b", "b")],
        )

    def test_blank_is_no_choice(self):
        for raw in (None, "", "  "):
            self.assertEqual(parse_model_options(raw, "ASR_MODELS"), [])

    def test_json_keeps_commas_labels_and_descriptions(self):
        options = parse_model_options(
            f'["nova-3", {{"id": "{ASSEMBLYAI}", "label": "AssemblyAI", '
            '"description": "Slam-1 with fallback"}]',
            "ASR_MODELS",
        )
        self.assertEqual(
            options,
            [
                ModelOption("nova-3", "nova-3"),
                ModelOption(ASSEMBLYAI, "AssemblyAI", "Slam-1 with fallback"),
            ],
        )

    def test_mistakes_name_the_variable(self):
        for raw in (
            '["a", ',
            '[{"label": "no id"}]',
            '[{"id": "a", "price": 1}]',
            "[1]",
            '[{"id": "a", "label": 2}]',
            f'["{"x" * 256}"]',
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError) as ctx:
                parse_model_options(raw, "LLM_MODELS")
            self.assertIn("LLM_MODELS", str(ctx.exception))

    def test_a_bad_list_fails_at_startup(self):
        with self.assertRaises(ValidationError) as ctx:
            Settings(_env_file=None, llm_models='["unclosed')
        self.assertIn("LLM_MODELS", str(ctx.exception))

    def test_the_default_is_always_offered_first(self):
        configured = Settings(
            _env_file=None,
            llm_model="small",
            llm_models="big, huge",
            asr_models="nova-3",
        )
        self.assertEqual(
            [option.id for option in configured.llm_model_options],
            ["small", "big", "huge"],
        )
        # A listed default keeps its place and label.
        listed = Settings(
            _env_file=None,
            llm_model="big",
            llm_models='["small", {"id": "big", "label": "Big one"}]',
        )
        self.assertEqual(
            listed.llm_model_options,
            [ModelOption("small", "small"), ModelOption("big", "Big one")],
        )
        # No ASR_MODEL: the provider default, which the API cannot name.
        self.assertEqual(
            [option.id for option in configured.asr_model_options],
            ["nova-3"],
        )

    def test_choose(self):
        options = [ModelOption("a", "a"), ModelOption("b", "b")]
        self.assertEqual(choose(None, options, "a", "LLM"), "a")
        self.assertEqual(choose("  ", options, "a", "LLM"), "a")
        self.assertEqual(choose(" b ", options, "a", "LLM"), "b")
        with self.assertRaises(ValueError) as ctx:
            choose("c", options, "a", "LLM")
        self.assertIn("choose one of: a, b", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            choose("c", [], None, "ASR")
        self.assertIn("no ASR model choice", str(ctx.exception))


class ModelRouteTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        for name, value in (
            ("llm_model", "small"),
            ("llm_models", '["small", {"id": "big", "label": "Big"}]'),
            ("asr_model", None),
            ("asr_models", f'["nova-3", "{ASSEMBLYAI}"]'),
        ):
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client.app.include_router(models.router, prefix="/api/models")
        self.headers = self.auth(self.full)
        with self.session() as db:
            entry = Entry(
                title="Board meeting",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                transcript="Ana proposed a budget review.",
                file_path="uploads/board.mp3",
                transcription_provider="deepgram",
                transcription_model="nova-3",
                user_id=self.alice_id,
            )
            db.add(entry)
            db.commit()
            self.entry_id = str(entry.id)

    def entry(self):
        with self.session() as db:
            return db.get(Entry, UUID(self.entry_id))

    def test_lists_the_choices(self):
        response = self.client.get("/api/models", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json(),
            {
                "llm": {
                    "default": "small",
                    "options": [
                        {"id": "small", "label": "small", "description": None},
                        {"id": "big", "label": "Big", "description": None},
                    ],
                },
                "asr": {
                    "default": None,
                    "options": [
                        {"id": "nova-3", "label": "nova-3", "description": None},
                        {"id": ASSEMBLYAI, "label": ASSEMBLYAI, "description": None},
                    ],
                },
            },
        )
        self.assertEqual(self.client.get("/api/models").status_code, 401)

    def chat(self, **body):
        return self.client.post(
            f"/api/entries/{self.entry_id}/chat",
            json={"message": "Who?", **body},
            headers=self.headers,
        )

    def test_chat_uses_the_chosen_model_and_says_so(self):
        with patch("app.api.routes.entries.ChatService") as service:
            service.return_value.model = "big"
            service.return_value.chat_with_entry = AsyncMock(return_value="Ana.")
            response = self.chat(model="big")
        self.assertEqual(response.status_code, 200, response.text)
        service.assert_called_once_with(model="big")
        self.assertEqual(response.json()["model"], "big")

    def test_chat_without_a_model_uses_the_default(self):
        with patch("app.api.routes.entries.ChatService") as service:
            service.return_value.model = "small"
            service.return_value.chat_with_entry = AsyncMock(return_value="Ana.")
            response = self.chat(model="")
        self.assertEqual(response.status_code, 200, response.text)
        service.assert_called_once_with(model=None)

    def test_a_model_outside_the_list_is_refused_before_any_call(self):
        with patch("app.api.routes.entries.ChatService") as service:
            response = self.chat(model="gpt-expensive")
            summary = self.client.post(
                f"/api/entries/{self.entry_id}/summary",
                json={"model": "gpt-expensive"},
                headers=self.headers,
            )
        for refused in (response, summary):
            self.assertEqual(refused.status_code, 422)
            self.assertIn("choose one of: small, big", refused.text)
        service.assert_not_called()

    def test_summary_stores_the_model_that_wrote_it(self):
        with patch("app.api.routes.entries.ChatService") as service:
            service.return_value.model = "big"
            service.return_value.generate_summary = AsyncMock(return_value="Budget.")
            response = self.client.post(
                f"/api/entries/{self.entry_id}/summary",
                json={"model": "big"},
                headers=self.headers,
            )
            self.assertEqual(response.status_code, 200, response.text)
            service.assert_called_once_with(model="big")
            self.assertEqual(response.json()["model"], "big")
            self.assertEqual(self.entry().summary_model, "big")

            # No body at all still works, with the default.
            service.reset_mock()
            service.return_value.model = "small"
            response = self.client.post(
                f"/api/entries/{self.entry_id}/summary",
                headers=self.headers,
            )
        self.assertEqual(response.status_code, 200, response.text)
        service.assert_called_once_with(model=None)
        self.assertEqual(self.entry().summary_model, "small")
        returned = self.client.get(
            f"/api/entries/{self.entry_id}",
            headers=self.headers,
        ).json()
        self.assertEqual(returned["summary_model"], "small")
        self.assertEqual(returned["transcription_model"], "nova-3")
        self.assertEqual(returned["transcription_provider"], "deepgram")

    def upload(self, **form):
        return self.client.post(
            "/api/entries/upload",
            headers=self.headers,
            data={"title": "Recording", **form},
            files={"file": ("talk.mp3", b"audio", "audio/mpeg")},
        )

    def test_upload_and_url_import_store_the_requested_asr_model(self):
        response = self.upload(asr_model=ASSEMBLYAI)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["asr_model"], ASSEMBLYAI)

        response = self.upload(asr_model="")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["asr_model"])

        response = self.client.post(
            "/api/entries/url",
            headers=self.headers,
            json={
                "title": "Talk",
                "source_url": "https://example.com/talk",
                "asr_model": "nova-3",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["asr_model"], "nova-3")

    def test_an_asr_model_outside_the_list_creates_nothing(self):
        before = self.entry_count()
        response = self.upload(asr_model="whisper-1")
        self.assertEqual(response.status_code, 422)
        self.assertIn("ASR model 'whisper-1' is not available", response.text)
        response = self.client.post(
            "/api/entries/url",
            headers=self.headers,
            json={
                "title": "Talk",
                "source_url": "https://example.com/talk",
                "asr_model": "whisper-1",
            },
        )
        self.assertEqual(response.status_code, 422)
        with patch.object(settings, "asr_models", None):
            response = self.upload(asr_model="nova-3")
        self.assertEqual(response.status_code, 422)
        self.assertIn("no ASR model choice", response.text)
        self.assertEqual(self.entry_count(), before)
        self.assertEqual(self.s3.objects, {})

    def test_an_upload_link_carries_its_asr_model_to_the_entry(self):
        created = self.client.post(
            "/api/entries/upload-sessions",
            headers=self.headers,
            json={"filename": "talk.mp3", "asr_model": "nova-3"},
        )
        self.assertEqual(created.status_code, 201, created.text)
        link = created.json()
        self.assertEqual(link["asr_model"], "nova-3")
        response = self.client.put(
            f"/api/uploads/{link['id']}",
            headers=self.auth(link["token"]),
            content=b"audio",
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["entry"]["asr_model"], "nova-3")

        refused = self.client.post(
            "/api/entries/upload-sessions",
            headers=self.headers,
            json={"asr_model": "whisper-1"},
        )
        self.assertEqual(refused.status_code, 422)

    def metadata(self, **body):
        return self.client.put(
            f"/api/entries/{self.entry_id}/metadata",
            headers=self.headers,
            json=body,
        )

    def test_regenerating_picks_the_model_and_forgets_the_old_one(self):
        with self.session() as db:
            db.get(Entry, UUID(self.entry_id)).summary_model = "small"
            db.commit()
        response = self.metadata(regenerate_transcript=True, asr_model=ASSEMBLYAI)
        self.assertEqual(response.status_code, 200, response.text)
        entry = self.entry()
        self.assertEqual(entry.status, EntryStatus.IN_PROGRESS)
        self.assertEqual(entry.asr_model, ASSEMBLYAI)
        self.assertIsNone(entry.transcription_model)
        self.assertIsNone(entry.transcription_provider)
        self.assertIsNone(entry.summary_model)

    def test_regenerating_without_a_model_uses_the_default(self):
        with self.session() as db:
            db.get(Entry, UUID(self.entry_id)).asr_model = "nova-3"
            db.commit()
        response = self.metadata(regenerate_transcript=True)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(self.entry().asr_model)

    def test_an_asr_model_needs_a_regeneration(self):
        response = self.metadata(title="Renamed", asr_model="nova-3")
        self.assertEqual(response.status_code, 422)
        self.assertIn("regenerate_transcript", response.text)
        response = self.metadata(regenerate_transcript=True, asr_model="whisper-1")
        self.assertEqual(response.status_code, 422)
        entry = self.entry()
        self.assertEqual(entry.title, "Board meeting")
        self.assertEqual(entry.status, EntryStatus.READY)
