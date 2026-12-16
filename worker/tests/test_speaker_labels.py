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
from app.services.asr_providers.base import (
    label_speakers,
    normalize_segment,
    normalize_word,
    strip_speakers,
)
from app.services.asr_providers.groq import GroqProvider
from app.services.asr_providers.openai_compatible import OpenAICompatibleProvider
from app.services.asr_providers.whisper_asr import WhisperASRProvider
from app.services.asr_service import ASRService

# Keep test output readable; providers log every request
logger.remove()

# whisper-asr-webservice with ASR_ENGINE=whisperx, HF_TOKEN and diarize=true
DIARIZED = {
    "text": "Hello there. Hi.",
    "language": "en",
    "segments": [
        {
            "text": " Hello there.",
            "start": 0.0,
            "end": 1.2,
            "speaker": "SPEAKER_01",
            "words": [
                {"word": "Hello", "start": 0.0, "end": 0.5, "speaker": "SPEAKER_01"},
                {"word": "there.", "start": 0.6, "end": 1.2, "speaker": "SPEAKER_01"},
            ],
        },
        {
            "text": " Hi.",
            "start": 1.5,
            "end": 2.0,
            "speaker": "SPEAKER_00",
            "words": [
                {"word": "Hi.", "start": 1.5, "end": 2.0, "speaker": "SPEAKER_00"},
            ],
        },
    ],
}

# The same audio from a server that ignores diarize=true
PLAIN = {
    "text": "Hello there. Hi.",
    "language": "en",
    "segments": [
        {
            "text": " Hello there.",
            "start": 0.0,
            "end": 1.2,
            "words": [
                {"word": "Hello", "start": 0.0, "end": 0.5},
                {"word": "there.", "start": 0.6, "end": 1.2},
            ],
        },
        {
            "text": " Hi.",
            "start": 1.5,
            "end": 2.0,
            "words": [{"word": "Hi.", "start": 1.5, "end": 2.0}],
        },
    ],
}

PLAIN_WORDS = [
    {"word": "Hello", "start": 0.0, "end": 0.5},
    {"word": "there.", "start": 0.6, "end": 1.2},
    {"word": "Hi.", "start": 1.5, "end": 2.0},
]
PLAIN_SEGMENTS = [
    {"text": "Hello there.", "start": 0.0, "end": 1.2},
    {"text": "Hi.", "start": 1.5, "end": 2.0},
]


def make_settings(**overrides):
    values = {
        "asr_provider": ASRProvider.WHISPER_ASR,
        "whisper_asr_url": "http://whisper:9000",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def capture_logs(test):
    messages = []
    handler_id = logger.add(
        lambda message: messages.append(message.record["message"]),
        level="INFO",
    )
    test.addCleanup(logger.remove, handler_id)
    return messages


def audio_file(test):
    handle, path = tempfile.mkstemp(suffix=".mp3")
    os.write(handle, b"ID3fake-mp3-bytes")
    os.close(handle)
    test.addCleanup(os.unlink, path)
    return path


class WhisperServer:
    """Mock whisper-asr-webservice that answers every request with one payload."""

    def __init__(self, payload, engine="whisperx"):
        self.payload = payload
        self.engine = engine
        self.requests = []

    def provider(self, **settings):
        http = httpx.Client(transport=httpx.MockTransport(self.handle))
        return WhisperASRProvider(make_settings(**settings), http=http)

    def handle(self, request):
        self.requests.append(request)
        return httpx.Response(
            200,
            content=json.dumps(self.payload),
            headers={"Asr-Engine": self.engine},
        )


class SettingTests(TestCase):
    def test_off_by_default(self):
        self.assertFalse(Settings(_env_file=None).asr_diarize)

    def test_read_from_the_environment(self):
        with patch.dict(os.environ, {"ASR_DIARIZE": "true"}):
            self.assertTrue(Settings(_env_file=None).asr_diarize)
        with patch.dict(os.environ, {"ASR_DIARIZE": "false"}):
            self.assertFalse(Settings(_env_file=None).asr_diarize)


class NormalizationTests(TestCase):
    def test_speaker_is_kept_as_a_string(self):
        self.assertEqual(
            normalize_word({"word": "hi", "start": 0, "end": 1, "speaker": 0}),
            {"word": "hi", "start": 0.0, "end": 1.0, "speaker": "0"},
        )
        self.assertEqual(
            normalize_segment({"text": "hi", "start": 0, "end": 1, "speaker": " A "}),
            {"text": "hi", "start": 0.0, "end": 1.0, "speaker": "A"},
        )

    def test_missing_null_or_blank_speaker_leaves_no_key(self):
        for raw in ({}, {"speaker": None}, {"speaker": "  "}):
            word = normalize_word({"word": "hi", "start": 0, "end": 1, **raw})
            segment = normalize_segment({"text": "hi", "start": 0, "end": 1, **raw})
            self.assertEqual(word, {"word": "hi", "start": 0.0, "end": 1.0})
            self.assertEqual(segment, {"text": "hi", "start": 0.0, "end": 1.0})


class LabelTests(TestCase):
    def test_each_provider_style_becomes_s1(self):
        for raw in ("SPEAKER_00", "0", "speaker_0", "A"):
            words, segments = label_speakers(
                [{"word": "hi", "start": 0.0, "end": 1.0, "speaker": raw}],
                None,
            )
            self.assertEqual(words[0]["speaker"], "S1")
            self.assertIsNone(segments)

    def test_numbered_in_order_of_first_appearance(self):
        words = [
            {"word": "b", "start": 2.0, "end": 3.0, "speaker": "SPEAKER_00"},
            {"word": "a", "start": 0.0, "end": 1.0, "speaker": "SPEAKER_02"},
            {"word": "c", "start": 4.0, "end": 5.0, "speaker": "SPEAKER_02"},
            {"word": "d", "start": 6.0, "end": 7.0, "speaker": "SPEAKER_01"},
        ]
        labelled, _ = label_speakers(words, None)
        self.assertEqual(
            [word["speaker"] for word in labelled],
            ["S2", "S1", "S1", "S3"],
        )

    def test_words_and_segments_share_the_mapping(self):
        # B speaks first in the segments, A has the earliest word
        words = [{"word": "x", "start": 0.5, "end": 0.9, "speaker": "A"}]
        segments = [
            {"text": "y", "start": 0.0, "end": 0.4, "speaker": "B"},
            {"text": "x", "start": 0.5, "end": 0.9, "speaker": "A"},
        ]
        words, segments = label_speakers(words, segments)
        self.assertEqual(words[0]["speaker"], "S2")
        self.assertEqual([s["speaker"] for s in segments], ["S1", "S2"])

    def test_entries_without_a_speaker_are_unchanged(self):
        word = {"word": "um", "start": 0.0, "end": 0.1}
        words, segments = label_speakers(
            [word, {"word": "hi", "start": 0.2, "end": 0.5, "speaker": "7"}],
            [],
        )
        self.assertEqual(words[0], word)
        self.assertEqual(words[1]["speaker"], "S1")
        self.assertEqual(segments, [])

    def test_strip_speakers(self):
        self.assertIsNone(strip_speakers(None))
        self.assertEqual(
            strip_speakers([{"word": "hi", "start": 0.0, "end": 1.0, "speaker": "S1"}]),
            [{"word": "hi", "start": 0.0, "end": 1.0}],
        )


class WhisperASRDiarizationTests(TestCase):
    def setUp(self):
        self.audio_path = audio_file(self)

    def test_requests_and_labels_speakers(self):
        server = WhisperServer(DIARIZED)
        service = ASRService(provider=server.provider(asr_diarize=True))
        text, words, segments = service._transcribe_sync(self.audio_path, "e", "en")

        self.assertEqual(server.requests[0].url.params["diarize"], "true")
        self.assertEqual(text, "Hello there. Hi.")
        self.assertEqual(
            words,
            [
                {"word": "Hello", "start": 0.0, "end": 0.5, "speaker": "S1"},
                {"word": "there.", "start": 0.6, "end": 1.2, "speaker": "S1"},
                {"word": "Hi.", "start": 1.5, "end": 2.0, "speaker": "S2"},
            ],
        )
        self.assertEqual(
            segments,
            [
                {"text": "Hello there.", "start": 0.0, "end": 1.2, "speaker": "S1"},
                {"text": "Hi.", "start": 1.5, "end": 2.0, "speaker": "S2"},
            ],
        )

    def test_plain_answer_is_stored_without_speakers_and_warned_once(self):
        logs = capture_logs(self)
        server = WhisperServer(PLAIN, engine="faster_whisper")
        service = ASRService(provider=server.provider(asr_diarize=True))

        for _ in range(2):
            _, words, segments = service._transcribe_sync(self.audio_path, "e")
            self.assertEqual(words, PLAIN_WORDS)
            self.assertEqual(segments, PLAIN_SEGMENTS)

        warnings = [m for m in logs if "returned no speaker labels" in m]
        self.assertEqual(len(warnings), 1)
        self.assertIn("faster_whisper", warnings[0])
        self.assertIn("HF_TOKEN", warnings[0])

    def test_setting_off_changes_nothing(self):
        for payload in (PLAIN, DIARIZED):
            server = WhisperServer(payload)
            service = ASRService(provider=server.provider())
            _, words, segments = service._transcribe_sync(self.audio_path, "e")

            self.assertNotIn("diarize", server.requests[0].url.params)
            self.assertEqual(words, PLAIN_WORDS)
            self.assertEqual(segments, PLAIN_SEGMENTS)


class UnsupportedProviderTests(TestCase):
    def test_groq_ignores_the_setting_and_says_so(self):
        logs = capture_logs(self)
        provider = GroqProvider(
            Settings(_env_file=None, groq_api_key="key", asr_diarize=True),
            client=object(),
        )
        service = ASRService(provider=provider)
        self.assertFalse(service.diarize)
        self.assertTrue(
            any("groq provider does not return speaker labels" in m for m in logs),
        )

    def test_openai_ignores_the_setting_and_drops_speakers(self):
        logs = capture_logs(self)
        seen = {}

        def handler(request):
            seen["body"] = request.read()
            return httpx.Response(
                200,
                json={
                    "text": "Hi",
                    "segments": [
                        {"text": "Hi", "start": 0, "end": 1, "speaker": "A"},
                    ],
                },
            )

        settings = Settings(
            _env_file=None,
            asr_provider=ASRProvider.OPENAI,
            openai_asr_url="https://asr.example",
            asr_diarize=True,
        )
        provider = OpenAICompatibleProvider(
            settings,
            http=httpx.Client(transport=httpx.MockTransport(handler)),
        )
        service = ASRService(provider=provider)
        _, _, segments = service._transcribe_sync(audio_file(self), "e")

        self.assertNotIn(b"diarize", seen["body"])
        self.assertEqual(segments, [{"text": "Hi", "start": 0.0, "end": 1.0}])
        self.assertTrue(
            any("openai provider does not return speaker labels" in m for m in logs),
        )


class ChunkedTranscriptionTests(TestCase):
    def test_merge_drops_speakers_and_logs_once(self):
        logs = capture_logs(self)
        server = WhisperServer(DIARIZED)
        service = ASRService(provider=server.provider(asr_diarize=True))
        chunks = [audio_file(self), audio_file(self)]
        service._audio_chunking_service = SimpleNamespace(
            chunk_audio_file=AsyncMock(return_value=(True, chunks, None)),
            cleanup_chunks=lambda paths: None,
        )

        with (
            patch.object(
                ASRService,
                "_probe_audio_duration",
                AsyncMock(return_value=10.0),
            ),
            patch("app.services.asr_service.asyncio.sleep", AsyncMock()),
        ):
            success, _, words, segments, error = asyncio.run(
                service._transcribe_chunked_file("/tmp/audio.mp3", "e"),
            )

        self.assertTrue(success, error)
        self.assertEqual(len(server.requests), 2)
        self.assertEqual(
            words,
            PLAIN_WORDS
            + [
                {**word, "start": word["start"] + 10, "end": word["end"] + 10}
                for word in PLAIN_WORDS
            ],
        )
        self.assertEqual(len(segments), 4)
        self.assertFalse(any("speaker" in segment for segment in segments))
        dropped = [m for m in logs if "Speaker labels dropped" in m]
        self.assertEqual(len(dropped), 1)
        self.assertIn("2 chunks", dropped[0])
