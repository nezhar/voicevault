# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

VoiceVault is an enterprise voice intelligence platform for hackathon submission (RAISE2025 - Vultr Track). It transforms voice conversations into actionable insights using AI/ML with enterprise-grade security.

**Core Pipeline**: Audio Upload → ASR Provider (Fast Transcription) → LLM Provider (Intelligent Analysis) → VoiceVault Dashboard → Enterprise Integrations

## System Architecture

### Multi-Service Architecture
The application uses a microservices architecture with 5 containerized services defined in `compose.yml`:

1. **UI Service** (`/ui`): React + TypeScript + Vite frontend served via Nginx on port 3000
2. **API Service** (`/api`): FastAPI backend on port 8000 with SQLAlchemy ORM and Alembic migrations
3. **Download Worker** (`/worker` with `WORKER_MODE=download`): Background service for URL-based content extraction using yt-dlp
4. **ASR Worker** (`/worker` with `WORKER_MODE=asr`): Background service for audio transcription using Groq Whisper
5. **Database**: PostgreSQL 17 with automatic table creation on startup
6. **MinIO**: S3-compatible object storage for development (production uses Vultr Object Storage)

### Worker Architecture Pattern
The `/worker` directory contains a unified worker codebase that runs in two modes:
- **Download Worker**: Polls database for entries with `entry_type='url'` and `status='NEW'`, downloads videos/audio using yt-dlp, extracts audio with FFmpeg, uploads to S3, updates status to `IN_PROGRESS`
- **ASR Worker**: Polls database for entries with `status='IN_PROGRESS'`, downloads audio from S3, transcribes using Groq Whisper API, stores transcript in database, updates status to `READY`

Both workers use the same Docker image but different environment variables to control behavior.

### Entry Status Workflow
Entries progress through these states:
- `NEW` → Entry just created, queued for download worker
- `IN_PROGRESS` → Audio downloaded, queued for ASR worker
- `READY` → Transcript ready, available for chat/analysis
- `COMPLETE` → User marked as finished (optional)

### Database Schema
The primary model is `Entry` in `/api/app/models/entry.py` and `/worker/app/models/entry.py`:
- Uses SQLAlchemy ORM with automatic table creation via `Base.metadata.create_all()` in `app/main.py:15`
- No manual migrations needed - tables auto-created on startup
- Database URL constructed from environment variables via `app/db/database.py`

## Development Commands

### Local Development Setup
```bash
# 1. Copy environment configuration
cp .env.example .env
# Edit .env with your API keys (GROQ_API_KEY is required)

# 2. Start all services with Docker Compose (includes PostgreSQL and MinIO)
docker compose up --build

# 3. Access services
# - Frontend: http://localhost:3000
# - API: http://localhost:8000
# - API Docs: http://localhost:8000/docs
# - PostgreSQL: localhost:5432
# - MinIO Console: http://localhost:9001
```

### Frontend Development (React + TypeScript + Vite)
```bash
cd ui

# Install dependencies
npm install

# Development server with hot reload
npm run dev

# Production build
npm run build

# Preview production build
npm preview

# Component tests (vitest + jsdom) and type check, as in .github/workflows/ui-tests.yml
npm test
npx tsc --noEmit -p tsconfig.json
```

### Backend Development (FastAPI)
```bash
cd api

# Install dependencies
pip install -r requirements.txt

# Run API server directly (without Docker)
# Set DATABASE_URL environment variable first
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Access API documentation
# Swagger UI: http://localhost:8000/docs
# ReDoc: http://localhost:8000/redoc
```

### Worker Development
```bash
cd worker

# Install dependencies
pip install -r requirements.txt

# Run download worker
WORKER_MODE=download DATABASE_URL=postgresql://... python -m app.main

# Run ASR worker
WORKER_MODE=asr DATABASE_URL=postgresql://... python -m app.main

# Run worker tests (no database, S3 or provider needed; HTTP is mocked)
python -m unittest discover -s tests
```

### Documentation Site
```bash
# The site at https://nezhar.github.io/voicevault/ is built from docs/ with Zensical
# (mkdocs.yml); .github/workflows/docs.yml deploys it to GitHub Pages on pushes to main.
# New pages must be added to `nav` in mkdocs.yml.
pip install zensical==0.1.6

# Live preview on http://localhost:8000
zensical serve

# Same build as CI: fails on broken links and other warnings
zensical build --clean --strict
```

### Database Operations
```bash
# The application uses automatic table creation on startup (app/main.py:15)
# No manual migrations required for development

# If using Alembic for schema changes:
cd api

# Create new migration
alembic revision --autogenerate -m "Description of changes"

# Apply migrations
alembic upgrade head

# Rollback migration
alembic downgrade -1

# View migration history
alembic history
```

### Container Images
`.github/workflows/images.yml` builds `ui`, `api` and `worker` for `linux/amd64` and `linux/arm64`
(QEMU) and pushes them to `ghcr.io/nezhar/voicevault/voicevault-{ui,api,worker}` with `GITHUB_TOKEN`:
- Pull requests touching `api/`, `ui/`, `worker/` or the workflow: build only, nothing is pushed
- Push to `main`: `next`
- Published GitHub release `X.Y.Z`: `X.Y.Z`, plus `latest` unless it is a pre-release
- Manual run (`workflow_dispatch`, input `release`): rebuilds an existing release tag, `latest` optional

To release, publish a GitHub release with a new `X.Y.Z` tag on `main`. Each package must grant the
repository write access (package settings → Manage Actions access) for the push to succeed.

### Production Deployment
```bash
# Production uses compose.prod.yml with self-contained containers
# (no volume mounts, code embedded in images)

# Option 1: Build locally and run
docker compose -f compose.prod.yml build
docker compose -f compose.prod.yml up -d

# Option 2: Build and push to registry, then pull on production server
export REGISTRY=fra.vultrcr.com/raise2025/
export VERSION=v1.0.0

# On build machine:
docker compose -f compose.prod.yml build
docker compose -f compose.prod.yml push

# On production server:
docker compose -f compose.prod.yml pull
docker compose -f compose.prod.yml up -d

# View logs
docker compose -f compose.prod.yml logs -f

# Stop services
docker compose -f compose.prod.yml down
```

### Testing and Debugging
```bash
# View service logs
docker compose logs -f api
docker compose logs -f worker-asr
docker compose logs -f worker-download

# Check service status
docker compose ps

# Execute commands inside containers
docker compose exec api python -c "from app.db.database import engine; print(engine.url)"
docker compose exec db psql -U voicevault_user -d voicevault -c "\dt"

# Monitor resource usage
docker stats

# Test API endpoints
curl http://localhost:8000/health
curl http://localhost:8000/api/entries/
```

## Environment Configuration

### Required Environment Variables
```bash
# Core API Keys (REQUIRED)
GROQ_API_KEY=your_groq_api_key          # Whisper transcription; get from console.groq.com

# Database Configuration
POSTGRES_HOST=db                         # Use 'db' for local, managed host for production
POSTGRES_PORT=5432
POSTGRES_DB=voicevault
POSTGRES_USER=voicevault_user
POSTGRES_PASSWORD=secure_password_here

# S3 Storage Configuration
S3_ENDPOINT_URL=http://minio:9000       # Local dev, or https://ewr1.vultrobjects.com for production
S3_ACCESS_KEY=minioadmin                # Local dev credentials
S3_SECRET_KEY=minioadmin
S3_BUCKET_NAME=voicevault

# Provider Configuration
ASR_PROVIDER=groq                        # Options: groq, whisper_asr, openai, cohere, deepgram, elevenlabs, assemblyai
ASR_MODEL=                               # Empty: provider default (Groq: whisper-large-v3-turbo)

# Whisper ASR Webservice Configuration (only needed if ASR_PROVIDER=whisper_asr)
WHISPER_ASR_URL=http://localhost:9000   # whisper-asr-webservice URL (use http://whisper:9000 in Docker Compose)

# LLM Configuration (LLM_BASE_URL and LLM_MODEL are REQUIRED - no defaults; LLM_API_KEY is optional)
# Any OpenAI-compatible chat completions endpoint. Examples:
#   Groq      https://api.groq.com/openai/v1        llama-3.3-70b-versatile
#   Cerebras  https://api.cerebras.ai/v1             llama-3.3-70b
#   Nebius    https://api.tokenfactory.nebius.com/v1 meta-llama/Meta-Llama-3.1-70B-Instruct
#   OpenAI    https://api.openai.com/v1              gpt-4o-mini
#   Ollama    http://localhost:11434/v1              any pulled model, no key needed
#             (use http://ollama:11434/v1 in Docker Compose)
LLM_BASE_URL=https://api.groq.com/openai/v1
# Bearer key for that endpoint; leave empty for keyless local servers (Ollama)
LLM_API_KEY=
LLM_MODEL=llama-3.3-70b-versatile       # name it exactly as the endpoint expects
# Optional: reply token limit (default 1024 chat / 512 summary; reasoning models need more)
LLM_MAX_TOKENS=
# Optional: JSON merged into every request, e.g. {"chat_template_kwargs": {"enable_thinking": false}}
LLM_EXTRA_BODY=
# Optional: seconds to wait for a complete reply, thinking included (default 120)
LLM_TIMEOUT=
# Long transcripts: map-reduce above these sizes (estimated tokens, ~4 chars each)
CHAT_CHUNK_SIZE=8000
CHAT_CHUNK_OVERLAP=300
SUMMARY_CHUNK_SIZE=8000
SUMMARY_CHUNK_OVERLAP=300
# Summarise new entries once READY (API background task, one LLM call per entry)
SUMMARY_ON_READY=false
```

### Optional Authentication

Authentication is selected with `AUTH_MODE` (`none` | `token` | `oidc`). When
`AUTH_MODE` is unset it is derived: `token` if `ACCESS_TOKEN` is set, otherwise
`none` — so existing deployments keep working unchanged.

```bash
# none  -> no login (development); everything belongs to one shared local user
# token -> single shared bearer token (previous behavior)
# oidc  -> SSO via any OpenID Connect provider (ADFS, Keycloak, Entra ID, ...)
AUTH_MODE=

# token mode: access token for basic API authentication
ACCESS_TOKEN=your_secure_token_here
# When set, API requests must include header:
# Authorization: Bearer your_secure_token_here
```

In `token` and `oidc` mode, users can additionally mint scoped personal access
tokens (`vvpat_...`) for API clients - see `docs/authentication.md`. In `oidc`
mode a bearer header that is not a PAT is ignored in favour of the session
cookie, so a browser still carrying a token-mode credential can sign in.

For `oidc` mode (per-user identities, session cookie, Projects sharing) see
`docs/oidc-setup.md`.

### Capabilities, groups and content access
Two independent checks (details: `docs/authentication.md`):
- **Reach** (`app/services/authz.py`): entry owner, or member of the entry's project -
  directly or through a group the project is shared with (`project_group_members`,
  viewer/editor only; owners are always direct). Effective role = highest. Otherwise 404.
- **Capability** (`app/core/capabilities.py`, `app/services/permission_service.py`): 17
  named capabilities (`entries.view|upload|import_url|import_transcript|edit|delete|export|chat|summarize`,
  `projects.create|manage`, `templates.use|manage`, `tokens.create`, `mcp.connect`,
  `admin.view|manage`), granted to users or groups, globally or (project-scoped ones) per
  project. Grants only add: user + their groups + the built-in Everyone group. Admins
  (`ADMIN_EMAILS` / the shared local user) hold everything. Routes call
  `require_capability(request, db, user, cap, project_id)`; 403 names the capability.
- `ROUTE_POLICY` maps every `/api` route and `TOOL_POLICY` every MCP tool; a test fails
  when a route or tool is missing. Unmapped and `Marker.INTERACTIVE` routes are refused
  to PATs, so a new router must be added there.
- Startup seeds Everyone with all but `admin.*`/`templates.manage` (no behaviour change)
  and converts legacy PAT scopes (`entries:read`, ...). Until Everyone exists, users get
  those defaults.
- Groups can link an IdP group; `OIDC_CLAIM_GROUPS` (default `groups`) is reconciled at
  every OIDC login (`GroupService.sync_idp_memberships`), manual members untouched.

## Key Architecture Patterns

### API Service Structure (`/api`)
```
api/
├── app/
│   ├── main.py                 # FastAPI application with lifespan events and CORS
│   ├── api/routes/             # API endpoints
│   │   ├── entries.py          # Entry CRUD, upload, chat endpoints
│   │   └── auth.py             # Bearer token authentication
│   ├── services/               # Business logic layer
│   │   ├── entry_service.py    # Entry management operations
│   │   ├── chat_service.py     # LLM chat via any OpenAI-compatible API
│   │   └── s3_service.py       # S3 file operations
│   ├── models/
│   │   ├── entry.py            # SQLAlchemy Entry model
│   │   └── schemas.py          # Pydantic request/response models
│   ├── db/
│   │   └── database.py         # Database connection and session management
│   └── core/
│       └── config.py           # Environment configuration
├── alembic/                    # Database migrations (optional)
└── requirements.txt            # Python dependencies
```

### Worker Service Structure (`/worker`)
```
worker/
├── app/
│   ├── main.py                 # Worker entry point (checks WORKER_MODE env var)
│   ├── services/
│   │   ├── worker_service.py   # Base worker polling logic
│   │   ├── download_service.py # yt-dlp video/audio download
│   │   ├── asr_service.py      # Transcription orchestration (S3, chunking, timestamps)
│   │   ├── asr_providers/      # One module per ASR provider (Groq, whisper-asr, OpenAI-compatible)
│   │   ├── audio_conversion_service.py  # FFmpeg audio format conversion
│   │   ├── audio_chunking_service.py    # Split large audio files
│   │   ├── database.py         # Database operations
│   │   └── s3_service.py       # S3 file operations
│   └── models/
│       └── entry.py            # SQLAlchemy Entry model (duplicate)
└── requirements.txt            # Python dependencies
```

### Frontend Structure (`/ui`)
```
ui/
├── src/
│   ├── App.tsx                 # Main app component with routing
│   ├── components/             # Reusable React components
│   │   └── ui/                 # Shared kit: Modal, Button/IconButton, ConfirmDialog, Toast, ActionMenu, Badge, Skeleton, EmptyState
│   ├── hooks/                  # useConfirm, useToast, useCan, useRoute
│   ├── services/               # API client functions (axios)
│   └── types/                  # TypeScript type definitions
├── Dockerfile                  # Multi-stage build with Nginx
├── package.json                # Node dependencies
└── vite.config.ts              # Vite build configuration
```

UI building blocks (`ui/src/components/ui/`):
- Every dialog is a `Modal` (headlessui `Dialog`: focus trap, Escape, scroll lock, nesting; bottom sheet
  on phones). Props: `locked` while saving, `closeOnBackdrop={false}` for long unsaved input, `onSubmit`
  + `footer` for forms, `data-autofocus` on the field to focus (React's `autoFocus` loses to headlessui)
- No `window.confirm`/`alert`: `const { confirm, confirmDialog } = useConfirm()`, render `confirmDialog`
  inside the component (so it nests in an open dialog), `if (!(await confirm({...}))) return`
- Feedback and undo: `useToast().show({ message, tone, action: { label: 'Undo', onAction }, onClose })`;
  `ToastProvider` wraps `App` and renders on `<body>`, outside the tree headlessui makes inert. Card
  delete waits `UNDO_DELETE_MS` before the API call (pending ids are filtered from refreshes, flushed on
  `pagehide` with a keepalive fetch and before logout); archive calls the API at once and undoes it
- Entry page (`components/EntryPage.tsx`, route `{kind: 'entry'}` at `/entries/:id` in `useRoute`):
  the card title is a real link (modifier clicks open a tab), its menu items open it at a panel. From
  `lg` (`useMediaQuery`) the transcript sits beside the tabs Chat/Summary/Details/History; narrower,
  Transcript is one more tab. Panels stay mounted (audio and chat survive tab changes): toggle the
  `hidden`/`flex` classes plus the `hidden` attribute, since `.flex` beats `[hidden]`. Panels scroll
  their own box with `utils/scroll.ts`, never `scrollIntoView` (it scrolls the page too). The page
  polls NEW/IN_PROGRESS entries, reports changes to App (`onEntryChanged` keeps the list in step,
  `takenOut` puts back what a page action removed) and hands delete to App's undo flow; App keeps
  the list and its scroll position for the way back
- `ActionMenu` (`ui/Menu.tsx`): a "⋯" `IconButton` (or a custom `trigger`) opening `items`
  (`{label, icon, onSelect, tone: 'danger', disabled}`, `'divider'`, falsy entries dropped; renders
  nothing when empty). Hand-rolled ARIA menu button, not headlessui's `Menu`, which would put
  headlessui into the first download (only the lazy dialogs load it). `Badge` (tones) for pills,
  `Skeleton` blocks while loading, `EmptyState` (icon, title, description, action) for empty lists
- Shell: `AppHeader` holds the search (on every page; elsewhere it goes back to the last list
  through App's guarded `go`; `/` or Ctrl/⌘K focus it, phones open it from an icon), "New entry"
  and the account menu (API tokens, Admin, Settings, Log out). The sidebar only lists views and
  projects and sticks below the header. `EntryCard`: the title link covers the card, every action
  is in its `ActionMenu`; it shows `EntryProgress` (Queued → Downloading → Transcribing from
  status, `source_type` and `has_audio`) while processing, a badge only for ERROR/COMPLETE,
  `duration_seconds`, language, speakers and `summaryPreview` (else the transcript's start)
- Design tokens in `tailwind.config.js`: `primary` (full scale), `danger`, `success`, `warning`, radii
  `rounded-control` / `rounded-card` / `rounded-dialog`; use these rather than raw palette colours

### AI Provider Integration
The system uses dynamic provider initialization:

**ASR Service** (`/worker/app/services/asr_service.py` + `/worker/app/services/asr_providers/`):
- `ASR_PROVIDER` selects a provider class from `asr_providers.PROVIDERS`: `groq` (Groq cloud API),
  `whisper_asr` (self-hosted whisper-asr-webservice), `openai` (any `POST /v1/audio/transcriptions` server,
  incl. Mistral Voxtral and vLLM; `OPENAI_ASR_TIMESTAMPS` sets `timestamp_granularities[]`, `none` = plain `json`),
  `cohere` (Cohere Transcribe; word timestamps only, `language=auto` when the entry has none),
  `deepgram` (`/v1/listen` with the raw MP3; paragraph sentences become segments),
  `elevenlabs` (Scribe; word timestamps only, spacing and audio event tokens dropped)
  or `assemblyai` (upload, transcript job, polling; sentences become segments, transcript deleted afterwards)
- A provider only implements `transcribe(file, language) -> (text, words, segments)` and `health_check()`
  (optionally `validate_request(language)`, checked before download and chunking), and sets `name`, `default_model` (used when `ASR_MODEL` is empty), `default_max_upload_bytes`
  and, when the API caps the audio length, `default_max_duration_seconds`
  (`asr_providers/base.py`; shared helpers `normalize_word`, `normalize_segment`, `parse_whisper_json`).
  New provider: own module, `ASRProvider` enum value in `app/core/config.py`, entry in `PROVIDERS`,
  env vars passed to `worker-asr` in both compose files, tests in `worker/tests`
- `ASRService` downloads from S3, splits files above the provider's upload or duration limit into
  chunks and shifts chunk timestamps. Size: `ASR_MAX_FILE_SIZE` if set (0 = no size check), else the
  provider's `default_max_upload_bytes` (Groq: `MAX_FILE_SIZE`, 25 MB; self-hosted: none). Duration:
  `ASR_MAX_DURATION` (seconds, 0 = no check), else `default_max_duration_seconds` (AssemblyAI 10 h,
  ElevenLabs 15 h; probed with ffprobe only when a limit applies)
- Speakers: `ASR_DIARIZE=true` keeps an optional `speaker` on words and segments. Only providers with
  `supports_diarization` (`whisper_asr`: sends `diarize=true`, needs `ASR_ENGINE=whisperx` and `HF_TOKEN`
  on the server) get it; `ASRService._transcribe_sync` renames labels to `S1`, `S2`, ... with
  `label_speakers` and strips them otherwise, so with the setting off nothing changes. The chunk merge
  drops speakers. The API omits `speaker` when unset (`TranscriptWord`/`TranscriptSegment` serializer)
- Automatically converts audio to MP3 for compatibility

**LLM Service** (`/api/app/services/chat_service.py`):
- One `openai.AsyncOpenAI` client pointed at `LLM_BASE_URL` with `LLM_API_KEY` and `LLM_MODEL`
- Works with any OpenAI-compatible chat completions API (Groq, Cerebras, Nebius, OpenAI, Ollama, vLLM, ...)
- Keyless local servers get a placeholder bearer because the SDK requires a non-None key
- Optional `LLM_MAX_TOKENS` overrides the reply limits, `LLM_TIMEOUT` the 120 s reply wait (no retries), and `LLM_EXTRA_BODY` (JSON object) is merged into every request; a reply with no text raises an error naming `finish_reason`
- `validate_llm_settings()` in `app/core/config.py` fails startup when `LLM_BASE_URL` or `LLM_MODEL` is unset, and also when a retired variable (`LLM_PROVIDER`, `CEREBRAS_API_KEY`, `NEBIUS_API_KEY`, `OLLAMA_*`) is present in the API process's own environment — a shell export or an orchestrator that passes through the whole environment, but not Docker Compose, which only forwards the variables named in the `api` service's `environment:` list
- Used for interactive chat with transcripts; context window includes full transcript + conversation history
- Long transcripts (above `CHAT_CHUNK_SIZE` / `SUMMARY_CHUNK_SIZE`): `chunking_service.split_transcript` cuts
  overlapping sections (sentence, else word boundary, always past the overlap's midpoint so it never crawls),
  `map_reduce_service.map_chunks` reads them 4 at a time (one retry; a failure becomes a "could not be analysed"
  note, all failing raises) and `collapse` merges notes until they fit (groups packed within the budget,
  separators counted; neighbours that never fit together are paired anyway). Chat first rewrites a follow-up into a
  standalone question. The final call uses the stored system prompt with the notes as `{transcript}`
  (`render_prompt_body(..., transcript=notes)`); routes pass the raw prompt body (`get_prompt`), not a rendered one
- `SUMMARY_ON_READY=true`: `create_entry` and `requeue_for_transcription` set `entries.summary_pending`;
  `app/services/summary_on_ready.py` (started in the API lifespan) claims READY entries with a conditional update,
  summarises them and clears the flag. The summary is written only `WHERE transcript` still equals the one
  summarised. No retry; `POST /summary` always regenerates (no cache)

### Model selection
- `LLM_MODELS` / `ASR_MODELS` (API; `ASR_MODELS` also `worker-asr`): comma-separated ids or a JSON array of
  ids / `{"id", "label", "description"}` (`app/core/model_options.py`, copied to the worker); parsed at
  startup. `LLM_MODEL` / `ASR_MODEL` are the defaults and always allowed (`settings.*_model_options`)
- Requests name a model: `model` (`LlmModelField`: `ChatRequest`, `SummaryRequest`), `asr_model`
  (`AsrModelField`: `EntryCreate`, `UploadSessionCreate`, `EntryMetadataUpdate` only with
  `regenerate_transcript`; upload form via `check_asr_model`). Outside the list: 422, nothing queued
- `ChatService(model=...)` uses it for every call of a chat/summary; `ChatResponse`/`SummaryResponse.model`
  name it, `entries.summary_model` stores it (also `summary_on_ready`)
- `entries.asr_model` is the request (NULL = default); the worker's `ASRService.provider_for` returns
  `provider.with_model(model)` (shallow copy, shared HTTP client; providers read `self.model` per call)
  or, for a model missing from its `ASR_MODELS`, the default with a warning, and records
  `transcription_provider` / `transcription_model` (`provider.model_used`: None for a provider with
  `sends_model = False`, i.e. whisper_asr, whose server picks the model; `provider_for` keeps the default). `requeue_for_transcription(asr_model=)` clears both
  and `summary_model`
- MCP: `list_models`; `model` / `asr_model` on the chat, summary, upload, URL and metadata tools
- UI: `useModels` (`ui/src/hooks/useModels.ts`) loads `GET /api/models` once per page;
  `useModelPreference('llm'|'asr')` keeps the pick in localStorage (`voicevault.model.*`), falling back
  to the default for a model no longer offered; `ModelSelect` shows only with a real choice
  (`hasModelChoice`: several options, or one besides a null ASR default). `ChatPanel`, `SummaryPanel`,
  `EntryForm` and the regenerate box of `EntryMetadataModal` use it; `utils/models.ts:transcribedWith`
  labels the transcript (entry page Details tab)

### Transcript Editing
- Lines (`app/services/transcript_lines.py`) always come from the ASR output: segments, else
  words grouped like the player, else plain text cut at sentences (≤300 chars, longer sentences
  cut at spaces, no timecodes),
  so a line's index never changes while the transcript exists
- `app/services/transcript_edit_service.py`: an edit appends a `TranscriptAnnotation` row (never
  rewritten; revert = edit back to the ASR text). The first edit copies the ASR output to
  `entries.original_transcript*`; `transcript`, `transcript_segments` and `transcript_words` then hold
  the final version (edited words timed across their line), so chat, summaries, SRT, search and MCP
  need no changes. Reverting the last edit restores the ASR columns exactly
- `requeue_for_transcription` and a status change to `NEW`/`IN_PROGRESS` call `forget_edits`:
  annotations stay, `active=false`, as memory of past corrections
- `word_changes` (`transcript_lines.py`) diffs word tokens (punctuation separate) into
  `{from, to}`; `correction_memory` merges them across entries as reusable corrections
- MCP: `read_transcript_lines`, `edit_transcript_lines` (batch, `expected_text` required),
  `replace_in_transcript` (`dry_run`, `start_line` cursor), `list_transcript_edits`, `list_transcript_corrections`;
  each changed line is one REST `PUT`, so one annotation (docs/mcp.md "Correcting transcripts")
- UI: edit mode of `TranscriptView` on the entry page (save on blur/Enter, Ctrl+Enter for plain
  text, Esc undoes, 409 shows the other version); "Done editing" and leaving the page (`leaveGuardRef`:
  App's `go`, and `useRoute(guard)` for Back/Forward, which goes back to the page with `history.go`
  while it asks, using `vvPosition` in `history.state`) wait for running saves and ask before dropping
  failed ones; the page re-fetches the entry after each save. `HistoryPanel` lists `GET .../annotations`

### S3 Storage Pattern
Both API and workers use S3-compatible storage (`s3_service.py`):
- **Development**: MinIO running in Docker (compose.yml)
- **Production**: Vultr Object Storage or any S3-compatible provider
- **File Structure**: `{bucket}/{entry_id}/original.{ext}` and `{bucket}/{entry_id}/audio.mp3`
- **Presigned URLs**: Not currently used (direct S3 access from backend)

### Database Connection Pattern
All services construct `DATABASE_URL` from environment variables:
```python
DATABASE_URL = f"postgresql://{POSTGRES_USER}:{POSTGRES_PASSWORD}@{POSTGRES_HOST}:{POSTGRES_PORT}/{POSTGRES_DB}"
```
- **Development**: Uses `db` service in Docker Compose
- **Production**: Uses managed PostgreSQL (set `POSTGRES_HOST` to external host)
- **Automatic Migration**: Tables created on API startup via `Base.metadata.create_all()`

### Authentication Pattern
`get_current_user` (`app/core/auth.py`) resolves, by `AUTH_MODE`, the shared local user
(`none`, or `token` with `ACCESS_TOKEN`), an OIDC session cookie, or a PAT (every mode).
Capabilities and content reach are then checked per route - see "Capabilities, groups
and content access" above.

## API Endpoints Reference

### Entry Management
- `POST /api/entries/upload` - Upload file (multipart/form-data)
- `POST /api/entries/url` - Create entry from URL (JSON: `{"url": "..."}`)
- `GET /api/entries/` - List entries with pagination (`?skip=0&limit=50`)
- `GET /api/entries/{id}` - Get entry details including transcript
- `GET /api/entries/{id}/subtitles?format=srt` - Download transcript as an `.srt` file built from ASR timestamps (`app/services/subtitle_service.py`); 404 when the entry has no timestamps
- `GET /api/entries/{id}/transcript/lines` - Editable lines; `PUT .../transcript/lines/{index}` (`text`, optional `expected_text` → 409 when stale) edits one; `GET /api/entries/{id}/annotations` - every edit, newest first, with word `changes`
- `GET /api/entries/corrections` - Correction memory: word changes of each line's last edit across viewable entries (`viewable_entries_filter`), merged and ranked by count (`?project_id=&search=&limit=`)
- `DELETE /api/entries/{id}` - Delete entry and S3 files
- `PUT /api/entries/{id}/status` - Update entry status

### Upload Links
Single-use links behind the MCP `upload_file` tool (`app/api/routes/uploads.py`,
`app/services/upload_session_service.py`). Built from `PUBLIC_BASE_URL`; valid for
`UPLOAD_SESSION_TTL_MINUTES` (default 60). The entry is only created once the bytes arrive.
- `POST /api/entries/upload-sessions` - Create a link (`entries:write`); the `vvupl_...` token is returned once
- `GET /api/entries/upload-sessions/{id}` - Link state for its owner (`entries:read`)
- `PUT /api/uploads/{id}` - Raw-body upload authenticated only by `Authorization: Bearer vvupl_...`; `GET` returns
  details for the public `/upload#<id>.<token>` page. Deliberately absent from `_PAT_SCOPES`: it never calls
  `get_current_user`, and re-checks the creator's PAT, account and project role at upload time
- Both upload paths share `app/services/upload_service.py:ingest_upload`

### Processing Callbacks
Uploads (form fields), upload links and `POST /api/entries/url` take optional `callback_url` and
`callback_secret` (`app/core/callbacks.py` validates them; stored on `entries`/`upload_sessions`,
never returned). The worker's `EntryService` hands an entry that becomes READY or ERROR to
`app/services/callback_service.py`, which POSTs `entry.ready`/`entry.error` in the background:
Standard Webhooks headers (`webhook-id`, `webhook-timestamp`, `webhook-signature` with the secret),
no redirects, retries after 10 s / 1 min / 5 min (network errors, 5xx, 408/425/429), in memory only.
Unless `CALLBACK_ALLOW_PRIVATE_NETWORKS=true`, every resolved address must be public and the request
goes to the checked IP (original Host header and TLS name), bypassing `HTTP(S)_PROXY`; URL imports
do the same per redirect (`DOWNLOAD_ALLOW_PRIVATE_NETWORKS`, `worker/app/services/public_network.py`). Docs: `docs/api.md#processing-callbacks`

### Chat & Analysis
- `POST /api/entries/{id}/chat` - Chat with transcript (JSON: `{"message": "..."}`)
  - Returns AI response using configured LLM provider
  - Maintains conversation context
  - `Accept: text/event-stream` returns server-sent events instead: `progress` (`map` done/total, `reduce`),
    then `answer` or `error`, with `: keep-alive` comments every 15 s; the UI uses it (fetch, not axios)
- `POST /api/entries/{id}/summary` - Generate and store a summary (always regenerated); optional body `{"model": ...}`
- `GET /api/models` - The LLM/ASR models a request may name, with defaults (see "Model selection")

### Projects & Sharing
- `POST /api/projects/` - Create project (creator becomes owner)
- `GET /api/projects/` - List own projects with role/member/entry counts
- `GET /api/projects/{id}` - Project details incl. members
- `PUT /api/projects/{id}` / `DELETE /api/projects/{id}` - Owner only
- `POST /api/projects/{id}/members` - Add member by email (owner only)
- `PUT|DELETE /api/projects/{id}/members/{user_id}` - Manage members / leave
- `PUT /api/entries/{id}/project` - Move entry into/out of a project
- `GET /api/projects/{id}/preview` - Permalink landing data (name, owners, your access state)
- `POST|DELETE /api/projects/{id}/access-requests[/{rid}]` - Request or cancel access (OIDC mode)
- `GET /api/projects/{id}/access-requests` - Owner: list requests (`?status=pending|approved|denied|all`)
- `POST /api/projects/{id}/access-requests/{rid}/approve|deny` - Owner: decide, with a role
- `GET /api/auth/config|me`, `POST /api/auth/logout`, `GET /api/auth/oidc/login|callback`

### Personal Access Tokens
Scoped bearer credentials (`Authorization: Bearer vvpat_...`) that act as their owning
user in every auth mode. Managing them requires an interactive login (session or shared
token), never a PAT. `permissions` holds capability names (old scope names are accepted
and converted); optional `project_ids` limits the token to projects (then no private
entries). A token is intersected with its owner's current capabilities on every request.
`source` is `manual` or `oauth` (issued to an MCP client).
- `POST /api/auth/pats` - Create for yourself (`name`, `permissions`, optional `project_ids`, optional future `expires_at`; needs `tokens.create`, only capabilities you hold); the secret is returned once. Nobody can mint a token for another user
- `GET /api/auth/pats` - Own token metadata
- `PATCH /api/auth/pats/{id}` - Rename / change expiry of an own active token (409 for expired or revoked; permissions are immutable)
- `DELETE /api/auth/pats/{id}` - Revoke own token

### Prompt Templates
One global collection of reusable chat prompts. Listing needs `templates.use`, the
configurator `templates.manage` (admins hold it; 404 otherwise):
- `GET /api/prompt-templates/` - List (`?active_only=true`); without `templates.manage`
  always the active set
- `POST /api/prompt-templates/` - Create (`templates.manage`, 404 otherwise)
- `PUT /api/prompt-templates/{id}` - Update (`templates.manage`, 404 otherwise)
- `DELETE /api/prompt-templates/{id}` - Delete (`templates.manage`, 404 otherwise)

### System Prompts
The editable system prompts of the chat (`chat`) and summary (`summary`) LLM calls
(`app/services/system_prompt_service.py`, table `system_prompts`, seeded with
`DEFAULT_PROMPTS` on startup). Placeholders `{entry_title}`, `{transcript}`, `{speakers}`
and `{additional_context}` are filled per entry; a summary also gets the transcript as
the user message. `validate_prompt_body` refuses (422, string `detail`) a blank body, an
unknown placeholder, an unmatched brace and a chat prompt without `{transcript}`. All
routes need `templates.manage` (404 otherwise):
- `GET /api/system-prompts/` - Both prompts
- `PUT /api/system-prompts/{task}` - Replace the body (`{"body": "..."}`)
- `POST /api/system-prompts/{task}/reset` - Restore the default

The UI offers "Settings" in the account menu, and the settings modal (prompt templates and
system prompts) only when `/api/auth/me` lists `templates.manage` in `capabilities`.

### Admin
In `none`/`token` mode the single shared local user is the admin, so this works with no
extra configuration. In `oidc` mode the caller's email must appear in `ADMIN_EMAILS`
(comma-separated), or the user is granted `admin.view` (reads) / `admin.manage`
(writes); everyone else gets 404, never 403 - including a PAT whose owner may not see
the area. Changing `ADMIN_EMAILS` requires an API restart. `GET /api/admin/stats`
and `GET /api/admin/users` accept a PAT with `admin.view`; everything else here
requires an interactive login, and a PAT is refused there while its token is resolved,
so a denied probe never lands in `last_used_at`.
- `GET /api/admin/stats` - Platform totals: users (total/active 30d/new 30d), entries by status and source, archived count, storage bytes, duration seconds, words, projects, `entries_missing_metrics`, `entries_unassigned`
- `GET /api/admin/users` - Per-user consumption (`?skip=0&limit=50&sort=storage_bytes&order=desc`)
  - `sort`: `entry_count|storage_bytes|duration_seconds|word_count|email|created_at` (anything else returns 400)
- `PATCH /api/admin/users/{id}/active` - Activate/deactivate; deactivating revokes the user's PATs and sessions in the same transaction
- `GET /api/admin/pat-users?search=` - User search for the token page (LIKE metacharacters are matched literally)
- `GET /api/admin/pats` - All tokens, paginated (`user_id`, `name`, `status=active|expired|revoked`)
- `DELETE /api/admin/pats/{id}` - Revoke any user's token (`admin.manage`)
- `GET|POST /api/admin/groups`, `GET|PUT|DELETE /api/admin/groups/{id}` - Groups incl. `idp_group` (Everyone: no rename/delete)
- `POST /api/admin/groups/{id}/members` (`email`), `DELETE .../members/{user_id}` - Manual members
- `GET|PUT /api/admin/grants?user_id=|group_id=` - A subject's grants (`[{capability, project_id}]`), PUT replaces all
- `GET /api/admin/users/{id}/effective` - Effective capabilities with sources and groups
- `GET /api/admin/projects?search=` - Project names for per-project grants

### Groups and capabilities (non-admin)
- `GET /api/capabilities` - Catalog with routes and MCP tools per capability
- `GET /api/groups/?search=` - Group picker for project owners (`projects.manage`)
- `POST /api/projects/{id}/groups`, `PUT|DELETE /api/projects/{id}/groups/{group_id}` - Share a project with a group (viewer/editor)

### MCP OAuth sign-in
VoiceVault is the OAuth authorization server for `/mcp` (`app/mcp/oauth_provider.py`,
`app/services/oauth_service.py`, SDK routes mounted by `install_oauth` in
`app/mcp/server.py`). Active only with `MCP_ENABLED`, `OAUTH_ENABLED`, `AUTH_MODE`
token/oidc and an https (or loopback http) `PUBLIC_BASE_URL`. Issuer
`<PUBLIC_BASE_URL>/api/oauth`; metadata at `/.well-known/oauth-*` (nginx forwards it).
An approved sign-in yields a PAT with `source=oauth`, valid `OAUTH_TOKEN_TTL_DAYS`,
no refresh tokens. Non-loopback redirect URIs must be listed in `OAUTH_REDIRECT_URIS`.
- `GET /api/oauth/requests/{id}`, `POST .../approve|deny` - Consent page API (interactive, `mcp.connect`, capabilities ⊆ own); UI route `/oauth/consent#<id>`

### System
- `GET /api/` - API info
- `GET /api/health` - Health check
- `GET /api/docs` - Swagger UI
- `GET /api/redoc` - ReDoc documentation

## Common Troubleshooting

### Workers Not Processing Entries
```bash
# Check worker logs for errors
docker compose logs -f worker-download
docker compose logs -f worker-asr

# Verify database connectivity
docker compose exec worker-download python -c "from app.services.database import get_connection; print('DB OK')"

# Check S3 connectivity
docker compose exec worker-asr python -c "from app.services.s3_service import s3_client; s3_client.list_buckets()"
```

### YouTube Download Errors
- YouTube may require authentication cookies (see `docs/youtube-authentication.md`)
- Alternative: Use Vimeo, SoundCloud, or direct file uploads
- Error appears as "Sign in to confirm you're not a bot" in worker logs

### Audio Transcription Failures
- Groq API has 25MB file limit (100MB for dev tier with `GROQ_API_KEY`)
- Worker automatically chunks large files but may still fail
- Check ASR worker logs for API errors
- Verify `GROQ_API_KEY` is set correctly

### Database Migration Issues
- Tables are created automatically on API startup
- If using Alembic migrations: ensure versions match between code and database
- Reset development database: `docker compose down -v` (destroys data)

### Admin Dashboard Returns 404
- In `none`/`token` mode the shared local user is the admin, so a 404 there means the
  acting user is not the system user - typically a database that once ran in `oidc`
  mode, whose real user rows are not admins in the new mode
- In `oidc` mode the signed-in user's email must appear in `ADMIN_EMAILS`
  (comma-separated, matched case-insensitively)
- `ADMIN_EMAILS` is read at startup: `docker compose restart api` after changing it

### Admin Dashboard Shows Incomplete Totals
The API backfills these automatically on startup, in a background thread, so a
`docker compose restart api` is usually enough - watch for the
`Startup metrics backfill:` log line. Set `BACKFILL_METRICS_ON_STARTUP=false`
to disable it and run the script by hand instead.

Entries created before consumption metrics were tracked have no size, duration,
or word count. The dashboard reports these as `entries_missing_metrics`, meaning
the totals are a lower bound. Backfill them:

```bash
docker compose exec api python -m app.scripts.backfill_entry_metrics --dry-run
docker compose exec api python -m app.scripts.backfill_entry_metrics
```

The script is idempotent (only NULL fields are written) and accepts `--limit N`
to process at most N entries per run.

### Using Ollama for Local LLM
Ollama exposes an OpenAI-compatible API, so it needs no special support - just point
`LLM_BASE_URL` at it like any other endpoint:

1. **Install, start, and pull a model**:
   ```bash
   # Install Ollama (macOS/Linux)
   curl -fsSL https://ollama.com/install.sh | sh

   # Or download from https://ollama.com

   # Start Ollama service (if not auto-started)
   ollama serve

   # Pull a model
   ollama pull llama3.2
   ```

2. **Configure VoiceVault to use Ollama**:
   ```bash
   # In your .env file:
   # or http://host.docker.internal:11434/v1 when VoiceVault runs in Docker,
   # or http://ollama:11434/v1 if Ollama is also a Docker Compose service
   LLM_BASE_URL=http://localhost:11434/v1
   # Ollama needs no key
   LLM_API_KEY=
   LLM_MODEL=llama3.2  # Must match a pulled model
   ```

3. **Verify Ollama is accessible**:
   ```bash
   curl http://localhost:11434/api/tags  # Should list your pulled models
   ```

### Using whisper-asr-webservice for Local ASR
To use [whisper-asr-webservice](https://github.com/ahmetoner/whisper-asr-webservice) as your ASR provider:

1. **Run whisper-asr-webservice**:
   ```bash
   # Using Docker (recommended)
   docker run -d -p 9000:9000 -e ASR_MODEL=base onerahmet/openai-whisper-asr-webservice:latest

   # Available models: tiny, base, small, medium, large-v1, large-v2, large-v3
   # For GPU support:
   docker run -d --gpus all -p 9000:9000 -e ASR_MODEL=large-v3 onerahmet/openai-whisper-asr-webservice:latest-gpu
   ```

2. **Configure VoiceVault to use whisper-asr-webservice**:
   ```bash
   # In your .env file:
   ASR_PROVIDER=whisper_asr
   WHISPER_ASR_URL=http://localhost:9000  # or http://host.docker.internal:9000 from Docker
   ```

3. **Docker networking**:
   - If running VoiceVault in Docker and whisper-asr on host: use `http://host.docker.internal:9000`
   - If running both in Docker Compose: add whisper service and use `http://whisper:9000`
   - If running VoiceVault outside Docker: use `http://localhost:9000`

4. **Verify whisper-asr-webservice is accessible**:
   ```bash
   curl http://localhost:9000/  # Should return service info
   ```

5. **Key differences from Groq**:
   - No API key required (self-hosted)
   - No file size limits (Groq has 25MB limit requiring chunking)
   - Runs locally - no external API calls
   - Model quality depends on which Whisper model you run
