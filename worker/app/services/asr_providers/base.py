"""Common interface and helpers for ASR providers.

A provider turns one audio file into text plus optional word and segment
timestamps. Everything around that (downloading from S3, chunking files that
exceed the provider's upload limit, shifting chunk timestamps) lives in
ASRService, so a provider only has to talk to its API.
"""

from abc import ABC, abstractmethod
from typing import Any

from app.core.config import Settings

Word = dict[str, Any]
Segment = dict[str, Any]
# (text, words, segments). words are {"word", "start", "end"} and segments
# {"text", "start", "end"}, in seconds with millisecond precision. Either list
# is None when the provider did not return that granularity.
Transcription = tuple[str | None, list[Word] | None, list[Segment] | None]


class TranscriptionProvider(ABC):
    """One ASR backend, selected with ASR_PROVIDER."""

    #: Value of ASR_PROVIDER that selects this provider
    name: str = ""
    #: Model used when ASR_MODEL is unset; None when the provider ignores it
    default_model: str | None = None
    #: Largest file the API accepts in one request, in bytes; None for no limit
    default_max_upload_bytes: int | None = None
    #: Longest audio the API accepts in one request, in seconds; None for no limit
    default_max_duration_seconds: float | None = None

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model = settings.asr_model or self.default_model

    @property
    def max_upload_bytes(self) -> int | None:
        """Upload limit used for chunking; ASR_MAX_FILE_SIZE overrides it."""
        override = self.settings.asr_max_file_size
        if override is not None:
            return override or None
        return self.default_max_upload_bytes

    @property
    def max_duration_seconds(self) -> float | None:
        """Duration limit used for chunking; ASR_MAX_DURATION overrides it."""
        override = self.settings.asr_max_duration
        if override is not None:
            return override or None
        return self.default_max_duration_seconds

    @abstractmethod
    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        """Transcribe one MP3 file.

        `language` is an ISO 639-1 code that forces the language; None means
        automatic detection. `log_id` only labels log lines.
        """

    def validate_request(self, language: str | None) -> None:
        """Raise ValueError when this configuration can never transcribe the entry.

        Called once before the audio is downloaded or chunked, so a permanent
        configuration error is reported as such instead of failing every chunk.
        """

    @abstractmethod
    def health_check(self) -> bool:
        """Return True when the provider is configured and reachable."""

    def describe(self) -> str:
        """Short description for the startup log."""
        return f"{self.name} (model: {self.model})"


def normalize_word(raw: dict[str, Any]) -> Word | None:
    """Normalize a provider word entry into {"word", "start", "end"}."""
    token = raw.get("word") if "word" in raw else raw.get("text")
    if token is None:
        return None
    try:
        start = float(raw["start"])
        end = float(raw["end"])
    except (KeyError, TypeError, ValueError):
        return None
    # Round to millisecond precision for consistency across providers
    return {
        "word": str(token),
        "start": round(start, 3),
        "end": round(end, 3),
    }


def normalize_segment(raw: dict[str, Any]) -> Segment | None:
    """Normalize a provider segment entry into {"text", "start", "end"}."""
    text = raw.get("text")
    if text is None:
        return None
    try:
        start = float(raw["start"])
        end = float(raw["end"])
    except (KeyError, TypeError, ValueError):
        return None
    cleaned = str(text).strip()
    if not cleaned:
        return None
    return {
        "text": cleaned,
        "start": round(start, 3),
        "end": round(end, 3),
    }


def parse_whisper_json(payload: dict[str, Any]) -> Transcription:
    """Parse Whisper-style JSON: text, segments, and words.

    Words may be nested inside segments (whisper.cpp, whisper-asr-webservice)
    or listed at the top level (OpenAI API); both are handled.
    """
    text = (payload.get("text") or "").strip() or None
    words: list[Word] = []
    segments: list[Segment] = []

    for raw_segment in payload.get("segments") or []:
        segment = normalize_segment(raw_segment)
        if segment is not None:
            segments.append(segment)
        for raw_word in raw_segment.get("words") or []:
            word = normalize_word(raw_word)
            if word is not None:
                words.append(word)

    if not words:
        for raw_word in payload.get("words") or []:
            word = normalize_word(raw_word)
            if word is not None:
                words.append(word)

    return text, (words or None), (segments or None)
