import os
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


class DeepgramProvider(TranscriptionProvider):
    """Deepgram pre-recorded transcription via POST /v1/listen."""

    name = "deepgram"
    default_model = "nova-3"
    # The API accepts files up to 2 GB
    default_max_upload_bytes = 2_000_000_000

    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        super().__init__(settings)
        if not settings.deepgram_api_key:
            raise ValueError("DEEPGRAM_API_KEY is required for Deepgram ASR service")
        self.api_key = settings.deepgram_api_key
        self.base_url = settings.deepgram_api_url.rstrip("/")
        self.mip_opt_out = settings.deepgram_mip_opt_out
        self.http = http or httpx.Client()

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Token {self.api_key}"}

    def transcribe(
        self,
        file_path: str,
        language: str | None = None,
        log_id: str | None = None,
    ) -> Transcription:
        log_id = log_id or "unknown"
        url = f"{self.base_url}/v1/listen"
        logger.info(
            f"Entry {log_id}: Sending file to Deepgram ({self.model}) - path: {file_path}, "
            f"size: {os.path.getsize(file_path)} bytes",
        )
        # smart_format adds punctuation and casing; paragraphs splits the
        # transcript into sentences with timestamps, used as segments
        params = {
            "model": self.model,
            "smart_format": "true",
            "paragraphs": "true",
        }
        if language:
            params["language"] = language
        else:
            params["detect_language"] = "true"
        if self.mip_opt_out:
            params["mip_opt_out"] = "true"
        try:
            with open(file_path, "rb") as audio_file:
                response = self.http.post(
                    url,
                    params=params,
                    content=audio_file,
                    headers={**self.headers, "Content-Type": "audio/mpeg"},
                    timeout=600.0,
                )
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            logger.error(
                f"Deepgram ASR HTTP error: {e.response.status_code} - {e.response.text}",
            )
            raise
        except httpx.RequestError as e:
            logger.error(f"Deepgram ASR request error: {str(e)}")
            raise

        return parse_deepgram_json(response.json())

    def health_check(self) -> bool:
        try:
            response = self.http.get(
                f"{self.base_url}/v1/auth/token",
                headers=self.headers,
                timeout=10.0,
            )
        except Exception as e:
            logger.error(f"Deepgram API not reachable: {str(e)}")
            return False
        if response.status_code != 200:
            logger.error(f"Deepgram API returned status {response.status_code}")
            return False
        return True


def parse_deepgram_json(payload: dict[str, Any]) -> Transcription:
    """Parse a /v1/listen response: first channel, best alternative."""
    results = payload.get("results") or {}
    channels = results.get("channels") or [{}]
    alternatives = channels[0].get("alternatives") or [{}]
    best = alternatives[0]

    text = (best.get("transcript") or "").strip() or None

    words: list[Word] = []
    for raw in best.get("words") or []:
        # punctuated_word carries the smart_format casing and punctuation
        token = raw.get("punctuated_word") or raw.get("word")
        word = normalize_word({**raw, "word": token})
        if word is not None:
            words.append(word)

    segments: list[Segment] = []
    for paragraph in (best.get("paragraphs") or {}).get("paragraphs") or []:
        for sentence in paragraph.get("sentences") or []:
            segment = normalize_segment(sentence)
            if segment is not None:
                segments.append(segment)
    if not segments:
        for utterance in results.get("utterances") or []:
            segment = normalize_segment(
                {**utterance, "text": utterance.get("transcript")},
            )
            if segment is not None:
                segments.append(segment)

    return text, (words or None), (segments or None)
