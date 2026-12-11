from pydantic_settings import BaseSettings
from enum import Enum


class WorkerMode(str, Enum):
    DOWNLOAD = "download"
    ASR = "asr"


class ASRProvider(str, Enum):
    GROQ = "groq"
    WHISPER_ASR = "whisper_asr"
    OPENAI = "openai"
    # Future: DEEPGRAM = "deepgram"


class Settings(BaseSettings):
    # Database
    database_url: str = (
        "postgresql://voicevault_user:your_password_here@localhost:5432/voicevault"
    )

    # Worker Configuration
    worker_mode: WorkerMode = WorkerMode.DOWNLOAD
    worker_interval: int = 10  # seconds between processing cycles
    max_retries: int = 3
    batch_size: int = 5  # number of entries to process per cycle

    # File Storage
    download_dir: str = "downloads"
    max_upload_size: int = (
        2 * 1024 * 1024 * 1024
    )  # 2GB for general uploads (chunking allows large files)
    max_file_size: int = 26214400  # This gets overridden by MAX_FILE_SIZE env var (25MB Groq chunk limit)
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
    asr_model: str = "whisper-large-v3-turbo"  # Groq default

    # Whisper ASR Webservice Configuration (only if ASR_PROVIDER=whisper_asr)
    whisper_asr_url: str = "http://localhost:9000"

    # OpenAI-compatible ASR Configuration (only if ASR_PROVIDER=openai)
    # Works with the OpenAI API itself and with self-hosted servers that expose
    # POST /v1/audio/transcriptions, e.g. whisper.cpp's whisper-server started
    # with --inference-path /v1/audio/transcriptions.
    openai_asr_url: str = "http://localhost:8090"
    openai_asr_api_key: str | None = None

    # API Keys (Groq Whisper transcription when ASR_PROVIDER=groq)
    groq_api_key: str | None = None

    # Logging
    log_level: str = "INFO"

    class Config:
        env_file = ".env"


settings = Settings()
