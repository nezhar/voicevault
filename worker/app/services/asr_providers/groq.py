import os
from typing import Any

from groq import Groq
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Transcription,
    TranscriptionProvider,
    normalize_segment,
    normalize_word,
)


def _as_dict(item: Any) -> dict[str, Any] | None:
    if hasattr(item, "model_dump"):
        return item.model_dump()
    if hasattr(item, "dict"):
        return item.dict()
    return item if isinstance(item, dict) else None


class GroqProvider(TranscriptionProvider):
    """Groq's hosted Whisper models."""

    name = "groq"
    default_model = "whisper-large-v3-turbo"

    def __init__(self, settings: Settings, client: Groq | None = None):
        super().__init__(settings)
        if client is None:
            if not settings.groq_api_key:
                raise ValueError("GROQ_API_KEY is required for Groq ASR service")
            client = Groq(api_key=settings.groq_api_key)
        self.client = client

    @property
    def default_max_upload_bytes(self) -> int:
        # MAX_FILE_SIZE predates ASR_MAX_FILE_SIZE and only ever applied to Groq
        return self.settings.max_file_size

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        logger.info(
            f"Entry {log_id}: Sending file to Groq - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        try:
            with open(file_path, "rb") as audio_file:
                # Groq detects the format from the filename
                kwargs: dict[str, Any] = {
                    "file": (f"audio_{log_id}.mp3", audio_file, "audio/mpeg"),
                    "model": self.model,
                    "response_format": "verbose_json",
                    "timestamp_granularities": ["word", "segment"],
                    "temperature": 0.0,
                }
                if language:
                    kwargs["language"] = language
                transcription = self.client.audio.transcriptions.create(**kwargs)
        except Exception as e:
            logger.error(f"Groq API error: {str(e)}")
            raise

        text: str | None = None
        raw_words: list[Any] = []
        raw_segments: list[Any] = []
        if hasattr(transcription, "text"):
            text = transcription.text.strip() if transcription.text else None
            raw_words = list(getattr(transcription, "words", None) or [])
            raw_segments = list(getattr(transcription, "segments", None) or [])
        elif isinstance(transcription, dict):
            text = (transcription.get("text") or "").strip() or None
            raw_words = list(transcription.get("words") or [])
            raw_segments = list(transcription.get("segments") or [])
        elif isinstance(transcription, str):
            text = transcription.strip() or None

        words = [
            word
            for word in (normalize_word(d) for d in map(_as_dict, raw_words) if d)
            if word is not None
        ]
        segments = [
            segment
            for segment in (
                normalize_segment(d) for d in map(_as_dict, raw_segments) if d
            )
            if segment is not None
        ]
        return text, (words or None), (segments or None)

    def health_check(self) -> bool:
        healthy = self.client is not None
        if not healthy:
            logger.error("Groq API client is not properly initialized")
        return healthy
