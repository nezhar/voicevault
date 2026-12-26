# VoiceVault

**Voice intelligence platform: transcribe, analyse, and chat with your voice conversations.**

Upload an audio or video file (or submit a URL), and VoiceVault queues it for transcription via your configured ASR provider. Once the transcript is ready, an LLM provider analyses the content and makes it available for interactive chat and summarisation, all from a clean dashboard.

```mermaid
graph LR
    A[Audio / Video] --> B[ASR Provider]
    B --> C[LLM Provider]
    C --> D[Dashboard]
    D --> E[Chat & Analysis]
```

## Features

- Multi-format input: audio files, video files, and URLs (YouTube, Vimeo, SoundCloud, direct links)
- Pluggable ASR provider: Groq (Whisper), self-hosted Whisper, or any OpenAI-compatible transcription endpoint
- Any OpenAI-compatible LLM endpoint: Groq, Cerebras, Nebius, OpenAI, Ollama, and more
- Transcript editor: correct the transcript while the audio plays; every change is kept as an annotation and the corrected text is what chat, summaries and subtitles use
- Entry pages: every entry at its own address, the transcript and player beside chat, summary, details and edit history
- Interactive chat: ask questions about any transcript in natural language
- AI summarisation of conversations and meetings
- Prompt template management for consistent LLM behaviour
- Background processing pipeline with real-time status tracking
- S3-compatible storage: works with any provider or local MinIO
- Flexible authentication: no-login dev mode, shared bearer token, or SSO via any OpenID Connect provider
- Projects: share entries with teammates under owner/editor/viewer roles
- MCP server so AI assistants can list, read, create, upload and chat with entries

## Quick start

**Prerequisites:** Docker, Docker Compose, Git

```bash
git clone https://github.com/nezhar/voicevault.git
cd voicevault
cp .env.example .env
# Edit .env: at minimum set GROQ_API_KEY (or configure an alternative provider)
docker compose up
```

| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |
| MinIO console | http://localhost:9001 |

## Where to go next

| Topic | Page |
|-------|------|
| Run VoiceVault locally or on a server | [Deployment](deployment.md) |
| ASR, LLM, storage and other settings | [Configuration](configuration.md) |
| Auth modes, personal access tokens, capabilities | [Authentication](authentication.md) |
| Single sign-on with ADFS, Keycloak, Entra ID, … | [OIDC / SSO](oidc-setup.md) |
| HTTP endpoints | [REST API](api.md) |
| Connect AI assistants | [MCP server](mcp.md) |
| Services and processing pipeline | [Architecture](architecture.md) |
