import json
import os
from enum import Enum
from urllib.parse import urlsplit

from typing import Any

from loguru import logger
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings

from app.core.model_options import ModelOption, parse_model_options, with_default


class AuthMode(str, Enum):
    NONE = "none"
    TOKEN = "token"
    OIDC = "oidc"


class Settings(BaseSettings):
    # Database
    database_url: str = (
        "postgresql://voicevault_user:your_password_here@localhost:5432/voicevault"
    )

    # LLM Configuration: any OpenAI-compatible chat completions endpoint.
    # No defaults - validate_llm_settings() fails startup when these are unset.
    llm_base_url: str | None = None  # e.g. https://api.groq.com/openai/v1
    llm_api_key: str | None = None  # optional: keyless local servers (Ollama)
    llm_model: str | None = None
    # Optional tuning. Unset keeps the built-in reply limits (1024 tokens for
    # chat, 512 for summaries); reasoning models need far more because their
    # thinking counts against the same limit.
    llm_max_tokens: int | None = Field(default=None, gt=0)
    # JSON object merged into every chat completions request body, for
    # endpoint-specific options such as
    # {"chat_template_kwargs": {"enable_thinking": false}} (Qwen3 on vLLM).
    llm_extra_body: dict[str, Any] | None = None
    # Seconds to wait for a complete reply (replies are not streamed, so this
    # covers thinking too). Unset keeps the built-in 120 s.
    llm_timeout: float | None = Field(default=None, gt=0)
    # Models users may pick per chat or summary besides LLM_MODEL (comma-separated
    # ids, or a JSON array of ids or {"id", "label", "description"} objects; see
    # app/core/model_options.py). Unset: LLM_MODEL only, no choice offered.
    llm_models: str | None = None
    # The ASR worker's default model (empty: the provider's own default) and the
    # models users may pick per upload, same format. The worker reads the same two
    # variables; the API only offers and checks the choice.
    asr_model: str | None = None
    asr_models: str | None = None
    # Long transcripts: a chat or summary over a transcript above the chunk
    # size is answered by map-reduce over overlapping sections instead of one
    # request. Sizes are estimated tokens (about 4 characters each).
    chat_chunk_size: int = Field(default=8000, ge=500)
    chat_chunk_overlap: int = Field(default=300, ge=0)
    summary_chunk_size: int = Field(default=8000, ge=500)
    summary_chunk_overlap: int = Field(default=300, ge=0)
    # Summarise every new entry once its transcript is ready, without waiting
    # for POST /summary. Off by default: it costs an LLM request per entry.
    summary_on_ready: bool = False

    @model_validator(mode="after")
    def _overlap_below_half_the_chunk(self):
        for task in ("chat", "summary"):
            size = getattr(self, f"{task}_chunk_size")
            overlap = getattr(self, f"{task}_chunk_overlap")
            if overlap * 2 > size:
                name = task.upper()
                raise ValueError(
                    f"{name}_CHUNK_OVERLAP ({overlap}) must be at most half of "
                    f"{name}_CHUNK_SIZE ({size})",
                )
        return self

    @model_validator(mode="after")
    def _model_lists_parse(self):
        # Fails at startup rather than on the first request that offers a choice.
        parse_model_options(self.llm_models, "LLM_MODELS")
        parse_model_options(self.asr_models, "ASR_MODELS")
        return self

    @property
    def llm_model_options(self) -> list[ModelOption]:
        return with_default(
            parse_model_options(self.llm_models, "LLM_MODELS"),
            self.llm_model,
        )

    @property
    def asr_model_options(self) -> list[ModelOption]:
        return with_default(
            parse_model_options(self.asr_models, "ASR_MODELS"),
            self.asr_model,
        )

    # Authentication
    access_token: str | None = None  # Global access token (token mode)
    auth_mode: AuthMode | None = None  # none | token | oidc; derived when unset

    @field_validator(
        "auth_mode",
        "llm_base_url",
        "llm_api_key",
        "llm_model",
        "llm_max_tokens",
        "llm_timeout",
        "llm_models",
        "asr_model",
        "asr_models",
        mode="before",
    )
    @classmethod
    def _blank_value_is_unset(cls, value):
        # docker compose forwards unset variables as empty strings, and a
        # value made up of only whitespace (e.g. a stray newline from a
        # secrets manager) is just as unset in practice - both should
        # become None rather than survive as a truthy string that later
        # reaches something like AsyncOpenAI(base_url="   "). auth_mode may
        # be passed an AuthMode enum member (this runs in mode="before"),
        # so only strings are stripped.
        if isinstance(value, str):
            value = value.strip()
        return None if value == "" else value

    @field_validator("llm_extra_body", mode="before")
    @classmethod
    def _parse_extra_body(cls, value):
        # pydantic-settings already decodes valid JSON; a string arriving here
        # failed that, most often a Python dict repr ('single quotes', True)
        # rendered by a deployment template.
        if not isinstance(value, str):
            return value
        value = value.strip()
        if value == "":
            return None
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            raise ValueError(
                "LLM_EXTRA_BODY must be a JSON object: double quotes around keys "
                "and strings, lowercase true/false, e.g. "
                '{"chat_template_kwargs": {"enable_thinking": false}}',
            ) from None

    # MCP is opt-in and always PAT-only, including AUTH_MODE=none.
    mcp_enabled: bool = False
    mcp_allowed_hosts: str = "localhost,localhost:*,127.0.0.1,127.0.0.1:*"

    @property
    def mcp_allowed_hosts_list(self) -> list[str]:
        hosts = [
            host.strip() for host in self.mcp_allowed_hosts.split(",") if host.strip()
        ]
        if self.public_base_url:
            hosts.append(urlsplit(self.public_base_url).netloc)
        return hosts

    # OAuth sign-in for MCP clients: VoiceVault is its own authorization server
    # for /mcp. Active only with MCP on, AUTH_MODE token/oidc and a usable
    # PUBLIC_BASE_URL (https, or http on a loopback host) - see oauth_problem.
    oauth_enabled: bool = True
    # Complete https:// redirect addresses allowed besides loopback ones, e.g.
    # https://claude.ai/api/mcp/auth_callback (comma-separated).
    oauth_redirect_uris: str = ""
    oauth_token_ttl_days: int = 90

    @property
    def oauth_redirect_uris_list(self) -> list[str]:
        return [
            uri.strip() for uri in self.oauth_redirect_uris.split(",") if uri.strip()
        ]

    @property
    def oauth_problem(self) -> str | None:
        """Why OAuth sign-in is off, or None when it is on."""

        if not self.mcp_enabled:
            return "MCP_ENABLED is false"
        if not self.oauth_enabled:
            return "OAUTH_ENABLED is false"
        if self.effective_auth_mode == AuthMode.NONE:
            return "AUTH_MODE=none has no users to approve a sign-in"
        if not self.public_base_url:
            return "PUBLIC_BASE_URL is not set"
        parts = urlsplit(self.public_base_url)
        loopback = parts.hostname in ("localhost", "127.0.0.1", "::1")
        if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
            return "PUBLIC_BASE_URL must be https:// (or http:// on localhost)"
        return None

    @property
    def oauth_active(self) -> bool:
        return self.oauth_problem is None

    # OIDC (required only for AUTH_MODE=oidc)
    oidc_discovery_url: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: str | None = None
    oidc_scopes: str = "openid profile email"
    oidc_claim_subject: str = "sub"
    oidc_claim_email: str = "email"  # ADFS: upn
    oidc_claim_name: str = "name"  # fallback when no given/family parts are present
    oidc_claim_given_name: str = "given_name"  # ADFS: firstname
    oidc_claim_family_name: str = "family_name"  # ADFS: lastname
    # Group names for VoiceVault groups linked to the IdP. ADFS: often "group" or
    # http://schemas.xmlsoap.org/claims/Group
    oidc_claim_groups: str = "groups"
    public_base_url: str | None = None  # e.g. https://voicevault.example.com
    initial_owner_email: str | None = None  # takes over legacy entries on first login
    admin_emails: str = ""  # comma-separated; grants /api/admin access (OIDC only)

    # Sessions & CORS
    session_secret: str | None = None  # signs the OIDC handshake cookie
    session_lifetime_hours: int = 12
    session_cookie_secure: bool = True  # set false only for local HTTP dev
    cors_origins: str = "http://localhost:3000"  # comma-separated

    @property
    def effective_auth_mode(self) -> AuthMode:
        if self.auth_mode is not None:
            return self.auth_mode
        return AuthMode.TOKEN if self.access_token else AuthMode.NONE

    @property
    def cors_origins_list(self) -> list[str]:
        return [
            origin.strip() for origin in self.cors_origins.split(",") if origin.strip()
        ]

    @property
    def admin_emails_list(self) -> list[str]:
        """Normalised to match how User.email is stored (stripped, lowercased)."""

        return [
            email.strip().lower()
            for email in self.admin_emails.split(",")
            if email.strip()
        ]

    # File Storage
    upload_dir: str = "uploads"
    max_upload_size: int = 2 * 1024 * 1024 * 1024  # 2GB (chunking allows large files)
    max_file_size: int = (
        26214400  # This gets overridden by MAX_FILE_SIZE env var (25MB chunk limit)
    )
    # Upload links (POST /api/entries/upload-sessions, used by the MCP upload_file
    # tool): single use, valid for this many minutes before the upload starts.
    upload_session_ttl_minutes: int = 60

    # Maintenance
    # Fills in consumption metrics for entries predating them, in the
    # background on startup. Idempotent; set false to run it only by hand.
    backfill_metrics_on_startup: bool = True

    # S3 Configuration
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_name: str = "voicevault"

    # Supported file types (with audio conversion to MP3 for Groq compatibility)
    # FFmpeg can convert most audio/video formats to MP3 for Groq processing
    supported_audio_formats: list[str] = [
        "mp3",
        "wav",
        "m4a",
        "flac",
        "aac",
        "ogg",
        "wma",
    ]
    supported_video_formats: list[str] = [
        "mp4",
        "avi",
        "mov",
        "mkv",
        "webm",
        "mpeg",
        "mpg",
    ]

    # Processing
    processing_timeout: int = 3600  # 1 hour

    # Development
    debug: bool = False
    log_level: str = "info"

    class Config:
        env_file = ".env"


settings = Settings()


# ACCESS_TOKEN values printed in this repository: everybody knows them
PUBLISHED_ACCESS_TOKENS = {
    "your-secure-token-here-make-it-long-and-random",
    "your_secure_token_here",
    "VoiceVault2025-prod-token-x8k9m2n4p7q1",
    "hackathon-demo-access-2025-secure-key",
    "enterprise-voice-vault-access-token-2025",
    "secure-token-here",
    "your-token",
}
# Failed logins are logged but not limited, so the token itself has to be unguessable
MIN_ACCESS_TOKEN_LENGTH = 20


def validate_auth_settings() -> None:
    """Fail fast on an unsafe ACCESS_TOKEN or incomplete OIDC configuration
    (called on startup)."""

    if settings.effective_auth_mode == AuthMode.TOKEN:
        token = settings.access_token or ""
        if token in PUBLISHED_ACCESS_TOKENS:
            raise RuntimeError(
                "ACCESS_TOKEN is an example from the VoiceVault documentation, which "
                "anybody can read. Set your own, e.g. from: openssl rand -hex 32",
            )
        if len(token) < MIN_ACCESS_TOKEN_LENGTH:
            logger.warning(
                "ACCESS_TOKEN has fewer than {} characters and could be guessed. "
                "Set a longer one, e.g. from: openssl rand -hex 32",
                MIN_ACCESS_TOKEN_LENGTH,
            )

    if settings.effective_auth_mode != AuthMode.OIDC:
        return

    required = {
        "OIDC_DISCOVERY_URL": settings.oidc_discovery_url,
        "OIDC_CLIENT_ID": settings.oidc_client_id,
        "OIDC_CLIENT_SECRET": settings.oidc_client_secret,
        "SESSION_SECRET": settings.session_secret,
        "PUBLIC_BASE_URL": settings.public_base_url,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError(
            f"AUTH_MODE=oidc requires these environment variables: {', '.join(missing)}",
        )


# Retired by the OpenAI-compatible LLM integration, mapped to the variable
# that replaces each. Groq's key is not listed: the ASR worker still uses it.
RETIRED_LLM_VARIABLES = {
    "LLM_PROVIDER": "LLM_BASE_URL",
    "CEREBRAS_API_KEY": "LLM_API_KEY",
    "NEBIUS_API_KEY": "LLM_API_KEY",
    "OLLAMA_BASE_URL": "LLM_BASE_URL",
    "OLLAMA_MODEL": "LLM_MODEL",
}


def validate_llm_settings() -> None:
    """Fail fast on missing or retired LLM configuration (called on startup).

    Both problems are reported in one message so a migration is fixed in a
    single pass instead of one failed restart per variable.
    """

    problems: list[str] = []

    required = {
        "LLM_BASE_URL": settings.llm_base_url,
        "LLM_MODEL": settings.llm_model,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        problems.append(
            f"missing required environment variables: {', '.join(missing)}",
        )

    # Deliberately os.environ, not settings/.env: this catches a retired
    # variable set via the environment (docker compose, shell export). A
    # retired variable left in a .env file is caught earlier and separately
    # - pydantic-settings parses .env itself without writing it into
    # os.environ, and (with extra inputs forbidden) raises ValidationError
    # at Settings() construction, i.e. at import time, before this function
    # ever runs.
    retired = [
        f"{name} (use {replacement})"
        for name, replacement in RETIRED_LLM_VARIABLES.items()
        if os.environ.get(name)
    ]
    if retired:
        problems.append(
            "provider-specific LLM variables are no longer supported, remove: "
            + ", ".join(retired),
        )

    if problems:
        raise RuntimeError(
            "LLM configuration error: "
            + "; ".join(problems)
            + ". Point LLM_BASE_URL at any OpenAI-compatible endpoint, set "
            "LLM_MODEL, and set LLM_API_KEY if the endpoint needs one.",
        )
