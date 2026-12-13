import asyncio
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

import httpx
from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import ASRProvider, Settings
from app.services.asr_providers import create_provider
from app.services.asr_providers.cohere import CohereProvider
from app.services.asr_service import ASRService

logger.remove()

VERBOSE_RESPONSE = {
    "duration": 1.2,
    "language": "auto",
    "text": "I speak only one language,",
    "segments": [],
    "words": [
        {"word": "I", "start": 0.32, "end": 0.4},
        {"word": "speak", "start": 0.4, "end": 0.72},
    ],
}


def make_settings(**overrides):
    values = {"asr_provider": ASRProvider.COHERE, "cohere_api_key": "co-test"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


class CohereProviderTests(TestCase):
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
            return httpx.Response(200, json=VERBOSE_RESPONSE)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        return CohereProvider(make_settings(**overrides), http=http)

    def form(self):
        return self.requests[-1].content

    def test_requires_an_api_key(self):
        with self.assertRaises(ValueError):
            create_provider(make_settings(cohere_api_key=None))

    def test_defaults(self):
        provider = self.provider()
        self.assertEqual(provider.model, "cohere-transcribe-2.0")
        self.assertEqual(provider.max_upload_bytes, 25 * 1024 * 1024)

    def test_transcribe_2_requests_word_timestamps(self):
        text, words, segments = self.provider().transcribe(self.audio_path, "de")

        request = self.requests[-1]
        self.assertEqual(
            str(request.url),
            "https://api.cohere.com/v2/audio/transcriptions",
        )
        self.assertEqual(request.headers["authorization"], "Bearer co-test")
        body = self.form()
        self.assertIn(b'name="model"\r\n\r\ncohere-transcribe-2.0', body)
        self.assertIn(b'name="language"\r\n\r\nde', body)
        self.assertIn(b'name="response_format"\r\n\r\nverbose_json', body)
        self.assertIn(b'name="timestamp_granularities[]"\r\n\r\nword', body)
        # Cohere rejects requests whose file part is not the last one
        self.assertGreater(
            body.index(b'name="file"'),
            body.index(b'name="timestamp_granularities[]"'),
        )

        self.assertEqual(text, "I speak only one language,")
        self.assertEqual(words[1], {"word": "speak", "start": 0.4, "end": 0.72})
        self.assertIsNone(segments)

    def test_auto_language_without_entry_language(self):
        self.provider().transcribe(self.audio_path)
        self.assertIn(b'name="language"\r\n\r\nauto', self.form())

    def test_legacy_model_sends_plain_json_request(self):
        provider = self.provider(
            response=httpx.Response(200, json={"text": "Hallo"}),
            asr_model="cohere-transcribe-03-2026",
        )
        self.assertEqual(
            provider.transcribe(self.audio_path, "de"),
            ("Hallo", None, None),
        )
        self.assertNotIn(b"verbose_json", self.form())
        self.assertNotIn(b"timestamp_granularities", self.form())

    def test_legacy_model_without_language_fails_permanently(self):
        provider = self.provider(asr_model="cohere-transcribe-03-2026")
        with self.assertRaises(ValueError) as raised:
            provider.transcribe(self.audio_path)
        self.assertEqual(self.requests, [])
        service = ASRService(
            provider=SimpleNamespace(
                name="cohere",
                max_upload_bytes=None,
                describe=lambda: "cohere",
            ),
        )
        # The real conversion service would connect to S3.
        service._audio_conversion_service = SimpleNamespace(
            is_permanent_error=lambda message: False,
        )
        self.assertTrue(service.is_permanent_error(str(raised.exception)))

    def test_service_rejects_entry_before_download(self):
        service = ASRService(
            provider=self.provider(asr_model="cohere-transcribe-03-2026"),
        )
        # Validation runs first, so no S3 or chunking service is needed
        service._s3_service = SimpleNamespace()
        success, text, words, segments, error = asyncio.run(
            service.transcribe_file("entry/audio.mp3", "entry", None),
        )
        self.assertFalse(success)
        self.assertIn("no automatic language detection", error)
        self.assertEqual(self.requests, [])
        service._audio_conversion_service = SimpleNamespace(
            is_permanent_error=lambda message: False,
        )
        self.assertTrue(service.is_permanent_error(error))

    def test_arabic_model_is_first_generation(self):
        provider = self.provider(
            response=httpx.Response(200, json={"text": "مرحبا"}),
            asr_model="cohere-transcribe-arabic-07-2026",
        )
        with self.assertRaises(ValueError):
            provider.transcribe(self.audio_path)
        self.assertEqual(provider.transcribe(self.audio_path, "ar")[0], "مرحبا")
        self.assertIn(b'name="language"\r\n\r\nar', self.form())
        self.assertNotIn(b"verbose_json", self.form())

    def test_custom_api_url(self):
        self.provider(cohere_api_url="https://vault.example/").transcribe(
            self.audio_path,
        )
        self.assertEqual(
            str(self.requests[-1].url),
            "https://vault.example/v2/audio/transcriptions",
        )

    def test_http_errors_are_raised(self):
        provider = self.provider(
            response=httpx.Response(429, json={"message": "slow down"}),
        )
        with self.assertRaises(httpx.HTTPStatusError):
            provider.transcribe(self.audio_path)

    def test_health_check(self):
        self.assertTrue(self.provider().health_check())
        self.assertEqual(self.requests[-1].url.path, "/v1/models")
        self.assertFalse(self.provider(response=httpx.Response(401)).health_check())
