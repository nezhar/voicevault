"""Transcribing an entry with the ASR model it asked for (ASR_MODELS, #23)."""

import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from loguru import logger
from pydantic import ValidationError

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import ASRProvider, Settings
from app.services.asr_providers import create_provider
from app.services.asr_service import ASRService
from app.services.entry_service import EntryService
from app.services.worker_service import WorkerService

logger.remove()

ASSEMBLYAI = "assemblyai-stt-3-7,universal-2"


def make_settings(**overrides):
    values = {
        "asr_provider": ASRProvider.ASSEMBLYAI,
        "assemblyai_api_key": "test-key",
        "asr_models": f'["universal-2", "{ASSEMBLYAI}"]',
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class ModelListTests(TestCase):
    def test_allowed_ids_include_the_default(self):
        settings = make_settings(asr_model="slam-1")
        self.assertEqual(settings.asr_model_ids, {"slam-1", "universal-2", ASSEMBLYAI})
        self.assertEqual(
            make_settings(asr_models="a, b").asr_model_ids,
            {"a", "b"},
        )
        self.assertEqual(make_settings(asr_models="").asr_model_ids, set())

    def test_a_bad_list_fails_at_startup(self):
        with self.assertRaises(ValidationError) as ctx:
            make_settings(asr_models='["unclosed')
        self.assertIn("ASR_MODELS", str(ctx.exception))


class ProviderForTests(TestCase):
    def setUp(self):
        self.service = ASRService(
            provider=create_provider(make_settings(asr_model="slam-1")),
        )
        self.default = self.service.provider

    def test_an_allowed_model_gets_a_copy_with_the_same_client(self):
        provider = self.service.provider_for(ASSEMBLYAI)
        self.assertIsNot(provider, self.default)
        self.assertEqual(provider.model, ASSEMBLYAI)
        # AssemblyAI turns a comma-separated model into its speech_models list.
        self.assertEqual(provider.speech_models, ["assemblyai-stt-3-7", "universal-2"])
        self.assertIs(provider.http, self.default.http)
        # The configured provider keeps its own model.
        self.assertEqual(self.default.model, "slam-1")
        self.assertIs(self.service.provider_for("slam-1"), self.default)

    def test_no_model_or_an_unlisted_one_uses_the_default(self):
        self.assertIs(self.service.provider_for(None), self.default)
        self.assertIs(self.service.provider_for(""), self.default)
        with patch("app.services.asr_service.logger") as log:
            self.assertIs(self.service.provider_for("whisper-1"), self.default)
        self.assertIn("not in ASR_MODELS", log.warning.call_args.args[0])

    def test_a_server_that_picks_its_own_model_records_none(self):
        # whisper-asr-webservice loads its model at startup; ASR_MODEL and a
        # requested model never reach it, so neither is recorded as the one that ran.
        service = ASRService(
            provider=create_provider(
                make_settings(
                    asr_provider=ASRProvider.WHISPER_ASR,
                    asr_model="large-v3",
                    asr_models="large-v3, small",
                ),
            ),
        )
        self.assertIs(service.provider_for("small"), service.provider)
        self.assertEqual(service.provider.model, "large-v3")
        self.assertIsNone(service.provider.model_used)
        self.assertEqual(self.default.model_used, "slam-1")
        self.assertEqual(self.service.provider_for(ASSEMBLYAI).model_used, ASSEMBLYAI)

    def test_transcription_goes_through_the_chosen_provider(self):
        chosen = self.service.provider_for("universal-2")
        with (
            patch.object(type(chosen), "transcribe", autospec=True) as transcribe,
        ):
            transcribe.return_value = ("Hello.", None, None)
            text, _, _ = self.service._transcribe_sync("/tmp/a.mp3", "e", None, chosen)
        self.assertEqual(text, "Hello.")
        self.assertIs(transcribe.call_args.args[0], chosen)


class RecordedModelTests(IsolatedAsyncioTestCase):
    async def test_the_worker_records_provider_and_model(self):
        provider = SimpleNamespace(
            name="assemblyai",
            model="universal-2",
            model_used="universal-2",
        )
        asr_service = MagicMock()
        asr_service.provider_for.return_value = provider
        asr_service.validate_audio_file.return_value = (True, None)
        asr_service.transcribe_file = AsyncMock(
            return_value=(True, "Hello.", None, None, None),
        )
        worker = WorkerService.__new__(WorkerService)
        worker.asr_service = asr_service
        entry_service = MagicMock()
        entry_service.update_entry_transcript = AsyncMock(return_value=True)
        entry = SimpleNamespace(
            id=uuid.uuid4(),
            title="Standup",
            file_path="uploads/a.mp3",
            language=None,
            asr_model="universal-2",
        )

        await worker.process_asr_entry(entry, entry_service)

        asr_service.provider_for.assert_called_once_with("universal-2")
        self.assertIs(
            asr_service.transcribe_file.call_args.kwargs["provider"],
            provider,
        )
        kwargs = entry_service.update_entry_transcript.call_args.kwargs
        self.assertEqual(kwargs["transcription_provider"], "assemblyai")
        self.assertEqual(kwargs["transcription_model"], "universal-2")

    async def test_the_update_stores_them(self):
        result = MagicMock()
        result.first.return_value = None
        db = MagicMock()
        db.execute = AsyncMock(return_value=result)
        db.commit = AsyncMock()
        service = EntryService(db, MagicMock())
        await service.update_entry_transcript(
            uuid.uuid4(),
            "Hello.",
            transcription_provider="deepgram",
            transcription_model="nova-3",
        )
        statement = db.execute.await_args_list[0].args[0]
        values = {
            column.key: value.value for column, value in statement._values.items()
        }
        self.assertEqual(values["transcription_provider"], "deepgram")
        self.assertEqual(values["transcription_model"], "nova-3")
