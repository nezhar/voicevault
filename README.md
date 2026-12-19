# VoiceVault

**Voice intelligence platform — transcribe, analyse, and chat with your voice conversations.**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

Started as a hackathon project, now developed as an open platform.

**Documentation:** [nezhar.github.io/voicevault](https://nezhar.github.io/voicevault/)

## Demo

https://github.com/user-attachments/assets/7d0a21ce-93de-4f85-bdff-b3ce720539cb

## How It Works

Upload an audio or video file (or submit a URL), and VoiceVault queues it for transcription via your configured ASR provider. Once the transcript is ready, an LLM provider analyses the content and makes it available for interactive chat and summarisation — all from a clean dashboard.

```mermaid
graph LR
    A[Audio / Video] --> B[ASR Provider]
    B --> C[LLM Provider]
    C --> D[Dashboard]
    D --> E[Chat & Analysis]
```

→ [Full architecture and diagrams](docs/architecture.md)

## Features

- Multi-format input: audio files, video files, and URLs (YouTube, Vimeo, SoundCloud, direct links)
- Pluggable ASR provider: Groq (Whisper), Cohere Transcribe, Deepgram, ElevenLabs Scribe, AssemblyAI, Mistral Voxtral, self-hosted Whisper or Voxtral, or any OpenAI-compatible transcription endpoint
- Any OpenAI-compatible LLM endpoint: Groq, Cerebras, Nebius, OpenAI, Ollama, and more
- Interactive chat — ask questions about any transcript in natural language
- AI summarisation of conversations and meetings
- Prompt template management for consistent LLM behaviour
- Background processing pipeline with real-time status tracking
- S3-compatible storage — works with any provider or local MinIO
- Flexible authentication: no-login dev mode, shared bearer token, or SSO via any OpenID Connect provider (ADFS, Keycloak, Entra ID, …)
- Projects — share entries with teammates under owner/editor/viewer roles

## Quick Start

**Prerequisites:** Docker, Docker Compose, Git

```bash
git clone https://github.com/nezhar/voicevault.git
cd voicevault
cp .env.example .env
# Edit .env — at minimum set GROQ_API_KEY (or configure an alternative provider)
# Uses published images from ghcr.io/nezhar/voicevault by default; add --build to rebuild locally.
docker compose up
```

Published service images are available from GitHub Container Registry:

| Service | Image |
|---------|-------|
| Frontend | `ghcr.io/nezhar/voicevault/voicevault-ui:latest` |
| API | `ghcr.io/nezhar/voicevault/voicevault-api:latest` |
| Worker | `ghcr.io/nezhar/voicevault/voicevault-worker:latest` |

Pull them directly with `docker compose pull`, or pin `VERSION` in `.env` to a release tag such as `0.5.0`. `latest` is the most recent release and `next` tracks the `main` branch. The images are built for `linux/amd64` and `linux/arm64`.

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |
| MinIO console | http://localhost:9001 |

→ [Production deployment](docs/deployment.md)

## Configuration

Both ASR and LLM providers are pluggable — choose what fits your setup. Provider-specific API keys are listed in [docs/configuration.md](docs/configuration.md).

| Variable | Default | Description |
|----------|---------|-------------|
| `ASR_PROVIDER` | `groq` | ASR backend: `groq`, `whisper_asr`, `openai`, `cohere`, `deepgram`, `elevenlabs` or `assemblyai` |
| `ASR_MODEL` | _(provider default)_ | Model name as the provider expects it |
| `LLM_BASE_URL` | — | OpenAI-compatible endpoint, e.g. `https://api.groq.com/openai/v1` |
| `LLM_API_KEY` | _(empty)_ | Key for that endpoint; leave empty for keyless local servers |
| `LLM_MODEL` | — | Model name as the endpoint expects it |
| `AUTH_MODE` | _(derived)_ | `none`, `token`, or `oidc` (SSO) — see [docs/oidc-setup.md](docs/oidc-setup.md) |
| `ACCESS_TOKEN` | _(empty)_ | Bearer token for `token` mode — leave empty to disable |
| `S3_ENDPOINT_URL` | — | S3-compatible endpoint (MinIO, AWS, DigitalOcean, …) |
| `S3_ACCESS_KEY` | — | S3 access key |
| `S3_SECRET_KEY` | — | S3 secret key |

→ [Full configuration reference](docs/configuration.md) · [`.env.example`](.env.example)

## API

| Group | Endpoints |
|-------|-----------|
| Entries | upload file, submit URL, create from transcript, list, get, update status, archive, delete, move to project |
| Projects | create, list, update, delete, manage members (owner/editor/viewer) |
| Chat & Analysis | chat with transcript, generate summary |
| Prompt Templates | list; create, update, delete (admins only) |
| Auth | config, current user, logout, OIDC login/callback |
| System | health check, API info |

→ [Full API reference](docs/api.md) · [Interactive docs](http://localhost:8000/docs)

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18 + TypeScript + Vite + Tailwind CSS |
| Backend | FastAPI + SQLAlchemy + PostgreSQL |
| Workers | Python + yt-dlp + FFmpeg |
| ASR Providers | Groq (Whisper), Cohere Transcribe, Deepgram, ElevenLabs Scribe, AssemblyAI, Mistral Voxtral, self-hosted Whisper or Voxtral, OpenAI-compatible endpoints |
| LLM Providers | Any OpenAI-compatible API (Groq, Cerebras, Nebius, OpenAI, Ollama, …) |
| Storage | PostgreSQL 17, S3-compatible object storage |
| Infrastructure | Docker Compose |

## Contributing

Follow existing code patterns and use conventional commits. Open issues and pull requests via GitHub.

## License

MIT — see [LICENSE](LICENSE).

## MCP access

An optional PAT-authenticated MCP endpoint is available at `/mcp`.
See [MCP setup, tools, and client examples](docs/mcp.md).
