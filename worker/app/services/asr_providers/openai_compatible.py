import os

import httpx
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Transcription,
    TranscriptionProvider,
    parse_whisper_json,
)


GRANULARITIES = ("word", "segment")


def parse_granularities(value: str | None) -> list[str]:
    """Turn OPENAI_ASR_TIMESTAMPS into timestamp_granularities[] values."""
    value = (value or "segment").strip().lower()
    if value == "none":
        return []
    granularities = [part.strip() for part in value.split(",") if part.strip()]
    if not granularities or set(granularities) - set(GRANULARITIES):
        raise ValueError(
            f"OPENAI_ASR_TIMESTAMPS must be segment, word, word,segment or none, not {value!r}",
        )
    return granularities


class OpenAICompatibleProvider(TranscriptionProvider):
    """Any server exposing POST {base}/v1/audio/transcriptions.

    Covers the OpenAI API itself, Mistral's Voxtral API and self-hosted servers
    such as whisper.cpp's whisper-server run with --inference-path
    /v1/audio/transcriptions, or vLLM. Hosted APIs limit the upload size and
    length, so set ASR_MAX_FILE_SIZE and ASR_MAX_DURATION for those.
    """

    name = "openai"
    # whisper.cpp ignores the model; hosted APIs need ASR_MODEL
    default_model = "whisper-large-v3-turbo"

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        super().__init__(settings)
        self.base_url = settings.openai_asr_url.rstrip("/")
        self.api_key = settings.openai_asr_api_key
        self.granularities = parse_granularities(settings.openai_asr_timestamps)
        self.http = http or httpx.Client()
        logger.info(f"Using OpenAI-compatible ASR endpoint at {self.base_url}")

    def describe(self) -> str:
        return f"{self.name} at {self.base_url} (model: {self.model})"

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        url = f"{self.base_url}/v1/audio/transcriptions"
        logger.info(
            f"Entry {log_id}: Sending file to {url} - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        if self.granularities:
            # verbose_json carries the timestamps; the OpenAI API and Mistral
            # only fill the granularities asked for (segments when none are)
            data = {
                "model": self.model,
                "response_format": "verbose_json",
                "timestamp_granularities[]": self.granularities,
            }
        else:
            data = {"model": self.model, "response_format": "json"}
        if language:
            data["language"] = language
        try:
            with open(file_path, "rb") as audio_file:
                files = {
                    "file": (os.path.basename(file_path), audio_file, "audio/mpeg"),
                }
                response = self.http.post(
                    url,
                    files=files,
                    data=data,
                    headers=self.headers,
                    timeout=600.0,  # Long timeout for large files
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(
                f"OpenAI-compatible ASR HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"OpenAI-compatible ASR request error: {str(e)}")
            raise

        try:
            payload = response.json()
        except ValueError:
            # Some servers fall back to plain text output
            logger.warning(
                f"Entry {log_id}: OpenAI-compatible ASR returned non-JSON output, "
                "word- and segment-level timestamps unavailable",
            )
            return (response.text.strip() or None), None, None
        return parse_whisper_json(payload)

    def health_check(self) -> bool:
        # whisper.cpp's server exposes /health; the hosted OpenAI API and most
        # compatible servers expose /v1/models. Either one counts.
        for path in ("/health", "/v1/models"):
            try:
                response = self.http.get(
                    f"{self.base_url}{path}",
                    headers=self.headers,
                    timeout=10.0,
                )
            except Exception as e:
                logger.debug(f"OpenAI-compatible ASR probe {path} failed: {str(e)}")
                continue
            if response.status_code == 200:
                return True
        logger.error(
            f"OpenAI-compatible ASR endpoint not reachable at {self.base_url}",
        )
        return False
