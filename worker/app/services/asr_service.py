import os
import asyncio
import subprocess
from typing import Any
from loguru import logger

from app.core.config import settings
from app.services.asr_providers import (
    Transcription,
    TranscriptionProvider,
    create_provider,
)
from app.services.asr_providers.base import (
    has_speakers,
    label_speakers,
    strip_speakers,
)
from app.services.s3_service import S3Service
from app.services.audio_conversion_service import AudioConversionService
from app.services.audio_chunking_service import AudioChunkingService


class ASRService:
    def __init__(self, provider=None):
        self.provider = provider or create_provider(settings)
        # Files above this size or duration are split into chunks; None for no limit
        self.max_upload_bytes = self.provider.max_upload_bytes
        self.max_duration = getattr(self.provider, "max_duration_seconds", None)
        # Speaker labels are kept only when ASR_DIARIZE is on and the provider
        # asks its API for them; otherwise they are stripped
        self.diarize = bool(getattr(self.provider, "diarize", False))

        logger.info(
            f"ASR Service initialized with provider: {self.provider.describe()}, "
            f"upload limit: {self._describe_limit()}",
        )
        provider_settings = getattr(self.provider, "settings", None)
        if self.diarize:
            logger.info("Speaker labels requested (ASR_DIARIZE=true)")
        elif getattr(provider_settings, "asr_diarize", False):
            logger.warning(
                f"ASR_DIARIZE is on, but the {self.provider.name} provider does not return "
                "speaker labels yet; transcripts are stored without speakers",
            )
        self._s3_service = None
        self._audio_conversion_service = None
        self._audio_chunking_service = None

    def provider_for(self, model: str | None) -> TranscriptionProvider:
        """The provider to transcribe an entry with, using its requested model.

        The API only accepts models from ASR_MODELS; one this worker does not
        allow (ASR_MODELS changed, or differs from the API's) falls back to the
        default, and the entry records the model that actually ran.
        """
        # A server that picks its own model (whisper_asr) has nothing to switch.
        if not model or model == self.provider.model or not self.provider.sends_model:
            return self.provider
        allowed = getattr(self.provider, "settings", settings).asr_model_ids
        if model not in allowed:
            logger.warning(
                f"ASR model {model!r} is not in ASR_MODELS here; using "
                f"{self.provider.model or 'the provider default'} instead",
            )
            return self.provider
        return self.provider.with_model(model)

    @property
    def s3_service(self):
        """Lazy initialization of S3 service to avoid async context issues"""
        if self._s3_service is None:
            self._s3_service = S3Service()
        return self._s3_service

    @property
    def audio_conversion_service(self):
        """Lazy initialization of audio conversion service"""
        if self._audio_conversion_service is None:
            self._audio_conversion_service = AudioConversionService()
        return self._audio_conversion_service

    @property
    def audio_chunking_service(self):
        """Lazy initialization of audio chunking service"""
        if self._audio_chunking_service is None:
            self._audio_chunking_service = AudioChunkingService(
                max_chunk_size=self.max_upload_bytes,
                max_chunk_duration=self.max_duration,
            )
        return self._audio_chunking_service

    def _describe_limit(self) -> str:
        limits = []
        if self.max_upload_bytes is not None:
            limits.append(
                f"{self.max_upload_bytes} bytes ({self.max_upload_bytes / (1024 * 1024):.1f} MB)",
            )
        if self.max_duration is not None:
            limits.append(f"{self.max_duration:.0f} seconds")
        return ", ".join(limits) or "none (no chunking)"

    def _exceeds_limit(self, file_size: int) -> bool:
        return self.max_upload_bytes is not None and file_size > self.max_upload_bytes

    async def transcribe_file(
        self,
        s3_key: str,
        entry_id: str,
        language: str | None = None,
        provider: TranscriptionProvider | None = None,
    ) -> tuple[
        bool,
        str | None,
        list[dict[str, Any]] | None,
        list[dict[str, Any]] | None,
        str | None,
    ]:
        """
        Transcribe audio/video file from S3 using the configured ASR provider.
        Handles large files by chunking them into smaller pieces.

        Returns:
            Tuple[success, transcript_text, words, segments, error_message]

            `words` is a list of {"word", "start", "end"} dicts and `segments`
            is a list of {"text", "start", "end"} dicts (both in seconds with
            millisecond precision). Either may be None if the provider did
            not return that granularity.
        """

        provider = provider or self.provider
        # Fail before downloading or chunking when the provider can never
        # handle this entry (e.g. a model without language detection)
        try:
            provider.validate_request(language)
        except ValueError as e:
            error_msg = str(e)
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg

        # Check if file exists in S3
        if not self.s3_service.file_exists(s3_key):
            error_msg = f"File not found in S3: {s3_key}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg

        # All files are now MP3 format (uploads are original, downloads are converted in download service)
        transcription_s3_key = s3_key
        logger.info(
            f"Entry {entry_id}: Using file for transcription (already in MP3 format): {s3_key}",
        )

        # Verify the file exists and get its info
        if not self.s3_service.file_exists(transcription_s3_key):
            error_msg = f"File not found in S3: {transcription_s3_key}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg

        # Get file info for transcription
        file_info = self.s3_service.get_file_info(transcription_s3_key)
        file_size = file_info.get("size", 0) if file_info else 0

        logger.info(
            f"Entry {entry_id}: File size: {file_size} bytes ({file_size / (1024 * 1024):.1f} MB)",
        )
        logger.info(
            f"Entry {entry_id}: Provider limits: {self._describe_limit()}",
        )

        # Download file to temporary location
        temp_file_path = self.s3_service.create_temp_download(transcription_s3_key)
        if not temp_file_path:
            error_msg = f"Failed to download file from S3: {transcription_s3_key}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg

        try:
            # A video-only file can never be transcribed; fail permanently instead
            # of letting ffmpeg/the provider error out and the entry retry forever.
            has_audio = await self.audio_chunking_service.has_audio_stream(
                temp_file_path,
            )
            if has_audio is False:
                error_msg = "No audio stream found in file (video-only upload?)"
                logger.error(f"Entry {entry_id}: {error_msg}")
                return False, None, None, None, error_msg

            if language:
                logger.info(f"Entry {entry_id}: Forcing ASR language to '{language}'")
            else:
                logger.info(f"Entry {entry_id}: Using auto language detection")

            needs_chunking = self._exceeds_limit(file_size)
            if needs_chunking:
                logger.info(
                    f"Entry {entry_id}: File size ({file_size}) exceeds the provider upload limit "
                    f"({self.max_upload_bytes}), using chunked transcription",
                )
            elif self.max_duration is not None:
                duration = await self._probe_audio_duration(temp_file_path)
                if duration is not None and duration > self.max_duration:
                    logger.info(
                        f"Entry {entry_id}: Audio duration ({duration:.0f} s) exceeds the provider "
                        f"limit ({self.max_duration:.0f} s), using chunked transcription",
                    )
                    needs_chunking = True

            if needs_chunking:
                return await self._transcribe_chunked_file(
                    temp_file_path,
                    entry_id,
                    language,
                    provider,
                )
            else:
                logger.info(
                    f"Entry {entry_id}: File fits the provider limits, using a single API call",
                )
                return await self._transcribe_single_file(
                    temp_file_path,
                    entry_id,
                    language,
                    provider,
                )

        except Exception as e:
            error_msg = f"Transcription error: {str(e)}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg
        finally:
            # Clean up temporary file
            self.s3_service.cleanup_temp_file(temp_file_path)

    async def _transcribe_single_file(
        self,
        temp_file_path: str,
        entry_id: str,
        language: str | None = None,
        provider: TranscriptionProvider | None = None,
    ) -> tuple[
        bool,
        str | None,
        list[dict[str, Any]] | None,
        list[dict[str, Any]] | None,
        str | None,
    ]:
        """Transcribe a single file that fits within provider limits"""
        try:
            # Safety check: verify the file fits the provider upload limit
            if os.path.exists(temp_file_path):
                file_size = os.path.getsize(temp_file_path)
                if self._exceeds_limit(file_size):
                    logger.warning(
                        f"Entry {entry_id}: File size {file_size} exceeds the provider upload limit "
                        f"{self.max_upload_bytes}, falling back to chunking",
                    )
                    return await self._transcribe_chunked_file(
                        temp_file_path,
                        entry_id,
                        language,
                        provider,
                    )
                logger.info(f"Entry {entry_id}: File size {file_size} bytes")

            logger.info(f"Entry {entry_id}: Starting single file transcription")

            # Run transcription in executor to avoid blocking
            loop = asyncio.get_event_loop()
            transcript, words, segments = await loop.run_in_executor(
                None,
                self._transcribe_sync,
                temp_file_path,
                entry_id,
                language,
                provider,
            )

            if transcript:
                logger.info(
                    f"Entry {entry_id}: Single file transcription completed "
                    f"({len(transcript)} characters, {len(words) if words else 0} words, "
                    f"{len(segments) if segments else 0} segments)",
                )
                return True, transcript, words, segments, None
            else:
                error_msg = "Empty transcript returned"
                logger.warning(f"Entry {entry_id}: {error_msg}")
                return False, None, None, None, error_msg

        except Exception as e:
            error_msg = f"Single file transcription error: {str(e)}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg

    async def _transcribe_chunked_file(
        self,
        temp_file_path: str,
        entry_id: str,
        language: str | None = None,
        provider: TranscriptionProvider | None = None,
    ) -> tuple[
        bool,
        str | None,
        list[dict[str, Any]] | None,
        list[dict[str, Any]] | None,
        str | None,
    ]:
        """Transcribe a large file by splitting it into chunks"""
        provider = provider or self.provider
        chunk_paths = []
        cleanup_chunks = True
        try:
            logger.info(f"Entry {entry_id}: Starting chunked transcription")

            # Split the file into chunks
            (
                chunking_success,
                chunk_paths,
                chunking_error,
            ) = await self.audio_chunking_service.chunk_audio_file(
                temp_file_path,
                entry_id,
            )

            if not chunking_success:
                return (
                    False,
                    None,
                    None,
                    None,
                    f"Failed to chunk audio file: {chunking_error}",
                )

            # Check if chunking was actually needed (single file returned)
            if len(chunk_paths) == 1 and chunk_paths[0] == temp_file_path:
                logger.info(
                    f"Entry {entry_id}: File doesn't need chunking, processing as single file",
                )
                cleanup_chunks = False  # Don't clean up the original file
                return await self._transcribe_single_file(
                    temp_file_path,
                    entry_id,
                    language,
                    provider,
                )

            logger.info(
                f"Entry {entry_id}: Processing {len(chunk_paths)} chunks sequentially (multiple API calls to respect the provider limits)",
            )

            # Each chunk's timestamps are reset to 0 by ffmpeg, so we shift by
            # the cumulative duration of preceding chunks to recover absolute
            # positions in the original audio.
            transcripts: list[str] = []
            all_words: list[dict[str, Any]] = []
            all_segments: list[dict[str, Any]] = []
            cumulative_offset = 0.0
            any_words_seen = False
            any_segments_seen = False
            # Speakers are labelled per chunk, so S1 in one chunk need not be
            # S1 in the next; the merge drops them instead of mixing them up
            speakers_dropped = False

            for i, chunk_path in enumerate(chunk_paths):
                try:
                    chunk_size = os.path.getsize(chunk_path)
                    logger.info(
                        f"Entry {entry_id}: Transcribing chunk {i + 1}/{len(chunk_paths)} (size: {chunk_size} bytes, limit: {self.max_upload_bytes} bytes)",
                    )

                    chunk_duration = await self._probe_audio_duration(chunk_path)

                    # Verify chunk size is within limits
                    if self._exceeds_limit(chunk_size):
                        logger.error(
                            f"Entry {entry_id}: Chunk {i + 1} is still too large: {chunk_size} bytes, skipping",
                        )
                        if chunk_duration is not None:
                            cumulative_offset += chunk_duration
                        continue

                    logger.info(
                        f"Entry {entry_id}: Sending chunk {i + 1}/{len(chunk_paths)} to {provider.name} (sequential processing)",
                    )

                    # Run transcription in executor - SEQUENTIAL, not parallel
                    loop = asyncio.get_event_loop()
                    (
                        chunk_transcript,
                        chunk_words,
                        chunk_segments,
                    ) = await loop.run_in_executor(
                        None,
                        self._transcribe_sync,
                        chunk_path,
                        f"{entry_id}_chunk_{i + 1}",
                        language,
                        provider,
                    )

                    if chunk_transcript:
                        transcripts.append(chunk_transcript.strip())
                        logger.info(
                            f"Entry {entry_id}: Chunk {i + 1}/{len(chunk_paths)} transcribed successfully "
                            f"({len(chunk_transcript)} characters, {len(chunk_words) if chunk_words else 0} words, "
                            f"{len(chunk_segments) if chunk_segments else 0} segments)",
                        )
                    else:
                        logger.warning(
                            f"Entry {entry_id}: Chunk {i + 1}/{len(chunk_paths)} returned empty transcript",
                        )

                    if has_speakers(chunk_words, chunk_segments):
                        speakers_dropped = True

                    if chunk_words:
                        any_words_seen = True
                        for word in chunk_words:
                            all_words.append(
                                {
                                    "word": word["word"],
                                    "start": round(
                                        word["start"] + cumulative_offset,
                                        3,
                                    ),
                                    "end": round(word["end"] + cumulative_offset, 3),
                                },
                            )

                    if chunk_segments:
                        any_segments_seen = True
                        for segment in chunk_segments:
                            all_segments.append(
                                {
                                    "text": segment["text"],
                                    "start": round(
                                        segment["start"] + cumulative_offset,
                                        3,
                                    ),
                                    "end": round(segment["end"] + cumulative_offset, 3),
                                },
                            )

                    if chunk_duration is not None:
                        cumulative_offset += chunk_duration
                    elif chunk_words:
                        # Fallback: advance offset to the last word's end so subsequent
                        # chunks aren't stacked on top of this one if duration probing failed.
                        cumulative_offset = max(cumulative_offset, all_words[-1]["end"])
                    elif chunk_segments:
                        cumulative_offset = max(
                            cumulative_offset,
                            all_segments[-1]["end"],
                        )

                    # Small delay between requests to avoid rate limiting
                    if i < len(chunk_paths) - 1:  # Don't delay after the last chunk
                        await asyncio.sleep(0.5)  # 500ms delay between API calls

                except Exception as e:
                    logger.error(
                        f"Entry {entry_id}: Error transcribing chunk {i + 1}: {str(e)}",
                    )
                    # Continue with other chunks even if one fails
                    continue

            if not transcripts:
                return (
                    False,
                    None,
                    None,
                    None,
                    "No chunks were successfully transcribed",
                )

            # Combine transcripts with paragraph breaks for readability
            combined_transcript = "\n\n".join(transcripts)
            combined_words = all_words if any_words_seen else None
            combined_segments = all_segments if any_segments_seen else None

            if speakers_dropped:
                logger.info(
                    f"Entry {entry_id}: Speaker labels dropped; they are not matched "
                    f"across {len(chunk_paths)} chunks",
                )

            logger.info(
                f"Entry {entry_id}: Chunked transcription completed - {len(transcripts)} successful chunks, "
                f"{len(combined_transcript)} total characters, "
                f"{len(combined_words) if combined_words else 0} words, "
                f"{len(combined_segments) if combined_segments else 0} segments",
            )
            logger.info(
                f"Entry {entry_id}: Combined transcript preview: {combined_transcript[:200]}...",
            )
            return True, combined_transcript, combined_words, combined_segments, None

        except Exception as e:
            error_msg = f"Chunked transcription error: {str(e)}"
            logger.error(f"Entry {entry_id}: {error_msg}")
            return False, None, None, None, error_msg
        finally:
            # Clean up chunk files (but not the original file if it wasn't actually chunked)
            if chunk_paths and cleanup_chunks:
                self.audio_chunking_service.cleanup_chunks(chunk_paths)

    @staticmethod
    async def _probe_audio_duration(file_path: str) -> float | None:
        """Return audio duration in seconds via ffprobe, or None on failure."""
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                lambda: subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "quiet",
                        "-show_entries",
                        "format=duration",
                        "-of",
                        "default=noprint_wrappers=1:nokey=1",
                        file_path,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                ),
            )
            if result.returncode == 0 and result.stdout.strip():
                return float(result.stdout.strip())
        except Exception as e:
            logger.warning(f"ffprobe duration probe failed for {file_path}: {e}")
        return None

    def _transcribe_sync(
        self,
        file_path: str,
        entry_id: str | None = None,
        language: str | None = None,
        provider: TranscriptionProvider | None = None,
    ) -> Transcription:
        """Transcribe one file with the provider (default: the configured one; blocking)."""
        provider = provider or self.provider
        text, words, segments = provider.transcribe(file_path, language, entry_id)
        if self.diarize:
            words, segments = label_speakers(words, segments)
        else:
            words, segments = strip_speakers(words), strip_speakers(segments)
        return text, words, segments

    def validate_audio_file(self, s3_key: str) -> tuple[bool, str | None]:
        """Validate audio file in S3 for transcription - allows large files for chunking"""

        try:
            logger.info(f"ASR validation starting for S3 key: {s3_key}")

            # Get file info for debugging
            file_info = self.s3_service.get_file_info(s3_key)
            if file_info:
                file_size = file_info.get("size", 0)
                logger.info(
                    f"ASR validation - file size: {file_size} bytes ({file_size / (1024 * 1024):.1f} MB)",
                )
                logger.info(
                    f"ASR validation - max_upload_size: {settings.max_upload_size} bytes ({settings.max_upload_size / (1024 * 1024):.1f} MB)",
                )
                logger.info(
                    f"ASR validation - provider upload limit: {self._describe_limit()}",
                )

            # Use audio conversion service for format validation only
            # This will check if the file can be converted to MP3/Groq format
            logger.info(
                "ASR validation - calling audio_conversion_service.validate_input_file",
            )
            validation_success, validation_error = (
                self.audio_conversion_service.validate_input_file(s3_key)
            )

            if not validation_success:
                # Check if this is a size-related error that we should ignore
                size_related_keywords = [
                    "too large",
                    "file size",
                    "groq processing",
                    "max:",
                    "bytes",
                    "exceeds",
                    "26214400",
                    "34046591",
                    "47700599",
                    "file too large for groq",
                    "file too large for groq processing",
                    "(max:",
                    "file too large for upload",
                    "file too large for conversion",
                    "size exceeds",
                    "file size exceeds",
                ]
                is_size_error = validation_error and any(
                    keyword in validation_error.lower()
                    for keyword in size_related_keywords
                )

                if is_size_error:
                    logger.warning(
                        f"ASR validation - ignoring size-related error (chunking will handle): {validation_error}",
                    )
                    # Allow the file to proceed - chunking will handle size issues
                    return True, None
                else:
                    logger.error(
                        f"ASR validation - audio conversion validation failed: {validation_error}",
                    )
                    return False, validation_error

            # Note: We do NOT validate file size against the provider upload limit here
            # Large files will be automatically chunked during transcription
            # Only the audio conversion service validates against max_upload_size

            logger.info(
                "ASR validation - SUCCESS - file will be processed with chunking if needed",
            )
            return True, None

        except Exception as e:
            error_msg = f"File validation error: {str(e)}"
            logger.error(f"ASR validation - exception: {error_msg}")
            return False, error_msg

    def get_supported_formats(self) -> list[str]:
        """Get list of supported input formats (can be converted to MP3)"""
        return self.audio_conversion_service.get_supported_input_formats()

    def is_permanent_error(self, error_message: str) -> bool:
        """Determine if an ASR error is permanent and should not be retried"""

        # Check if it's a conversion service permanent error
        if self.audio_conversion_service.is_permanent_error(error_message):
            return True

        permanent_error_patterns = [
            "File not found",
            "Unsupported file format",
            "File too large for upload",  # Only permanent if it exceeds upload limit
            "File too large for conversion",  # Only permanent if it exceeds conversion limit
            "File is empty",
            "File validation failed",
            "Invalid API key",
            "Unauthorized",
            "authentication",
            "invalid_request_error",
            "invalid file format",
            "unsupported media type",
            "Failed to convert file to Groq-compatible format",
            "no automatic language detection",
        ]

        return any(
            pattern.lower() in error_message.lower()
            for pattern in permanent_error_patterns
        )

    async def health_check(self) -> bool:
        """Check if ASR provider, audio conversion, and chunking services are accessible"""

        try:
            provider_healthy = self.provider.health_check()

            # Check if audio conversion service is healthy (FFmpeg available)
            conversion_healthy = await self.audio_conversion_service.health_check()

            # Chunking (FFmpeg) is only needed when the provider has a size or duration limit
            if self.max_upload_bytes is not None or self.max_duration is not None:
                chunking_healthy = await self.audio_chunking_service.health_check()
            else:
                chunking_healthy = True

            if not conversion_healthy:
                logger.error("Audio conversion service is not healthy")

            if not chunking_healthy:
                logger.error("Audio chunking service is not healthy")

            return provider_healthy and conversion_healthy and chunking_healthy

        except Exception as e:
            logger.error(f"ASR service health check failed: {str(e)}")
            return False
