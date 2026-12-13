import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

import httpx
from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import ASRProvider, Settings
from app.services.asr_providers import PROVIDERS, create_provider
from app.services.asr_providers.base import (
    normalize_segment,
    normalize_word,
    parse_whisper_json,
)
from app.services.asr_providers.groq import GroqProvider
from app.services.asr_providers.openai_compatible import OpenAICompatibleProvider
from app.services.asr_providers.whisper_asr import WhisperASRProvider
from app.services.asr_service import ASRService
from app.services.audio_chunking_service import AudioChunkingService

MB = 1024 * 1024

# Keep test output readable; providers log every request
logger.remove()


def make_settings(**overrides):
    values = {"asr_provider": ASRProvider.GROQ, "groq_api_key": "test-key"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


def mock_http(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class AudioFileMixin:
    def setUp(self):
        handle, self.audio_path = tempfile.mkstemp(suffix=".mp3")
        os.write(handle, b"ID3fake-mp3-bytes")
        os.close(handle)

    def tearDown(self):
        os.unlink(self.audio_path)


class NormalizationTests(TestCase):
    def test_word_accepts_word_or_text_key_and_rounds(self):
        self.assertEqual(
            normalize_word({"word": "hi", "start": 0.12345, "end": "0.5"}),
            {"word": "hi", "start": 0.123, "end": 0.5},
        )
        self.assertEqual(
            normalize_word({"text": "yo", "start": 1, "end": 2}),
            {"word": "yo", "start": 1.0, "end": 2.0},
        )

    def test_word_without_timing_is_dropped(self):
        self.assertIsNone(normalize_word({"word": "hi"}))
        self.assertIsNone(normalize_word({"word": "hi", "start": "x", "end": 1}))
        self.assertIsNone(normalize_word({"start": 0, "end": 1}))

    def test_blank_segment_is_dropped(self):
        self.assertIsNone(normalize_segment({"text": "  ", "start": 0, "end": 1}))
        self.assertEqual(
            normalize_segment({"text": " Hello ", "start": 0, "end": 1.5}),
            {"text": "Hello", "start": 0.0, "end": 1.5},
        )

    def test_whisper_json_with_nested_words(self):
        text, words, segments = parse_whisper_json(
            {
                "text": " Hello world ",
                "segments": [
                    {
                        "text": "Hello world",
                        "start": 0,
                        "end": 1,
                        "words": [
                            {"word": "Hello", "start": 0, "end": 0.4},
                            {"word": "world", "start": 0.5, "end": 1},
                        ],
                    },
                ],
            },
        )
        self.assertEqual(text, "Hello world")
        self.assertEqual([w["word"] for w in words], ["Hello", "world"])
        self.assertEqual(segments, [{"text": "Hello world", "start": 0.0, "end": 1.0}])

    def test_whisper_json_with_top_level_words(self):
        _, words, segments = parse_whisper_json(
            {"text": "Hi", "words": [{"word": "Hi", "start": 0, "end": 0.3}]},
        )
        self.assertEqual(words, [{"word": "Hi", "start": 0.0, "end": 0.3}])
        self.assertIsNone(segments)

    def test_whisper_json_without_text(self):
        self.assertEqual(parse_whisper_json({"text": "  "}), (None, None, None))


class UploadLimitTests(TestCase):
    def test_groq_defaults_to_max_file_size(self):
        provider = GroqProvider(make_settings(), client=object())
        self.assertEqual(provider.max_upload_bytes, 25 * MB)
        provider = GroqProvider(make_settings(max_file_size=100 * MB), client=object())
        self.assertEqual(provider.max_upload_bytes, 100 * MB)

    def test_asr_max_file_size_overrides_the_provider_default(self):
        provider = GroqProvider(
            make_settings(max_file_size=100 * MB, asr_max_file_size=10 * MB),
            client=object(),
        )
        self.assertEqual(provider.max_upload_bytes, 10 * MB)

    def test_zero_disables_chunking(self):
        provider = GroqProvider(make_settings(asr_max_file_size=0), client=object())
        self.assertIsNone(provider.max_upload_bytes)

    def test_self_hosted_providers_have_no_limit_unless_configured(self):
        settings = make_settings(asr_provider=ASRProvider.OPENAI)
        self.assertIsNone(OpenAICompatibleProvider(settings).max_upload_bytes)
        self.assertIsNone(WhisperASRProvider(settings).max_upload_bytes)
        hosted = make_settings(
            asr_provider=ASRProvider.OPENAI,
            asr_max_file_size=25 * MB,
        )
        self.assertEqual(OpenAICompatibleProvider(hosted).max_upload_bytes, 25 * MB)

    def test_empty_environment_value_means_unset(self):
        with patch.dict(os.environ, {"ASR_MAX_FILE_SIZE": ""}):
            self.assertIsNone(Settings(_env_file=None).asr_max_file_size)
        with patch.dict(os.environ, {"ASR_MAX_FILE_SIZE": "1048576"}):
            self.assertEqual(Settings(_env_file=None).asr_max_file_size, MB)

    def test_service_chunks_only_above_the_limit(self):
        limited = SimpleNamespace(
            name="fake",
            max_upload_bytes=MB,
            describe=lambda: "fake",
        )
        service = ASRService(provider=limited)
        self.assertFalse(service._exceeds_limit(MB))
        self.assertTrue(service._exceeds_limit(MB + 1))
        self.assertEqual(service.audio_chunking_service.max_chunk_size, MB)

        unlimited = SimpleNamespace(
            name="fake",
            max_upload_bytes=None,
            describe=lambda: "fake",
        )
        self.assertFalse(ASRService(provider=unlimited)._exceeds_limit(10**12))


class DurationLimitTests(TestCase):
    def test_provider_defaults(self):
        self.assertIsNone(
            GroqProvider(make_settings(), client=object()).max_duration_seconds,
        )
        assemblyai = make_settings(
            asr_provider=ASRProvider.ASSEMBLYAI,
            assemblyai_api_key="key",
        )
        self.assertEqual(create_provider(assemblyai).max_duration_seconds, 10 * 3600)
        elevenlabs = make_settings(
            asr_provider=ASRProvider.ELEVENLABS,
            elevenlabs_api_key="key",
        )
        self.assertEqual(create_provider(elevenlabs).max_duration_seconds, 15 * 3600)

    def test_asr_max_duration_overrides_the_provider_default(self):
        provider = GroqProvider(make_settings(asr_max_duration=3600), client=object())
        self.assertEqual(provider.max_duration_seconds, 3600)
        disabled = make_settings(
            asr_provider=ASRProvider.ASSEMBLYAI,
            assemblyai_api_key="key",
            asr_max_duration=0,
        )
        self.assertIsNone(create_provider(disabled).max_duration_seconds)

    def test_empty_environment_value_means_unset(self):
        with patch.dict(os.environ, {"ASR_MAX_DURATION": ""}):
            self.assertIsNone(Settings(_env_file=None).asr_max_duration)
        with patch.dict(os.environ, {"ASR_MAX_DURATION": "1800"}):
            self.assertEqual(Settings(_env_file=None).asr_max_duration, 1800)

    def service(self, max_upload_bytes=None, max_duration_seconds=3600):
        provider = SimpleNamespace(
            name="fake",
            max_upload_bytes=max_upload_bytes,
            max_duration_seconds=max_duration_seconds,
            describe=lambda: "fake",
            validate_request=lambda language: None,
        )
        service = ASRService(provider=provider)
        service._s3_service = SimpleNamespace(
            file_exists=lambda key: True,
            get_file_info=lambda key: {"size": MB},
            create_temp_download=lambda key: "/tmp/audio.mp3",
            cleanup_temp_file=lambda path: None,
        )
        service.audio_chunking_service.has_audio_stream = AsyncMock(return_value=True)
        service._transcribe_single_file = AsyncMock(return_value="single")
        service._transcribe_chunked_file = AsyncMock(return_value="chunked")
        return service

    def transcribe(self, service, duration):
        probe = AsyncMock(return_value=duration)
        with patch.object(ASRService, "_probe_audio_duration", probe):
            result = asyncio.run(service.transcribe_file("e/audio.mp3", "e"))
        return result, probe

    def test_service_chunks_audio_longer_than_the_limit(self):
        result, probe = self.transcribe(self.service(), 3601.0)
        self.assertEqual(result, "chunked")
        probe.assert_awaited_once_with("/tmp/audio.mp3")

    def test_service_sends_shorter_audio_whole(self):
        self.assertEqual(self.transcribe(self.service(), 3600.0)[0], "single")
        # An unknown duration does not block the file
        self.assertEqual(self.transcribe(self.service(), None)[0], "single")

    def test_service_skips_the_probe_without_a_duration_limit(self):
        result, probe = self.transcribe(self.service(max_duration_seconds=None), 10**6)
        self.assertEqual(result, "single")
        probe.assert_not_awaited()

    def test_service_skips_the_probe_when_the_size_already_requires_chunks(self):
        result, probe = self.transcribe(self.service(max_upload_bytes=MB - 1), 1.0)
        self.assertEqual(result, "chunked")
        probe.assert_not_awaited()


class ChunkDurationTests(TestCase):
    def chunk(self, service, duration):
        handle, path = tempfile.mkstemp(suffix=".mp3")
        os.write(handle, b"x" * 1000)
        os.close(handle)
        self.addCleanup(os.unlink, path)
        service._get_audio_duration = AsyncMock(return_value=duration)
        service._create_chunks = AsyncMock(return_value=[path])
        return asyncio.run(service.chunk_audio_file(path, "e"))

    def test_audio_within_both_limits_is_not_split(self):
        service = AudioChunkingService(max_chunk_size=MB, max_chunk_duration=3600)
        success, chunks, error = self.chunk(service, 3600.0)
        self.assertTrue(success, error)
        self.assertEqual(len(chunks), 1)
        service._create_chunks.assert_not_awaited()

    def test_long_audio_is_split_without_a_size_limit(self):
        service = AudioChunkingService(max_chunk_duration=3600)
        self.assertIsNone(service.max_chunk_size)
        success, chunks, error = self.chunk(service, 7200.0)
        self.assertTrue(success, error)
        self.assertEqual(service._create_chunks.await_args.args[1], 300)

    def test_chunks_stay_below_a_short_duration_limit(self):
        service = AudioChunkingService(max_chunk_duration=20)
        success, chunks, error = self.chunk(service, 60.0)
        self.assertTrue(success, error)
        self.assertEqual(service._create_chunks.await_args.args[1], 18)

    def test_size_limit_alone_keeps_the_old_behaviour(self):
        service = AudioChunkingService(max_chunk_size=MB)
        self.assertIsNone(service.max_chunk_duration)
        self.chunk(service, 60.0)
        service._get_audio_duration.assert_not_awaited()
        service._create_chunks.assert_not_awaited()

    def test_defaults_to_max_file_size_without_any_limit(self):
        service = AudioChunkingService()
        self.assertEqual(service.max_chunk_size, 25 * MB)


class ModelTests(TestCase):
    def test_provider_default_model_when_unset(self):
        provider = GroqProvider(make_settings(), client=object())
        self.assertEqual(provider.model, "whisper-large-v3-turbo")
        with patch.dict(os.environ, {"ASR_MODEL": ""}):
            self.assertIsNone(Settings(_env_file=None).asr_model)

    def test_asr_model_overrides_the_default(self):
        provider = GroqProvider(
            make_settings(asr_model="whisper-large-v3"),
            client=object(),
        )
        self.assertEqual(provider.model, "whisper-large-v3")


class RegistryTests(TestCase):
    def test_every_provider_value_is_registered(self):
        self.assertEqual(set(PROVIDERS), set(ASRProvider))
        for value, provider_class in PROVIDERS.items():
            self.assertEqual(provider_class.name, value.value)

    def test_groq_requires_an_api_key(self):
        with self.assertRaises(ValueError):
            create_provider(make_settings(groq_api_key=None))

    def test_creates_the_selected_provider(self):
        provider = create_provider(make_settings(asr_provider=ASRProvider.WHISPER_ASR))
        self.assertIsInstance(provider, WhisperASRProvider)


class GroqProviderTests(AudioFileMixin, TestCase):
    def test_sends_language_and_parses_sdk_objects(self):
        calls = []

        class Item(SimpleNamespace):
            def model_dump(self):
                return dict(self.__dict__)

        def create(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(
                text=" Hallo Welt ",
                words=[
                    Item(word="Hallo", start=0, end=0.4),
                    Item(word="Welt", start=0.5, end=1),
                ],
                segments=[Item(text="Hallo Welt", start=0, end=1)],
            )

        client = SimpleNamespace(
            audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)),
        )
        provider = GroqProvider(make_settings(), client=client)
        text, words, segments = provider.transcribe(self.audio_path, "de", "e1")

        self.assertEqual(text, "Hallo Welt")
        self.assertEqual(len(words), 2)
        self.assertEqual(segments[0]["text"], "Hallo Welt")
        self.assertEqual(calls[0]["language"], "de")
        self.assertEqual(calls[0]["model"], "whisper-large-v3-turbo")
        self.assertEqual(calls[0]["timestamp_granularities"], ["word", "segment"])

    def test_omits_language_for_auto_detection(self):
        calls = []

        def create(**kwargs):
            calls.append(kwargs)
            return {"text": "hi"}

        client = SimpleNamespace(
            audio=SimpleNamespace(transcriptions=SimpleNamespace(create=create)),
        )
        provider = GroqProvider(make_settings(), client=client)
        self.assertEqual(provider.transcribe(self.audio_path), ("hi", None, None))
        self.assertNotIn("language", calls[0])


class OpenAICompatibleProviderTests(AudioFileMixin, TestCase):
    def settings(self, **overrides):
        values = {
            "asr_provider": ASRProvider.OPENAI,
            "openai_asr_url": "https://asr.example/",
            "openai_asr_api_key": "sk-test",
            "asr_model": "whisper-1",
        }
        values.update(overrides)
        return make_settings(**values)

    def test_posts_multipart_with_auth_and_parses_top_level_words(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["auth"] = request.headers.get("authorization")
            seen["body"] = request.read()
            return httpx.Response(
                200,
                json={
                    "text": "Hello",
                    "words": [{"word": "Hello", "start": 0, "end": 0.5}],
                    "segments": [{"text": "Hello", "start": 0, "end": 0.5}],
                },
            )

        provider = OpenAICompatibleProvider(self.settings(), http=mock_http(handler))
        text, words, segments = provider.transcribe(self.audio_path, "en")

        self.assertEqual(seen["url"], "https://asr.example/v1/audio/transcriptions")
        self.assertEqual(seen["auth"], "Bearer sk-test")
        for field in (
            b"whisper-1",
            b"verbose_json",
            b'name="timestamp_granularities[]"\r\n\r\nsegment',
            b'name="language"',
            b"ID3fake-mp3-bytes",
        ):
            self.assertIn(field, seen["body"])
        self.assertEqual(text, "Hello")
        self.assertEqual(words, [{"word": "Hello", "start": 0.0, "end": 0.5}])
        self.assertEqual(len(segments), 1)

    def body_for(self, timestamps):
        seen = {}

        def handler(request):
            seen["body"] = request.read()
            return httpx.Response(200, json={"text": "ok"})

        provider = OpenAICompatibleProvider(
            self.settings(openai_asr_timestamps=timestamps),
            http=mock_http(handler),
        )
        self.assertEqual(provider.transcribe(self.audio_path), ("ok", None, None))
        return seen["body"]

    def test_requests_each_configured_granularity(self):
        body = self.body_for("word, segment")
        self.assertIn(b'name="timestamp_granularities[]"\r\n\r\nword', body)
        self.assertIn(b'name="timestamp_granularities[]"\r\n\r\nsegment', body)
        self.assertIn(b"verbose_json", body)

    def test_none_asks_for_plain_json(self):
        body = self.body_for("none")
        self.assertIn(b'name="response_format"\r\n\r\njson', body)
        self.assertNotIn(b"verbose_json", body)
        self.assertNotIn(b"timestamp_granularities", body)

    def test_empty_value_means_segment(self):
        self.assertIn(b"\r\n\r\nsegment", self.body_for(""))

    def test_unknown_granularity_is_rejected(self):
        for value in ("words", "segment,char", ","):
            with self.assertRaises(ValueError):
                OpenAICompatibleProvider(self.settings(openai_asr_timestamps=value))

    def test_no_auth_header_without_key(self):
        seen = {}

        def handler(request):
            seen["auth"] = request.headers.get("authorization")
            return httpx.Response(200, json={"text": "ok"})

        provider = OpenAICompatibleProvider(
            self.settings(openai_asr_api_key=None),
            http=mock_http(handler),
        )
        provider.transcribe(self.audio_path)
        self.assertIsNone(seen["auth"])

    def test_plain_text_response_has_no_timestamps(self):
        provider = OpenAICompatibleProvider(
            self.settings(),
            http=mock_http(lambda request: httpx.Response(200, text="just text\n")),
        )
        self.assertEqual(
            provider.transcribe(self.audio_path),
            ("just text", None, None),
        )

    def test_http_errors_are_raised(self):
        provider = OpenAICompatibleProvider(
            self.settings(),
            http=mock_http(lambda request: httpx.Response(413, text="too large")),
        )
        with self.assertRaises(httpx.HTTPStatusError):
            provider.transcribe(self.audio_path)

    def test_health_check_falls_back_to_models_endpoint(self):
        def handler(request):
            return httpx.Response(200 if request.url.path == "/v1/models" else 404)

        provider = OpenAICompatibleProvider(self.settings(), http=mock_http(handler))
        self.assertTrue(provider.health_check())
        provider = OpenAICompatibleProvider(
            self.settings(),
            http=mock_http(lambda request: httpx.Response(503)),
        )
        self.assertFalse(provider.health_check())


class WhisperASRProviderTests(AudioFileMixin, TestCase):
    def test_posts_to_asr_with_word_timestamps(self):
        seen = {}

        def handler(request):
            seen["url"] = request.url
            return httpx.Response(
                200,
                content=json.dumps(
                    {
                        "text": "Hi there",
                        "segments": [
                            {
                                "text": "Hi there",
                                "start": 0,
                                "end": 1,
                                "words": [
                                    {"word": "Hi", "start": 0, "end": 0.3},
                                    {"word": "there", "start": 0.4, "end": 1},
                                ],
                            },
                        ],
                    },
                ),
            )

        settings = make_settings(
            asr_provider=ASRProvider.WHISPER_ASR,
            whisper_asr_url="http://whisper:9000",
        )
        provider = WhisperASRProvider(settings, http=mock_http(handler))
        text, words, segments = provider.transcribe(self.audio_path, "fr")

        self.assertEqual(seen["url"].path, "/asr")
        self.assertEqual(seen["url"].params["word_timestamps"], "true")
        self.assertEqual(seen["url"].params["language"], "fr")
        self.assertEqual(text, "Hi there")
        self.assertEqual(len(words), 2)
        self.assertEqual(len(segments), 1)
