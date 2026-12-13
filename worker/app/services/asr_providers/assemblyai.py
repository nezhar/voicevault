import os
import time
from collections.abc import Callable
from typing import Any

import httpx
from loguru import logger

from app.core.config import Settings
from app.services.asr_providers.base import (
    Segment,
    Transcription,
    TranscriptionProvider,
    Word,
    normalize_segment,
    normalize_word,
)


class AssemblyAIError(RuntimeError):
    """A transcript job that AssemblyAI reported as failed."""


class AssemblyAIProvider(TranscriptionProvider):
    """AssemblyAI pre-recorded transcription: upload, create a job, poll it."""

    name = "assemblyai"
    # A comma-separated ASR_MODEL becomes the speech_models list; AssemblyAI
    # routes to universal-2 for languages AssemblyAI-STT-3.7 does not cover.
    default_model = "assemblyai-stt-3-7,universal-2"
    # /v2/upload accepts local files up to 2.2 GB, and a transcript covers at
    # most 10 hours of audio
    default_max_upload_bytes = 2_200_000_000
    default_max_duration_seconds = 10 * 3600

    poll_interval = 3.0
    poll_timeout = 3600.0

    def __init__(
        self,
        settings: Settings,
        http: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        super().__init__(settings)
        if not settings.assemblyai_api_key:
            raise ValueError(
                "ASSEMBLYAI_API_KEY is required for AssemblyAI ASR service",
            )
        self.api_key = settings.assemblyai_api_key
        self.base_url = settings.assemblyai_api_url.rstrip("/")
        self.delete_transcripts = settings.assemblyai_delete_transcripts
        self.http = http or httpx.Client()
        self.sleep = sleep
        self.clock = clock

    @property
    def headers(self) -> dict[str, str]:
        # AssemblyAI expects the bare key, without a Bearer prefix
        return {"authorization": self.api_key}

    @property
    def speech_models(self) -> list[str]:
        return [model.strip() for model in self.model.split(",") if model.strip()]

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        logger.info(
            f"Entry {log_id}: Sending file to AssemblyAI ({self.model}) - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        try:
            upload_url = self._upload(file_path)
            transcript_id = self._create_job(upload_url, language)
            logger.info(f"Entry {log_id}: AssemblyAI transcript {transcript_id} queued")
            try:
                payload = self._wait_for(transcript_id)
                sentences = self._get(f"/v2/transcript/{transcript_id}/sentences")
            finally:
                if self.delete_transcripts:
                    self._delete(transcript_id, log_id)
        except httpx.HTTPStatusError as e:
            logger.error(
                f"AssemblyAI ASR HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"AssemblyAI ASR request error: {str(e)}")
            raise

        return parse_assemblyai_json(payload, sentences)

    def _upload(self, file_path: str) -> str:
        with open(file_path, "rb") as audio_file:
            response = self.http.post(
                f"{self.base_url}/v2/upload",
                content=audio_file,
                headers={**self.headers, "Content-Type": "application/octet-stream"},
                timeout=600.0,
            )
        response.raise_for_status()
        return response.json()["upload_url"]

    def _create_job(self, upload_url: str, language: str | None) -> str:
        body: dict[str, Any] = {
            "audio_url": upload_url,
            "speech_models": self.speech_models,
        }
        if language:
            body["language_code"] = language
        else:
            body["language_detection"] = True
        response = self.http.post(
            f"{self.base_url}/v2/transcript",
            json=body,
            headers=self.headers,
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()["id"]

    def _wait_for(self, transcript_id: str) -> dict[str, Any]:
        deadline = self.clock() + self.poll_timeout
        while True:
            payload = self._get(f"/v2/transcript/{transcript_id}")
            status = payload.get("status")
            if status == "completed":
                return payload
            if status == "error":
                raise AssemblyAIError(
                    f"AssemblyAI transcript {transcript_id} failed: {payload.get('error')}",
                )
            if self.clock() >= deadline:
                raise TimeoutError(
                    f"AssemblyAI transcript {transcript_id} still {status} after "
                    f"{self.poll_timeout:.0f} seconds",
                )
            self.sleep(self.poll_interval)

    def _get(self, path: str) -> dict[str, Any]:
        response = self.http.get(
            f"{self.base_url}{path}",
            headers=self.headers,
            timeout=30.0,
        )
        response.raise_for_status()
        return response.json()

    def _delete(self, transcript_id: str, log_id: str) -> None:
        """Remove the transcript from AssemblyAI; VoiceVault keeps its own copy."""
        try:
            self.http.delete(
                f"{self.base_url}/v2/transcript/{transcript_id}",
                headers=self.headers,
                timeout=30.0,
            ).raise_for_status()
        except httpx.HTTPError as e:
            logger.warning(
                f"Entry {log_id}: Could not delete AssemblyAI transcript {transcript_id}: {e}",
            )

    def health_check(self) -> bool:
        try:
            response = self.http.get(
                f"{self.base_url}/v2/transcript",
                params={"limit": 1},
                headers=self.headers,
                timeout=10.0,
            )
        except Exception as e:
            logger.error(f"AssemblyAI API not reachable: {str(e)}")
            return False
        if response.status_code != 200:
            logger.error(f"AssemblyAI API returned status {response.status_code}")
            return False
        return True


def _seconds(raw: dict[str, Any], text_key: str) -> dict[str, Any] | None:
    """Copy an AssemblyAI item with its millisecond times converted to seconds."""
    try:
        return {
            text_key: raw.get("text"),
            "start": float(raw["start"]) / 1000,
            "end": float(raw["end"]) / 1000,
        }
    except (KeyError, TypeError, ValueError):
        return None


def parse_assemblyai_json(
    transcript: dict[str, Any],
    sentences: dict[str, Any] | None = None,
) -> Transcription:
    """Parse a completed transcript and its /sentences export."""
    text = (transcript.get("text") or "").strip() or None

    words: list[Word] = []
    for raw in transcript.get("words") or []:
        item = _seconds(raw, "word")
        word = normalize_word(item) if item else None
        if word is not None:
            words.append(word)

    segments: list[Segment] = []
    for raw in (sentences or {}).get("sentences") or []:
        item = _seconds(raw, "text")
        segment = normalize_segment(item) if item else None
        if segment is not None:
            segments.append(segment)

    return text, (words or None), (segments or None)
