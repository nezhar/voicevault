import json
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
from app.services.asr_providers.assemblyai import (
    AssemblyAIError,
    AssemblyAIProvider,
    parse_assemblyai_json,
)

logger.remove()

AUDIO_BYTES = b"ID3fake-mp3-bytes"
UPLOAD_URL = "https://cdn.assemblyai.com/upload/abc"

COMPLETED = {
    "id": "tr-1",
    "status": "completed",
    "text": "Hello there. How are you?",
    "language_code": "en",
    "words": [
        {"text": "Hello", "start": 80, "end": 400, "confidence": 0.99},
        {"text": "there.", "start": 400, "end": 720, "confidence": 0.98},
        {"text": "How", "start": 1000, "end": 1200, "confidence": 0.97},
    ],
}

SENTENCES = {
    "id": "tr-1",
    "sentences": [
        {"text": "Hello there.", "start": 80, "end": 720, "words": []},
        {"text": "How are you?", "start": 1000, "end": 2000, "words": []},
    ],
}


def make_settings(**overrides):
    values = {
        "asr_provider": ASRProvider.ASSEMBLYAI,
        "assemblyai_api_key": "aai-test",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class FakeAssemblyAI:
    """Serves the upload, transcript, polling, sentences and delete endpoints."""

    def __init__(self, statuses=("queued", "processing", "completed"), error=None):
        self.statuses = list(statuses)
        self.error = error
        self.requests = []

    def __call__(self, request):
        request.read()
        self.requests.append(request)
        path, method = request.url.path, request.method
        if method == "POST" and path == "/v2/upload":
            return httpx.Response(200, json={"upload_url": UPLOAD_URL})
        if method == "POST" and path == "/v2/transcript":
            return httpx.Response(200, json={"id": "tr-1", "status": "queued"})
        if method == "GET" and path == "/v2/transcript/tr-1":
            status = (
                self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            )
            if status == "completed":
                return httpx.Response(200, json=COMPLETED)
            return httpx.Response(
                200,
                json={"id": "tr-1", "status": status, "error": self.error},
            )
        if method == "GET" and path == "/v2/transcript/tr-1/sentences":
            return httpx.Response(200, json=SENTENCES)
        if method == "DELETE" and path == "/v2/transcript/tr-1":
            return httpx.Response(200, json={"id": "tr-1", "status": "completed"})
        if method == "GET" and path == "/v2/transcript":
            return httpx.Response(200, json={"transcripts": []})
        return httpx.Response(404)

    def calls(self):
        return [(r.method, r.url.path) for r in self.requests]

    def job_body(self):
        for request in self.requests:
            if request.method == "POST" and request.url.path == "/v2/transcript":
                return json.loads(request.content)
        return None


class AssemblyAIProviderTests(TestCase):
    def setUp(self):
        handle, self.audio_path = tempfile.mkstemp(suffix=".mp3")
        os.write(handle, AUDIO_BYTES)
        os.close(handle)
        self.sleeps = []

    def tearDown(self):
        os.unlink(self.audio_path)

    def provider(self, api=None, clock=None, **overrides):
        self.api = api or FakeAssemblyAI()
        http = httpx.Client(transport=httpx.MockTransport(self.api))
        return AssemblyAIProvider(
            make_settings(**overrides),
            http=http,
            sleep=self.sleeps.append,
            clock=clock or (lambda: 0.0),
        )

    def test_requires_an_api_key(self):
        with self.assertRaises(ValueError):
            create_provider(make_settings(assemblyai_api_key=None))

    def test_registered(self):
        self.assertIsInstance(create_provider(make_settings()), AssemblyAIProvider)

    def test_defaults(self):
        provider = self.provider()
        self.assertEqual(provider.model, "assemblyai-stt-3-7,universal-2")
        self.assertEqual(provider.speech_models, ["assemblyai-stt-3-7", "universal-2"])
        self.assertEqual(provider.max_upload_bytes, 2_200_000_000)

    def test_upload_job_poll_and_delete(self):
        text, words, segments = self.provider().transcribe(self.audio_path, "de")

        self.assertEqual(
            self.api.calls(),
            [
                ("POST", "/v2/upload"),
                ("POST", "/v2/transcript"),
                ("GET", "/v2/transcript/tr-1"),
                ("GET", "/v2/transcript/tr-1"),
                ("GET", "/v2/transcript/tr-1"),
                ("GET", "/v2/transcript/tr-1/sentences"),
                ("DELETE", "/v2/transcript/tr-1"),
            ],
        )
        upload = self.api.requests[0]
        self.assertEqual(upload.content, AUDIO_BYTES)
        self.assertEqual(upload.headers["authorization"], "aai-test")
        self.assertEqual(upload.url.host, "api.assemblyai.com")
        self.assertEqual(
            self.api.job_body(),
            {
                "audio_url": UPLOAD_URL,
                "speech_models": ["assemblyai-stt-3-7", "universal-2"],
                "language_code": "de",
            },
        )
        self.assertEqual(self.sleeps, [3.0, 3.0])

        self.assertEqual(text, "Hello there. How are you?")
        self.assertEqual(words[0], {"word": "Hello", "start": 0.08, "end": 0.4})
        self.assertEqual(
            segments,
            [
                {"text": "Hello there.", "start": 0.08, "end": 0.72},
                {"text": "How are you?", "start": 1.0, "end": 2.0},
            ],
        )

    def test_detects_language_without_entry_language(self):
        self.provider().transcribe(self.audio_path)
        body = self.api.job_body()
        self.assertIs(body["language_detection"], True)
        self.assertNotIn("language_code", body)

    def test_single_model_override(self):
        self.provider(asr_model="universal-2").transcribe(self.audio_path)
        self.assertEqual(self.api.job_body()["speech_models"], ["universal-2"])

    def test_keeps_transcript_when_deletion_is_off(self):
        self.provider(assemblyai_delete_transcripts=False).transcribe(self.audio_path)
        self.assertNotIn("DELETE", [method for method, _ in self.api.calls()])

    def test_failed_job_reports_the_error(self):
        api = FakeAssemblyAI(
            statuses=("error",),
            error="Transcoding failed. File does not appear to contain audio.",
        )
        provider = self.provider(api=api)
        with self.assertRaises(AssemblyAIError) as raised:
            provider.transcribe(self.audio_path)
        self.assertIn("does not appear to contain audio", str(raised.exception))
        # The failed transcript is deleted as well
        self.assertEqual(api.calls()[-1], ("DELETE", "/v2/transcript/tr-1"))

    def test_polling_times_out(self):
        ticks = iter([0.0, 1000.0, 3601.0])
        provider = self.provider(
            api=FakeAssemblyAI(statuses=("processing",)),
            clock=lambda: next(ticks),
        )
        with self.assertRaises(TimeoutError):
            provider.transcribe(self.audio_path)
        self.assertEqual(self.sleeps, [3.0])

    def test_delete_failure_does_not_fail_the_transcription(self):
        api = FakeAssemblyAI()

        def handler(request):
            if request.method == "DELETE":
                api.requests.append(request)
                return httpx.Response(500)
            return api(request)

        http = httpx.Client(transport=httpx.MockTransport(handler))
        provider = AssemblyAIProvider(
            make_settings(),
            http=http,
            sleep=lambda seconds: None,
        )
        text, _, _ = provider.transcribe(self.audio_path)
        self.assertEqual(text, "Hello there. How are you?")

    def test_eu_api_url(self):
        self.provider(assemblyai_api_url="https://api.eu.assemblyai.com/").transcribe(
            self.audio_path,
        )
        self.assertEqual(
            {request.url.host for request in self.api.requests},
            {"api.eu.assemblyai.com"},
        )

    def test_upload_errors_are_raised(self):
        def handler(request):
            return httpx.Response(401, json={"error": "Invalid API key"})

        provider = AssemblyAIProvider(
            make_settings(),
            http=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        with self.assertRaises(httpx.HTTPStatusError):
            provider.transcribe(self.audio_path)

    def test_health_check(self):
        provider = self.provider()
        self.assertTrue(provider.health_check())
        request = self.api.requests[-1]
        self.assertEqual(request.url.path, "/v2/transcript")
        self.assertEqual(request.url.params["limit"], "1")

        def unauthorized(request):
            return httpx.Response(401)

        provider = AssemblyAIProvider(
            make_settings(),
            http=httpx.Client(transport=httpx.MockTransport(unauthorized)),
        )
        self.assertFalse(provider.health_check())


class ParseAssemblyAIJsonTests(TestCase):
    def test_without_sentences(self):
        self.assertEqual(
            parse_assemblyai_json(COMPLETED)[2],
            None,
        )

    def test_empty_transcript(self):
        self.assertEqual(
            parse_assemblyai_json({"status": "completed", "text": None, "words": []}),
            (None, None, None),
        )
