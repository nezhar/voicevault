from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

from app.core.model_options import parse_model_options
from enum import Enum


class WorkerMode(str, Enum):
    DOWNLOAD = "download"
    ASR = "asr"


class ASRProvider(str, Enum):
    GROQ = "groq"
    WHISPER_ASR = "whisper_asr"
    OPENAI = "openai"
    COHERE = "cohere"
    DEEPGRAM = "deepgram"
    ELEVENLABS = "elevenlabs"
    ASSEMBLYAI = "assemblyai"


class Settings(BaseSettings):
    # Database
    database_url: str = (
        "postgresql://voicevault_user:your_password_here@localhost:5432/voicevault"
    )

    # Worker Configuration
    worker_mode: WorkerMode = WorkerMode.DOWNLOAD
    worker_interval: int = 10  # seconds between processing cycles
    # Retries after a temporary error before an entry ends in ERROR (0: none),
    # and the least number of seconds before each of them
    max_retries: int = 3
    retry_delay: int = 60
    batch_size: int = 5  # number of entries to process per cycle
    # URL imports downloaded at the same time, and the seconds one may take
    download_concurrency: int = Field(default=4, ge=1)
    download_timeout: int = Field(default=3600, gt=0)

    # File Storage
    download_dir: str = "downloads"
    max_upload_size: int = (
        2 * 1024 * 1024 * 1024
    )  # 2GB for general uploads (chunking allows large files)
    # Groq upload limit in bytes (MAX_FILE_SIZE, default 25 MB); ASR_MAX_FILE_SIZE
    # takes precedence when set
    max_file_size: int = 26214400
    audio_chunk_duration: int = 300  # 5 minutes per chunk for large files

    # S3 Configuration
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_name: str = "voicevault"

    # Supported URL sources
    supported_url_domains: list[str] = [
        "youtube.com",
        "youtu.be",
        "vimeo.com",
        "soundcloud.com",
    ]

    # ASR Configuration
    asr_provider: ASRProvider = ASRProvider.GROQ
    # Model name as the provider expects it; unset uses the provider's default
    asr_model: str | None = None
    # Models an entry may ask for besides ASR_MODEL (comma-separated, or a JSON
    # array of ids or {"id", "label", "description"} objects, as the API reads
    # it). A request for a model not listed here falls back to ASR_MODEL.
    asr_models: str | None = None
    # Largest file sent to the provider in one request, in bytes. Longer audio is
    # split into chunks below this size. Unset uses the provider's own limit
    # (25 MB for Groq, none for self-hosted servers); 0 disables the size check.
    asr_max_file_size: int | None = None
    # Longest audio sent to the provider in one request, in seconds. Longer audio
    # is split into chunks. Unset uses the provider's own limit (e.g. 10 hours
    # for AssemblyAI, none for most others); 0 disables the duration check.
    asr_max_duration: int | None = None
    # Ask the provider for speaker labels (diarization). Only whisper_asr
    # supports it so far, and only with ASR_ENGINE=whisperx and HF_TOKEN set on
    # whisper-asr-webservice; other providers ignore it.
    asr_diarize: bool = False

    # Whisper ASR Webservice Configuration (only if ASR_PROVIDER=whisper_asr)
    whisper_asr_url: str = "http://localhost:9000"

    # OpenAI-compatible ASR Configuration (only if ASR_PROVIDER=openai)
    # Works with the OpenAI API itself and with self-hosted servers that expose
    # POST /v1/audio/transcriptions, e.g. whisper.cpp's whisper-server started
    # with --inference-path /v1/audio/transcriptions.
    openai_asr_url: str = "http://localhost:8090"
    openai_asr_api_key: str | None = None
    # Timestamps requested with response_format=verbose_json, as
    # timestamp_granularities[]: "segment", "word" or "word,segment". "none"
    # asks for plain json, for servers without verbose_json (vLLM with Voxtral).
    openai_asr_timestamps: str = "segment"

    # API Keys (Groq Whisper transcription when ASR_PROVIDER=groq)
    groq_api_key: str | None = None

    # Cohere Transcribe (only if ASR_PROVIDER=cohere)
    cohere_api_key: str | None = None
    cohere_api_url: str = "https://api.cohere.com"

    # Deepgram (only if ASR_PROVIDER=deepgram). Regional hosts such as
    # https://api.eu.deepgram.com keep processing in that region.
    deepgram_api_key: str | None = None
    deepgram_api_url: str = "https://api.deepgram.com"
    # Exclude requests from Deepgram's Model Improvement Program (no retention)
    deepgram_mip_opt_out: bool = False

    # ElevenLabs Scribe (only if ASR_PROVIDER=elevenlabs). Data residency
    # workspaces use their own host, e.g. https://api.eu.residency.elevenlabs.io
    elevenlabs_api_key: str | None = None
    elevenlabs_api_url: str = "https://api.elevenlabs.io"

    # AssemblyAI (only if ASR_PROVIDER=assemblyai). https://api.eu.assemblyai.com
    # keeps audio and transcripts in the EU.
    assemblyai_api_key: str | None = None
    assemblyai_api_url: str = "https://api.assemblyai.com"
    # Delete each transcript from AssemblyAI once VoiceVault has stored it
    assemblyai_delete_transcripts: bool = True

    # Callbacks (callback_url on an entry): by default the host must resolve to
    # public addresses only, so an uploader cannot make the worker call services
    # on its own network. Allow it when your receivers run there.
    callback_allow_private_networks: bool = False

    # Logging
    log_level: str = "INFO"

    @field_validator(
        "asr_model",
        "asr_models",
        "asr_max_file_size",
        "asr_max_duration",
        mode="before",
    )
    @classmethod
    def _empty_means_unset(cls, value):
        # Docker Compose passes unset variables as empty strings
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _model_list_parses(self):
        parse_model_options(self.asr_models, "ASR_MODELS")
        return self

    @property
    def asr_model_ids(self) -> set[str]:
        """Models an entry may ask for: ASR_MODELS plus ASR_MODEL."""
        ids = {
            option.id for option in parse_model_options(self.asr_models, "ASR_MODELS")
        }
        if self.asr_model:
            ids.add(self.asr_model)
        return ids

    class Config:
        env_file = ".env"


settings = Settings()
