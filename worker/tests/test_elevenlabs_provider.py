import os
import sys
import tempfile
from pathlib import Path
from unittest import TestCase

import httpx
from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import ASRProvider, Settings
from app.services.asr_providers import create_provider
from app.services.asr_providers.elevenlabs import (
    ElevenLabsProvider,
    parse_elevenlabs_json,
)

logger.remove()

SCRIBE_RESPONSE = {
    "language_code": "en",
    "language_probability": 0.98,
    "text": "With a soft voice.",
    "words": [
        {"text": "With", "start": 0.119, "end": 0.259, "type": "word", "logprob": -0.1},
        {"text": " ", "start": 0.239, "end": 0.299, "type": "spacing", "logprob": 0},
        {"text": "a", "start": 0.279, "end": 0.359, "type": "word", "logprob": -0.1},
        {"text": " ", "start": 0.339, "end": 0.499, "type": "spacing", "logprob": 0},
        {
            "text": "(laughs)",
            "start": 0.5,
            "end": 0.9,
            "type": "audio_event",
            "logprob": 0,
        },
        {"text": "soft", "start": 0.9, "end": 1.0394, "type": "word", "logprob": -0.1},
        {"text": " ", "start": 1.019, "end": 1.2, "type": "spacing", "logprob": 0},
        {"text": "voice.", "start": 1.18, "end": 1.6, "type": "word", "logprob": -0.2},
    ],
}


def make_settings(**overrides):
    values = {
        "asr_provider": ASRProvider.ELEVENLABS,
        "elevenlabs_api_key": "el-test",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class ElevenLabsProviderTests(TestCase):
    def setUp(self):
        handle, self.audio_path = tempfile.mkstemp(suffix=".mp3")
        os.write(handle, b"ID3fake-mp3-bytes")
        os.close(handle)
        self.requests = []

    def tearDown(self):
        os.unlink(self.audio_path)

    def provider(self, response=None, **overrides):
        def handler(request):
            request.read()
            self.requests.append(request)
            if response is not None:
                return response
            return httpx.Response(200, json=SCRIBE_RESPONSE)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        return ElevenLabsProvider(make_settings(**overrides), http=http)

    def form(self):
        return self.requests[-1].content

    def test_requires_an_api_key(self):
        with self.assertRaises(ValueError):
            create_provider(make_settings(elevenlabs_api_key=None))

    def test_registered(self):
        self.assertIsInstance(create_provider(make_settings()), ElevenLabsProvider)

    def test_defaults(self):
        provider = self.provider()
        self.assertEqual(provider.model, "scribe_v3")
        self.assertEqual(provider.max_upload_bytes, 5_000_000_000)

    def test_transcribe_with_language(self):
        text, words, segments = self.provider().transcribe(self.audio_path, "de")

        request = self.requests[-1]
        self.assertEqual(
            str(request.url),
            "https://api.elevenlabs.io/v1/speech-to-text",
        )
        self.assertEqual(request.headers["xi-api-key"], "el-test")
        body = self.form()
        self.assertIn(b'name="model_id"\r\n\r\nscribe_v3', body)
        self.assertIn(b'name="timestamps_granularity"\r\n\r\nword', body)
        self.assertIn(b'name="tag_audio_events"\r\n\r\nfalse', body)
        self.assertIn(b'name="language_code"\r\n\r\nde', body)
        self.assertIn(b'name="file"; filename="', body)

        self.assertEqual(text, "With a soft voice.")
        self.assertEqual(
            words,
            [
                {"word": "With", "start": 0.119, "end": 0.259},
                {"word": "a", "start": 0.279, "end": 0.359},
                {"word": "soft", "start": 0.9, "end": 1.039},
                {"word": "voice.", "start": 1.18, "end": 1.6},
            ],
        )
        self.assertIsNone(segments)

    def test_detects_language_without_entry_language(self):
        self.provider().transcribe(self.audio_path)
        self.assertNotIn(b'name="language_code"', self.form())

    def test_model_override(self):
        self.provider(asr_model="scribe_v2").transcribe(self.audio_path)
        self.assertIn(b'name="model_id"\r\n\r\nscribe_v2', self.form())

    def test_residency_api_url(self):
        self.provider(
            elevenlabs_api_url="https://api.eu.residency.elevenlabs.io/",
        ).transcribe(self.audio_path)
        self.assertEqual(
            str(self.requests[-1].url),
            "https://api.eu.residency.elevenlabs.io/v1/speech-to-text",
        )

    def test_http_errors_are_raised(self):
        provider = self.provider(
            response=httpx.Response(422, json={"detail": "invalid model_id"}),
        )
        with self.assertRaises(httpx.HTTPStatusError):
            provider.transcribe(self.audio_path)

    def test_health_check(self):
        self.assertTrue(self.provider().health_check())
        self.assertEqual(self.requests[-1].url.path, "/v1/models")
        self.assertEqual(self.requests[-1].headers["xi-api-key"], "el-test")
        self.assertFalse(self.provider(response=httpx.Response(401)).health_check())


class ParseElevenLabsJsonTests(TestCase):
    def test_empty_result(self):
        self.assertEqual(
            parse_elevenlabs_json({"text": "", "words": []}),
            (None, None, None),
        )

    def test_words_without_timestamps_are_skipped(self):
        text, words, _ = parse_elevenlabs_json(
            {"text": "hi", "words": [{"text": "hi", "type": "word"}]},
        )
        self.assertEqual(text, "hi")
        self.assertIsNone(words)
