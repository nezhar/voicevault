import os

import httpx
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Transcription,
    TranscriptionProvider,
    parse_whisper_json,
)


class WhisperASRProvider(TranscriptionProvider):
    """Self-hosted whisper-asr-webservice (POST /asr)."""

    name = "whisper_asr"

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        super().__init__(settings)
        self.base_url = settings.whisper_asr_url.rstrip("/")
        self.http = http or httpx.Client()
        logger.info(f"Using whisper-asr-webservice at {self.base_url}")

    def describe(self) -> str:
        # The model is chosen when whisper-asr-webservice starts, not per request
        return f"{self.name} at {self.base_url}"

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        logger.info(
            f"Entry {log_id}: Sending file to whisper-asr-webservice at {self.base_url}/asr - "
            f"path: {file_path}, size: {os.path.getsize(file_path)} bytes",
        )
        params = {"output": "json", "encode": "true", "word_timestamps": "true"}
        if language:
            params["language"] = language
        try:
            with open(file_path, "rb") as audio_file:
                files = {
                    "audio_file": (
                        os.path.basename(file_path),
                        audio_file,
                        "audio/mpeg",
                    ),
                }
                response = self.http.post(
                    f"{self.base_url}/asr",
                    files=files,
                    params=params,
                    timeout=600.0,  # Long timeout for large files
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(
                f"whisper-asr-webservice HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"whisper-asr-webservice request error: {str(e)}")
            raise

        try:
            payload = response.json()
        except ValueError:
            # Older builds may not honor output=json
            logger.warning(
                f"Entry {log_id}: whisper-asr-webservice returned non-JSON output, "
                "word- and segment-level timestamps unavailable",
            )
            return (response.text.strip() or None), None, None
        return parse_whisper_json(payload)

    def health_check(self) -> bool:
        try:
            response = self.http.get(f"{self.base_url}/", timeout=10.0)
        except Exception as e:
            logger.error(f"whisper-asr-webservice not reachable: {str(e)}")
            return False
        if response.status_code != 200:
            logger.error(
                f"whisper-asr-webservice returned status {response.status_code}",
            )
            return False
        return True
