import os

import httpx
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Transcription,
    TranscriptionProvider,
    parse_whisper_json,
)

# The first-generation models (Cohere Transcribe 03-2026 and its Arabic
# fine-tune) have neither word timestamps nor automatic language detection;
# Transcribe 2 models have both.
MODELS_WITHOUT_TIMESTAMPS = {
    "cohere-transcribe-03-2026",
    "cohere-transcribe-arabic-07-2026",
}


class CohereProvider(TranscriptionProvider):
    """Cohere Transcribe via POST /v2/audio/transcriptions."""

    name = "cohere"
    default_model = "cohere-transcribe-2.0"
    default_max_upload_bytes = 25 * 1024 * 1024

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        super().__init__(settings)
        if not settings.cohere_api_key:
            raise ValueError("COHERE_API_KEY is required for Cohere ASR service")
        self.api_key = settings.cohere_api_key
        self.base_url = settings.cohere_api_url.rstrip("/")
        self.http = http or httpx.Client()

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    @property
    def has_timestamps(self) -> bool:
        return self.model not in MODELS_WITHOUT_TIMESTAMPS

    def validate_request(self, language: str | None) -> None:
        if not language and not self.has_timestamps:
            raise ValueError(
                f"{self.model} has no automatic language detection; set the entry "
                "language or use a Transcribe 2 model",
            )

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        self.validate_request(language)
        url = f"{self.base_url}/v2/audio/transcriptions"
        logger.info(
            f"Entry {log_id}: Sending file to Cohere ({self.model}) - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        # language is required by the API; "auto" lets Transcribe 2 detect it
        data = {"model": self.model, "language": language or "auto"}
        if self.has_timestamps:
            data["response_format"] = "verbose_json"
            data["timestamp_granularities[]"] = "word"
        try:
            with open(file_path, "rb") as audio_file:
                # httpx writes form fields before files; Cohere needs the file last
                files = {
                    "file": (os.path.basename(file_path), audio_file, "audio/mpeg"),
                }
                response = self.http.post(
                    url,
                    data=data,
                    files=files,
                    headers=self.headers,
                    timeout=600.0,
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(
                f"Cohere ASR HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"Cohere ASR request error: {str(e)}")
            raise

        # Words only: Cohere returns an empty segments list
        return parse_whisper_json(response.json())

    def health_check(self) -> bool:
        try:
            response = self.http.get(
                f"{self.base_url}/v1/models",
                headers=self.headers,
                timeout=10.0,
            )
        except Exception as e:
            logger.error(f"Cohere API not reachable: {str(e)}")
            return False
        if response.status_code != 200:
            logger.error(f"Cohere API returned status {response.status_code}")
            return False
        return True
