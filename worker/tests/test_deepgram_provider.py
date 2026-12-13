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
from app.services.asr_providers.deepgram import DeepgramProvider, parse_deepgram_json

logger.remove()

AUDIO_BYTES = b"ID3fake-mp3-bytes"

LISTEN_RESPONSE = {
    "metadata": {"duration": 2.1, "channels": 1},
    "results": {
        "channels": [
            {
                "detected_language": "en",
                "alternatives": [
                    {
                        "transcript": "Hello there. How are you?",
                        "confidence": 0.99,
                        "words": [
                            {
                                "word": "hello",
                                "start": 0.08,
                                "end": 0.4,
                                "confidence": 0.99,
                                "punctuated_word": "Hello",
                            },
                            {
                                "word": "there",
                                "start": 0.4,
                                "end": 0.72,
                                "confidence": 0.98,
                                "punctuated_word": "there.",
                            },
                            {
                                "word": "how",
                                "start": 1.0,
                                "end": 1.2,
                                "confidence": 0.97,
                                "punctuated_word": "How",
                            },
                        ],
                        "paragraphs": {
                            "transcript": "\nHello there. How are you?",
                            "paragraphs": [
                                {
                                    "sentences": [
                                        {
                                            "text": "Hello there.",
                                            "start": 0.08,
                                            "end": 0.72,
                                        },
                                        {
                                            "text": "How are you?",
                                            "start": 1.0,
                                            "end": 2.0004,
                                        },
                                    ],
                                    "num_words": 5,
                                    "start": 0.08,
                                    "end": 2.0,
                                },
                            ],
                        },
                    },
                ],
            },
        ],
    },
}


def make_settings(**overrides):
    values = {"asr_provider": ASRProvider.DEEPGRAM, "deepgram_api_key": "dg-test"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


class DeepgramProviderTests(TestCase):
    def setUp(self):
        handle, self.audio_path = tempfile.mkstemp(suffix=".mp3")
        os.write(handle, AUDIO_BYTES)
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
            return httpx.Response(200, json=LISTEN_RESPONSE)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        return DeepgramProvider(make_settings(**overrides), http=http)

    def params(self):
        return dict(self.requests[-1].url.params)

    def test_requires_an_api_key(self):
        with self.assertRaises(ValueError):
            create_provider(make_settings(deepgram_api_key=None))

    def test_registered(self):
        self.assertIsInstance(create_provider(make_settings()), DeepgramProvider)

    def test_defaults(self):
        provider = self.provider()
        self.assertEqual(provider.model, "nova-3")
        self.assertEqual(provider.max_upload_bytes, 2_000_000_000)

    def test_sends_raw_audio_with_language(self):
        text, words, segments = self.provider().transcribe(self.audio_path, "de")

        request = self.requests[-1]
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.url.path, "/v1/listen")
        self.assertEqual(request.url.host, "api.deepgram.com")
        self.assertEqual(request.headers["authorization"], "Token dg-test")
        self.assertEqual(request.headers["content-type"], "audio/mpeg")
        self.assertEqual(request.content, AUDIO_BYTES)
        self.assertEqual(
            self.params(),
            {
                "model": "nova-3",
                "smart_format": "true",
                "paragraphs": "true",
                "language": "de",
            },
        )

        self.assertEqual(text, "Hello there. How are you?")
        self.assertEqual(words[0], {"word": "Hello", "start": 0.08, "end": 0.4})
        self.assertEqual(words[1]["word"], "there.")
        self.assertEqual(
            segments,
            [
                {"text": "Hello there.", "start": 0.08, "end": 0.72},
                {"text": "How are you?", "start": 1.0, "end": 2.0},
            ],
        )

    def test_detects_language_without_entry_language(self):
        self.provider().transcribe(self.audio_path)
        params = self.params()
        self.assertEqual(params["detect_language"], "true")
        self.assertNotIn("language", params)

    def test_model_override(self):
        self.provider(asr_model="nova-2").transcribe(self.audio_path)
        self.assertEqual(self.params()["model"], "nova-2")

    def test_mip_opt_out(self):
        self.provider().transcribe(self.audio_path)
        self.assertNotIn("mip_opt_out", self.params())
        self.provider(deepgram_mip_opt_out=True).transcribe(self.audio_path)
        self.assertEqual(self.params()["mip_opt_out"], "true")

    def test_regional_api_url(self):
        self.provider(deepgram_api_url="https://api.eu.deepgram.com/").transcribe(
            self.audio_path,
        )
        self.assertEqual(
            str(self.requests[-1].url).split("?")[0],
            "https://api.eu.deepgram.com/v1/listen",
        )

    def test_http_errors_are_raised(self):
        provider = self.provider(
            response=httpx.Response(400, json={"err_code": "Bad Request"}),
        )
        with self.assertRaises(httpx.HTTPStatusError):
            provider.transcribe(self.audio_path)

    def test_health_check(self):
        self.assertTrue(self.provider().health_check())
        self.assertEqual(self.requests[-1].url.path, "/v1/auth/token")
        self.assertEqual(self.requests[-1].headers["authorization"], "Token dg-test")
        self.assertFalse(self.provider(response=httpx.Response(401)).health_check())


class ParseDeepgramJsonTests(TestCase):
    def test_utterances_when_paragraphs_are_missing(self):
        payload = {
            "results": {
                "channels": [
                    {
                        "alternatives": [
                            {
                                "transcript": "hi there",
                                "words": [{"word": "hi", "start": 0, "end": 0.2}],
                            },
                        ],
                    },
                ],
                "utterances": [
                    {"transcript": "hi there", "start": 0.0, "end": 0.6},
                ],
            },
        }
        text, words, segments = parse_deepgram_json(payload)
        self.assertEqual(text, "hi there")
        self.assertEqual(words, [{"word": "hi", "start": 0.0, "end": 0.2}])
        self.assertEqual(segments, [{"text": "hi there", "start": 0.0, "end": 0.6}])

    def test_empty_result(self):
        self.assertEqual(
            parse_deepgram_json(
                {"results": {"channels": [{"alternatives": [{"transcript": ""}]}]}},
            ),
            (None, None, None),
        )
        self.assertEqual(parse_deepgram_json({}), (None, None, None))
