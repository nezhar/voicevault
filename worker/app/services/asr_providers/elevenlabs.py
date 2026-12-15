import os
from typing import Any

import httpx
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Transcription,
    TranscriptionProvider,
    Word,
    normalize_word,
)


class ElevenLabsProvider(TranscriptionProvider):
    """ElevenLabs Scribe via POST /v1/speech-to-text."""

    name = "elevenlabs"
    default_model = "scribe_v3"
    # The API accepts files under 5 GB and up to 15 hours of audio
    default_max_upload_bytes = 5_000_000_000
    default_max_duration_seconds = 15 * 3600

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        super().__init__(settings)
        if not settings.elevenlabs_api_key:
            raise ValueError(
                "ELEVENLABS_API_KEY is required for ElevenLabs ASR service",
            )
        self.api_key = settings.elevenlabs_api_key
        self.base_url = settings.elevenlabs_api_url.rstrip("/")
        self.http = http or httpx.Client()

    @property
    def headers(self) -> dict[str, str]:
        return {"xi-api-key": self.api_key}

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        url = f"{self.base_url}/v1/speech-to-text"
        logger.info(
            f"Entry {log_id}: Sending file to ElevenLabs ({self.model}) - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        data = {
            "model_id": self.model,
            "timestamps_granularity": "word",
            # Keep (laughter), (music) etc. out of the transcript text
            "tag_audio_events": "false",
        }
        if language:
            # Without language_code the language is detected automatically
            data["language_code"] = language
        try:
            with open(file_path, "rb") as audio_file:
                files = {
                    "file": (os.path.basename(file_path), audio_file, "audio/mpeg"),
                }
                response = self.http.post(
                    url,
                    data=data,
                    files=files,
                    headers=self.headers,
                    timeout=900.0,
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(
                f"ElevenLabs ASR HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"ElevenLabs ASR request error: {str(e)}")
            raise

        return parse_elevenlabs_json(response.json())

    def health_check(self) -> bool:
        try:
            response = self.http.get(
                f"{self.base_url}/v1/models",
                headers=self.headers,
                timeout=10.0,
            )
        except Exception as e:
            logger.error(f"ElevenLabs API not reachable: {str(e)}")
            return False
        if response.status_code != 200:
            logger.error(f"ElevenLabs API returned status {response.status_code}")
            return False
        return True


def parse_elevenlabs_json(payload: dict[str, Any]) -> Transcription:
    """Parse a speech-to-text response: text plus word timestamps.

    The words list also holds "spacing" tokens (the whitespace between words)
    and "audio_event" tokens; only real words are kept. Scribe returns no
    segments, so subtitles are grouped from the words.
    """
    text = (payload.get("text") or "").strip() or None
    words: list[Word] = []
    for raw in payload.get("words") or []:
        if raw.get("type", "word") != "word":
            continue
        word = normalize_word(raw)
        if word is not None:
            words.append(word)
    return text, (words or None), None
