# Configuration Reference

Copy `.env.example` to `.env` and edit the values. All configuration is via environment variables.

## Database

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTGRES_HOST` | `db` | Database host (`db` for Docker Compose, external host for production) |
| `POSTGRES_PORT` | `5432` | Database port |
| `POSTGRES_DB` | `voicevault` | Database name |
| `POSTGRES_USER` | — | Database user |
| `POSTGRES_PASSWORD` | — | Database password |

## API

| Variable | Default | Description |
|----------|---------|-------------|
| `API_PORT` | `8000` | API server port |
| `ACCESS_TOKEN` | _(empty)_ | Bearer token for API auth. Leave empty to disable authentication. See [authentication.md](authentication.md). |
| `ADMIN_EMAILS` | _(empty)_ | Comma-separated admin email addresses. Used in OIDC mode only; requires an API restart to change. |
| `BACKFILL_METRICS_ON_STARTUP` | `true` | Fill in missing entry consumption metrics in the background at API startup. See below. |

### Startup metrics backfill

Entries created before consumption metrics were tracked have no size, duration,
or word count, which makes the admin dashboard totals a lower bound. On startup
the API fills them in, in a background thread — it never delays serving traffic
or the healthcheck, and it logs `Startup metrics backfill: …` when it has
examined anything.

It costs one S3 HEAD per entry with an unknown size, and entries whose metrics
can never be derived (no object in S3, a pasted transcript with no audio) are
re-examined on every start. That is bounded and cheap for most deployments, but
if it is not for yours — a very large library, metered object-storage requests,
or an API that restarts often — set `BACKFILL_METRICS_ON_STARTUP=false` and run
the script by hand instead:

```bash
docker compose exec api python -m app.scripts.backfill_entry_metrics --dry-run
docker compose exec api python -m app.scripts.backfill_entry_metrics
```

Only one process backfills at a time: the pass takes a PostgreSQL advisory
lock, so extra API replicas log that they skipped it rather than repeating the
same S3 requests.

### Admin dashboard access

Who reaches the read-only `/admin` dashboard and the `/api/admin` endpoints
depends on the auth mode. The same rule decides who may open the settings
for prompt templates and system prompts, and write to `/api/prompt-templates`
and `/api/system-prompts`:

| `AUTH_MODE` | Who is admin |
|-------------|--------------|
| `none` | The shared local user — that is, anyone who can reach the API |
| `token` | The shared local user, so whoever holds `ACCESS_TOKEN` |
| `oidc` | Signed-in users whose email is listed in `ADMIN_EMAILS` |

In `none` and `token` mode there is exactly one user and no `ADMIN_EMAILS` to
consult. Admin is granted there because the dashboard only aggregates data the
caller can already read in full through `/api/entries` — withholding it would
protect nothing. Note what that means for `none` mode: an API exposed without
authentication exposes the dashboard too, along with every transcript.

In OIDC mode:

```env
ADMIN_EMAILS=ada@corp.com,bob@corp.com
```

Addresses are matched case-insensitively and surrounding whitespace is ignored,
so `ADMIN_EMAILS=" Ada@Corp.com , bob@corp.com"` is valid. Two properties are
worth stating explicitly:

- **Non-admins get `404`, not `403`** — they should not learn the area exists.
  A database that once ran in OIDC mode and was switched back to `token` keeps
  its real user rows, and those are not admins in the new mode; only the shared
  local account is.
- **Changing it requires an API restart.** The value is read from the
  environment at startup; adding or removing an admin takes effect only after
  `docker compose restart api`.

Admins hold every capability. Other users can be given parts of the admin area
with the capabilities `admin.view` (read) and `admin.manage` (change), and the
prompt templates and system prompts with `templates.manage`, under Admin -> Permissions; see
[authentication.md](./authentication.md#capabilities-groups-and-content-access).

### Capabilities and groups

There is nothing to configure: on first start the API creates the built-in
**Everyone** group with every capability except `admin.*` and
`templates.manage`, so behaviour is unchanged until an admin narrows it, and
converts tokens that still carry the old scope names. Group memberships can
follow the IdP with `OIDC_CLAIM_GROUPS` (default `groups`), see
[oidc-setup.md](./oidc-setup.md#groups-from-the-idp).

### MCP OAuth sign-in

| Variable | Default | Purpose |
|---|---|---|
| `OAUTH_ENABLED` | `true` | Switch OAuth sign-in for MCP clients off while keeping pasted tokens |
| `OAUTH_REDIRECT_URIS` | empty | Complete `https://` redirect addresses allowed besides loopback ones, comma-separated, e.g. `https://claude.ai/api/mcp/auth_callback` |
| `OAUTH_TOKEN_TTL_DAYS` | `90` | Lifetime of tokens issued through OAuth |

OAuth is only active with `MCP_ENABLED=true`, `AUTH_MODE` `token` or `oidc` and
a `PUBLIC_BASE_URL` that is `https://` (or `http://` on localhost); otherwise
the API logs why it is off. See [mcp.md](./mcp.md#oauth-sign-in).

## ASR Provider

The ASR worker sends each audio file to one speech-to-text backend, selected with
`ASR_PROVIDER`. Models either run on your own hardware ([self-hosted](#self-hosted-models)) or
behind a hosted API ([remote providers](#remote-providers)).

| Variable | Default | Description |
|----------|---------|-------------|
| `ASR_PROVIDER` | `groq` | ASR backend: `groq`, `whisper_asr`, `openai`, `cohere`, `deepgram`, `elevenlabs` or `assemblyai` |
| `ASR_MODEL` | _(provider default)_ | Model name, as the provider expects it; `whisper-large-v3-turbo` for `groq` and `openai`, `cohere-transcribe-2.0` for `cohere`, `nova-3` for `deepgram`, `scribe_v3` for `elevenlabs`, `assemblyai-stt-3-7,universal-2` for `assemblyai`, not used by `whisper_asr` |
| `ASR_MODELS` | _(empty)_ | Models users may pick per upload besides `ASR_MODEL`, for the same provider; see [choosing models](#choosing-models). Read by the API and `worker-asr` |
| `ASR_MAX_FILE_SIZE` | _(provider limit)_ | Largest file (bytes) sent in one request; larger files are split into chunks. `0` disables the size check |
| `ASR_MAX_DURATION` | _(provider limit)_ | Longest audio (seconds) sent in one request; longer audio is split into chunks. `0` disables the duration check |
| `ASR_DIARIZE` | `false` | `true` keeps speaker labels on words and segments. Only `whisper_asr` supports it so far, see [speaker labels](#speaker-labels) |
| `GROQ_API_KEY` | — | Required when `ASR_PROVIDER=groq` |
| `WHISPER_ASR_URL` | `http://localhost:9000` | Required when `ASR_PROVIDER=whisper_asr` |
| `OPENAI_ASR_URL` | `http://localhost:8090` | Base URL when `ASR_PROVIDER=openai`; requests go to `{url}/v1/audio/transcriptions` |
| `OPENAI_ASR_API_KEY` | — | Optional bearer token for `ASR_PROVIDER=openai`; leave empty for self-hosted servers |
| `OPENAI_ASR_TIMESTAMPS` | `segment` | Timestamps requested by `ASR_PROVIDER=openai` with `response_format=verbose_json`: `segment`, `word` or `word,segment`. `none` requests plain `json` for servers without `verbose_json` |
| `COHERE_API_KEY` | — | Required when `ASR_PROVIDER=cohere` |
| `COHERE_API_URL` | `https://api.cohere.com` | Cohere API base URL, e.g. for a dedicated Model Vault deployment |
| `DEEPGRAM_API_KEY` | — | Required when `ASR_PROVIDER=deepgram` |
| `DEEPGRAM_API_URL` | `https://api.deepgram.com` | Deepgram API base URL, e.g. `https://api.eu.deepgram.com` to keep processing in the EU |
| `DEEPGRAM_MIP_OPT_OUT` | `false` | `true` excludes requests from Deepgram's Model Improvement Program, so Deepgram keeps no audio or transcripts |
| `ELEVENLABS_API_KEY` | — | Required when `ASR_PROVIDER=elevenlabs` |
| `ELEVENLABS_API_URL` | `https://api.elevenlabs.io` | ElevenLabs API base URL, e.g. `https://api.eu.residency.elevenlabs.io` for an EU data residency workspace |
| `ASSEMBLYAI_API_KEY` | — | Required when `ASR_PROVIDER=assemblyai` |
| `ASSEMBLYAI_API_URL` | `https://api.assemblyai.com` | AssemblyAI API base URL; `https://api.eu.assemblyai.com` keeps audio and transcripts in the EU |
| `ASSEMBLYAI_DELETE_TRANSCRIPTS` | `true` | Delete each transcript from AssemblyAI once VoiceVault has stored it; `false` keeps it in the AssemblyAI account |

### Large files

Hosted APIs cap the size of one upload, and some also the length of the audio. When a file is
larger or longer than the provider's limit, the worker splits it with FFmpeg into chunks below the
limits, transcribes them one after another and shifts the timestamps of each chunk back to its
position in the original audio.

| Provider | Default size limit | Default duration limit |
|----------|--------------------|------------------------|
| `groq` | 25 MB (`MAX_FILE_SIZE`) | none |
| `whisper_asr` | none | none |
| `openai` | none; set `ASR_MAX_FILE_SIZE` when it points at a hosted API | none; set `ASR_MAX_DURATION` when the API or model has one (Mistral: 1 hour) |
| `cohere` | 25 MB | none |
| `deepgram` | 2 GB | none |
| `elevenlabs` | 5 GB | 15 hours |
| `assemblyai` | 2.2 GB | 10 hours |

`ASR_MAX_FILE_SIZE` and `ASR_MAX_DURATION` override the defaults for any provider, e.g.
`ASR_MAX_FILE_SIZE=104857600` for Groq's 100 MB dev tier. Checking the duration takes an `ffprobe`
call per file, so it only happens when a duration limit applies.

### Self-hosted models

The audio never leaves your infrastructure and there is no per-minute cost. Speed depends on
your hardware; a GPU makes large Whisper models practical. See [Hardware](hardware.md) for
memory and speed per model, with and without a GPU.

#### whisper-asr-webservice

Run [whisper-asr-webservice](https://github.com/ahmetoner/whisper-asr-webservice):

```bash
docker run -d -p 9000:9000 -e ASR_MODEL=base onerahmet/openai-whisper-asr-webservice:latest
```

Set `ASR_PROVIDER=whisper_asr` and `WHISPER_ASR_URL=http://localhost:9000` (or `http://host.docker.internal:9000` when running VoiceVault inside Docker).

No API key is required. No file size limit. The model is chosen when the service starts, not
with `ASR_MODEL`.

##### Speaker labels

With `ASR_DIARIZE=true`, VoiceVault asks whisper-asr-webservice which speaker said each word and
segment (`diarize=true`). The labels are renamed to `S1`, `S2`, ... in the order the speakers first
speak, and returned by the API as `speaker` on `transcript_words` and `transcript_segments`. The UI,
subtitles and chat do not use them yet.

whisper-asr-webservice only returns speakers with the WhisperX engine and a Hugging Face token:

1. Create a token at <https://huggingface.co/settings/tokens>.
2. With the same account, accept the user conditions of
   [`pyannote/speaker-diarization-community-1`](https://huggingface.co/pyannote/speaker-diarization-community-1).
3. Start the service with `ASR_ENGINE=whisperx` and `HF_TOKEN`:

```bash
docker run -d -p 9000:9000 \
  -e ASR_ENGINE=whisperx -e ASR_MODEL=base -e HF_TOKEN=hf_... \
  -v $PWD/whisper-cache:/root/.cache \
  onerahmet/openai-whisper-asr-webservice:latest
```

When it loads its model, the service downloads the diarization model from Hugging Face, and
WhisperX downloads an alignment model for each language on first use, so it needs internet access
at least once. The volume at `/root/.cache` keeps the models between restarts.

Without WhisperX or `HF_TOKEN` the service ignores the request for speakers and transcribes as
usual; the ASR worker then stores the transcript without speakers and logs a warning once. Audio
that is split into [chunks](#large-files) also loses its speaker labels, because the labels of one
chunk do not match those of the next. `whisper_asr` has no limits by default, so this only happens
when `ASR_MAX_FILE_SIZE` or `ASR_MAX_DURATION` is set. The other providers ignore `ASR_DIARIZE`,
which the ASR worker says when it starts.

#### OpenAI-compatible server (whisper.cpp)

Any server exposing `POST /v1/audio/transcriptions` works, for example
[whisper.cpp](https://github.com/ggml-org/whisper.cpp). whisper.cpp's `whisper-server`
serves `/inference` by default, so rename the route at startup:

```bash
whisper-server --host 0.0.0.0 --port 8090 \
  --model models/ggml-large-v3-turbo.bin \
  --inference-path /v1/audio/transcriptions
```

Set `ASR_PROVIDER=openai` and `OPENAI_ASR_URL=http://localhost:8090` (or the LAN address of the
machine running the server; use `http://host.docker.internal:8090` when the server runs on the same
host as a Dockerised VoiceVault). Leave `OPENAI_ASR_API_KEY` empty.

Timestamps come from `response_format=verbose_json`; whisper.cpp returns words and segments with the
default `OPENAI_ASR_TIMESTAMPS=segment`. Other servers fill only the granularities sent as
`timestamp_granularities[]`, which `OPENAI_ASR_TIMESTAMPS` sets. Words nested inside segments
(whisper.cpp) and words at the top level (OpenAI) are both handled.

#### Cohere Transcribe (open weights)

Cohere publishes the Transcribe 2 weights under Apache 2.0 on Hugging Face
([`CohereLabs/cohere-transcribe-2.0`](https://huggingface.co/CohereLabs/cohere-transcribe-2.0), and a
450M-parameter Nano variant). The
[`CohereLabs/cohere-transcribe-2.0-vllm`](https://huggingface.co/CohereLabs/cohere-transcribe-2.0-vllm)
repository has a vLLM image and server flags that serve the model behind an OpenAI-compatible
`/v1/audio/transcriptions` API. Point the [OpenAI-compatible provider](#openai-compatible-server-whispercpp)
at it, with `ASR_MODEL` set to the model name the server reports and `OPENAI_ASR_TIMESTAMPS=word`, the
timestamps that image returns.

#### Voxtral (open weights)

Mistral publishes [Voxtral Mini](https://huggingface.co/mistralai/Voxtral-Mini-3B-2507) (3B, about
9.5 GB of GPU memory) and [Voxtral Small](https://huggingface.co/mistralai/Voxtral-Small-24B-2507)
(24B) under Apache 2.0. [vLLM](https://docs.vllm.ai/en/latest/serving/online_serving/speech_to_text)
serves them behind `/v1/audio/transcriptions`:

```bash
pip install -U "vllm[audio]"
vllm serve mistralai/Voxtral-Mini-3B-2507 \
  --tokenizer_mode mistral --config_format mistral --load_format mistral
```

```bash
ASR_PROVIDER=openai
OPENAI_ASR_URL=http://localhost:8000
ASR_MODEL=mistralai/Voxtral-Mini-3B-2507
OPENAI_ASR_TIMESTAMPS=none
ASR_MAX_DURATION=1800
```

- vLLM answers `verbose_json` only for models that write timestamps as tokens, such as Whisper,
  so Voxtral needs `OPENAI_ASR_TIMESTAMPS=none`. Entries get the text without timestamps, which
  leaves them without subtitles
- The 32k-token context holds about 30 minutes of audio, so `ASR_MAX_DURATION=1800` splits longer
  recordings into chunks
- The Voxtral Transcribe 3 models behind [Mistral's API](#mistral-voxtral) are not published as open
  weights

### Remote providers

The audio is uploaded to the provider, which bills per minute of audio. No GPU needed.

#### Groq (default)

Sign up at [console.groq.com](https://console.groq.com) to get an API key. Set `ASR_PROVIDER=groq`, `GROQ_API_KEY` and
optionally `ASR_MODEL` (`whisper-large-v3` or `whisper-large-v3-turbo`).

Groq imposes a 25 MB file size limit (100 MB on the dev tier). The ASR worker automatically chunks larger files.

#### OpenAI

Use the OpenAI-compatible provider against the OpenAI API:

```bash
ASR_PROVIDER=openai
OPENAI_ASR_URL=https://api.openai.com
OPENAI_ASR_API_KEY=sk-...
ASR_MODEL=whisper-1
ASR_MAX_FILE_SIZE=26214400  # the API accepts at most 25 MB per request
```

`whisper-1` returns segment timestamps through `verbose_json`; set `OPENAI_ASR_TIMESTAMPS=word,segment`
to get word timestamps as well. `gpt-4o-transcribe` and `gpt-4o-mini-transcribe` accept only `json`, so use
them with `OPENAI_ASR_TIMESTAMPS=none`, which leaves entries without timestamps.

#### Cohere

[Cohere Transcribe](https://docs.cohere.com/docs/transcribe) covers 14 languages (English, German,
French, Italian, Spanish, Portuguese, Greek, Dutch, Polish, Chinese, Japanese, Korean, Vietnamese,
Arabic). Create an API key in the [Cohere dashboard](https://dashboard.cohere.com/), then:

```bash
ASR_PROVIDER=cohere
COHERE_API_KEY=...
ASR_MODEL=cohere-transcribe-2.0  # default; cohere-transcribe-2.0-nano is smaller and faster
```

- The entry language is sent when set; otherwise Transcribe 2 detects it (`language=auto`)
- Transcribe 2 returns word-level timestamps; there are no segments, so subtitles are grouped from
  the words
- The API accepts at most 25 MB per request, so longer audio is chunked
- The first-generation models, `cohere-transcribe-03-2026` and `cohere-transcribe-arabic-07-2026`,
  still work but have no timestamps and no language detection: entries without a language fail with
  a permanent error

#### Deepgram

[Deepgram](https://developers.deepgram.com/docs/pre-recorded-audio) transcribes pre-recorded audio
with its Nova models. Create an API key in the [Deepgram console](https://console.deepgram.com/), then:

```bash
ASR_PROVIDER=deepgram
DEEPGRAM_API_KEY=...
ASR_MODEL=nova-3  # default
```

- The entry language is sent when set; otherwise Deepgram detects it (`detect_language=true`)
- Requests use `smart_format` (punctuation, casing, numbers) and `paragraphs`: words come with
  timestamps and the sentences of each paragraph become the segments
- The API accepts files up to 2 GB, so chunking is practically never needed
- `DEEPGRAM_API_URL=https://api.eu.deepgram.com` keeps processing in the EU; there are also regional
  hosts for the US, Australia and India
- Deepgram keeps audio and transcripts of requests in its Model Improvement Program by default, in
  exchange for a lower price. `DEEPGRAM_MIP_OPT_OUT=true` opts every request out, so nothing is
  retained after the response

#### ElevenLabs

[ElevenLabs Scribe](https://elevenlabs.io/docs/overview/capabilities/speech-to-text) transcribes
recorded audio in 90+ languages. Create an API key with speech-to-text access in the
[ElevenLabs settings](https://elevenlabs.io/app/settings/api-keys), then:

```bash
ASR_PROVIDER=elevenlabs
ELEVENLABS_API_KEY=...
ASR_MODEL=scribe_v3  # default; scribe_v2 is still available
```

- The entry language is sent as `language_code` when set; otherwise Scribe detects it
- Scribe returns word timestamps but no segments, so subtitles are grouped from the words. Audio
  event tags such as `(laughter)` are turned off, and the whitespace tokens of the word list are
  dropped
- The API accepts files under 5 GB and up to 15 hours of audio; longer recordings are split into
  chunks
- Workspaces with data residency use their own host, set through `ELEVENLABS_API_URL`, e.g.
  `https://api.eu.residency.elevenlabs.io`

#### AssemblyAI

[AssemblyAI](https://www.assemblyai.com/docs/pre-recorded-audio/getting-started/transcribe-an-audio-file)
transcribes asynchronously: the worker uploads the file, creates a transcript job and polls it every
3 seconds, for at most an hour. Create an API key in the
[AssemblyAI dashboard](https://www.assemblyai.com/dashboard), then:

```bash
ASR_PROVIDER=assemblyai
ASSEMBLYAI_API_KEY=...
ASR_MODEL=assemblyai-stt-3-7,universal-2  # default
```

- `ASR_MODEL` is a comma-separated list sent as `speech_models`. AssemblyAI picks the best model on
  the list for the language, so the default falls back to `universal-2` for languages that
  AssemblyAI-STT-3.7 does not cover
- The entry language is sent as `language_code` when set; otherwise AssemblyAI detects it
  (`language_detection=true`)
- Words come with timestamps, and the sentences export of the transcript becomes the segments
- A failed job reports AssemblyAI's error message in the entry
- Uploads are limited to 2.2 GB and 10 hours of audio; longer recordings are split into chunks
- AssemblyAI keeps finished transcripts for 30 days. The worker deletes each one as soon as it has
  the result; set `ASSEMBLYAI_DELETE_TRANSCRIPTS=false` to keep them in your AssemblyAI account. The
  uploaded audio is deleted by AssemblyAI within 48 hours
- `ASSEMBLYAI_API_URL=https://api.eu.assemblyai.com` keeps audio and transcripts in the EU

#### Mistral (Voxtral)

[Mistral's transcription API](https://docs.mistral.ai/studio/audio/speech-to-text/transcribe-files)
runs the Voxtral Transcribe 3 models and follows the OpenAI request format, so it uses the
OpenAI-compatible provider. Create an API key in [Mistral AI Studio](https://console.mistral.ai), then:

```bash
ASR_PROVIDER=openai
OPENAI_ASR_URL=https://api.mistral.ai
OPENAI_ASR_API_KEY=...
ASR_MODEL=voxtral-mini-transcribe-3  # or voxtral-small-transcribe-3
ASR_MAX_DURATION=3600  # the API accepts at most 60 minutes per request
```

- Mistral returns segment timestamps only; keep `OPENAI_ASR_TIMESTAMPS=segment`, because a request
  for `word` fails with a `400` error
- The entry language is sent as `language` when set; otherwise Voxtral detects it
- Files are limited to 500 MB and 60 minutes; `ASR_MAX_DURATION=3600` splits longer recordings into
  chunks

## LLM Provider

VoiceVault talks to any service that exposes the OpenAI chat completions API. There is
no provider switch: point `LLM_BASE_URL` at the endpoint and name the model.

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_BASE_URL` | — | Base URL of an OpenAI-compatible API (required) |
| `LLM_API_KEY` | _(empty)_ | Bearer key for that endpoint; leave empty for keyless local servers |
| `LLM_MODEL` | — | Model name exactly as the endpoint expects it (required) |
| `LLM_MODELS` | _(empty)_ | Models users may pick per chat and summary besides `LLM_MODEL`, on the same endpoint; see [choosing models](#choosing-models) |
| `LLM_MAX_TOKENS` | _(empty)_ | Reply token limit for chat and summaries; empty keeps 1024 for chat and 512 for summaries |
| `LLM_EXTRA_BODY` | _(empty)_ | JSON object merged into every request body, for endpoint-specific options |
| `LLM_TIMEOUT` | `120` | Seconds to wait for a complete reply, thinking included |

Replies are not streamed, so `LLM_TIMEOUT` has to cover the model's thinking and
the whole answer; a slow reply fails with `Request timed out.`. Other limits sit in
front of it: MCP tool calls give up after 180 s, and nginx in the UI container
after 300 s (`proxy_read_timeout` in `ui/nginx.conf`), plus any proxy of your own.

**Reasoning models** (Qwen3, DeepSeek-R1, ...) count their thinking against the
reply limit. With the defaults they can run out before writing an answer; chat then
fails with `LLM returned no text content (finish_reason=length, reply contained only
reasoning)`. Raise the limit, switch thinking off, or both:

```bash
LLM_MAX_TOKENS=8192
# Qwen3 served by vLLM or SGLang; other servers use their own option names
LLM_EXTRA_BODY={"chat_template_kwargs": {"enable_thinking": false}}
```

### Long transcripts

A transcript can be longer than the model's context window. When a chat or summary
transcript exceeds the chunk size, VoiceVault splits it into overlapping sections and
works section by section (map-reduce):

1. Each section is read on its own, up to 4 at a time. For a chat, the model notes
   what in the section bears on the question. A follow-up such as "when is that
   due?" is first rewritten into a standalone question, so each section knows what
   "that" means. For a summary, the model takes notes on every section.
2. The notes are merged until they fit the chunk size again. Each merge request
   stays within the chunk size too, unless two neighbouring notes alone exceed it.
3. The answer or summary is written from the notes with your
   [system prompt](api.md#system-prompts), the notes taking the place of
   `{transcript}`.

A section that fails twice is not dropped silently. The notes then say which
section could not be analysed, and the model is told to mention that the answer
may be incomplete. When no section can be read at all, the request fails. A
transcript within the chunk size still takes a single request, exactly as before.

| Variable | Default | Description |
|----------|---------|-------------|
| `CHAT_CHUNK_SIZE` | `8000` | Largest transcript answered in one chat request, and the size of each section beyond it, in estimated tokens (about 4 characters each; at least 500) |
| `CHAT_CHUNK_OVERLAP` | `300` | Tokens shared by consecutive chat sections, so a passage cut at a boundary is still read whole once; at most half of `CHAT_CHUNK_SIZE` |
| `SUMMARY_CHUNK_SIZE` | `8000` | The same for summaries |
| `SUMMARY_CHUNK_OVERLAP` | `300` | The same for summaries |
| `SUMMARY_ON_READY` | `false` | Summarise every new entry once its transcript is ready, without waiting for `POST /summary` |

Pick a chunk size that fits your model's context window with room for the system
prompt, the conversation and the reply. The token estimate is close for English;
other languages and scripts usually need more tokens per character, so lower the
size for them. A long transcript costs one request per section plus the merges and
the answer, and takes correspondingly longer. MCP tool calls still give up after
180 s, so an MCP client chatting about a very long transcript may need a larger
chunk size or a faster model.

With `SUMMARY_ON_READY=true` the API flags each entry created or retranscribed from
then on. Once the entry is `READY`, a background task in the API writes its summary
with the stored summary prompt and saves it to the entry, unless the transcript
changed in the meantime: then the summary of the old transcript is dropped and the
new one is summarised once it is ready. Entries that existed before are left alone.
A failed summary is not retried; `POST /api/entries/{id}/summary` still makes one at
any time.

The API refuses to start when `LLM_BASE_URL` or `LLM_MODEL` is missing. It also
refuses to start when a retired variable from earlier releases (`LLM_PROVIDER`,
`CEREBRAS_API_KEY`, `NEBIUS_API_KEY`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`) is present
in the API process's own environment — a shell export, or an orchestrator that
passes through the whole environment — and names the replacement for each. Docker
Compose does not do that: `compose.yml` and `compose.prod.yml` only forward the
variables named in the `api` service's `environment:` list, so a retired key left
over in `.env` reaches the container unnoticed. `GROQ_API_KEY` is unaffected: the
ASR worker still uses it for Whisper transcription.

**Upgrading from an earlier release?** Delete `LLM_PROVIDER`, `CEREBRAS_API_KEY`,
`NEBIUS_API_KEY`, `OLLAMA_BASE_URL`, and `OLLAMA_MODEL` from your `.env` yourself —
under Docker Compose nothing at startup will flag them for you.

### Known endpoints

| Service | `LLM_BASE_URL` | Example `LLM_MODEL` |
|---------|----------------|---------------------|
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| Cerebras | `https://api.cerebras.ai/v1` | `llama-3.3-70b` |
| Nebius Token Factory | `https://api.tokenfactory.nebius.com/v1` | `meta-llama/Meta-Llama-3.1-70B-Instruct` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Ollama | `http://localhost:11434/v1` | any model you have pulled |

### Using Ollama

Install Ollama from [ollama.com](https://ollama.com), pull a model, and point VoiceVault at it:

```bash
ollama pull llama3.2
```

```env
# or http://host.docker.internal:11434/v1 when VoiceVault runs in Docker
LLM_BASE_URL=http://localhost:11434/v1
# Ollama needs no key
LLM_API_KEY=
LLM_MODEL=llama3.2
```

Verify the server is accessible:
```bash
curl http://localhost:11434/api/tags
```

On GPUs with less than 24 GiB, and without a GPU, Ollama's default context is 4096 tokens, smaller
than VoiceVault's default sections of 8000: raise `OLLAMA_CONTEXT_LENGTH` or lower the chunk sizes,
see [Hardware: context length](hardware.md#context-length).

## Choosing models

By default every chat, summary and transcription uses `LLM_MODEL` and `ASR_MODEL`.
`LLM_MODELS` and `ASR_MODELS` let users pick another model per request, from a list
you control:

```bash
# Comma-separated model ids...
LLM_MODELS=llama-3.1-8b-instant,openai/gpt-oss-120b
# ...or a JSON array of ids and {"id", "label", "description"} objects, needed when an
# id contains a comma (AssemblyAI) or should carry a readable label. In .env, put
# single quotes around it.
ASR_MODELS='["universal-2", {"id": "assemblyai-stt-3-7,universal-2", "label": "Best available", "description": "Slam-1 with Universal-2 as fallback"}]'
```

- The default (`LLM_MODEL`, `ASR_MODEL`) is always allowed, listed or not, and is
  offered first unless the list places it elsewhere. With a list unset there is
  nothing to choose, and the UI shows no picker.
- `GET /api/models` (and the MCP tool `list_models`) returns both lists with their
  defaults. A request naming a model outside the list is refused with 422 before
  anything is queued or sent to a provider.
- The LLM choice is made per chat message (`model` in `POST /chat`) and per summary
  (`model` in `POST /summary`); the answer names the model that wrote it, and the
  entry stores the model of its summary (`summary_model`).
- The ASR choice is made at upload, URL import, upload link and retranscription
  (`asr_model`), and is stored with the entry. The worker records what actually
  transcribed it in `transcription_provider` and `transcription_model`
  (`transcription_model` stays empty for `whisper_asr`, whose server picks the model
  at startup, so `ASR_MODELS` has no effect there).
- In the UI the LLM picker sits above the chat's message box and in the entry page's
  Summary tab; the ASR picker is in the add-entry form (upload and URL) and in "Edit
  entry details" once "Regenerate transcript" is ticked. The browser remembers each
  pick; a model taken off the list falls back to the default. Each chat answer and
  summary names its model, and the entry page's Details tab names the provider and
  model of the transcript.
- All models of a list run on the one configured endpoint (`LLM_BASE_URL`) or
  provider (`ASR_PROVIDER`).
- The API and `worker-asr` both read `ASR_MODELS`. Should the worker's list lack a
  model that the API accepted (the lists differ, or one changed while entries were
  queued), the worker uses `ASR_MODEL` and logs a warning; the entry then shows the
  model that ran.

A list that does not parse stops the API (and the worker) at startup with a message
naming the variable.

## S3 Storage

| Variable | Default | Description |
|----------|---------|-------------|
| `S3_ENDPOINT_URL` | — | S3-compatible endpoint URL |
| `S3_ACCESS_KEY` | — | S3 access key |
| `S3_SECRET_KEY` | — | S3 secret key |
| `S3_BUCKET_NAME` | `voicevault` | Bucket name |
| `MINIO_PORT` | `9000` | Host port for the local MinIO API (`compose.yml` only) |
| `MINIO_CONSOLE_PORT` | `9001` | Host port for the MinIO console (`compose.yml` only) |

Works with any S3-compatible provider. Local development uses MinIO (included in `compose.yml`):

```env
S3_ENDPOINT_URL=http://minio:9000
S3_ACCESS_KEY=minioadmin
S3_SECRET_KEY=minioadmin
S3_BUCKET_NAME=voicevault
```

### Port conflicts with MinIO

Port 9000 is crowded — whisper-asr-webservice (see the ASR section above),
Portainer, and php-fpm all default to it. If startup fails with
`failed to bind host port 0.0.0.0:9000`, find the owner and either stop it or
move MinIO:

```bash
sudo ss -ltnp 'sport = :9000'
docker ps --filter publish=9000     # a stale stack of your own?
```

`MINIO_PORT` and `MINIO_CONSOLE_PORT` are a **pair — move both**. They default
to adjacent ports, so setting only `MINIO_PORT=9001` makes MinIO collide with
its own console and Docker reports `port is already allocated`:

```env
MINIO_PORT=9010
MINIO_CONSOLE_PORT=9011
```

**Leave `S3_ENDPOINT_URL` as `http://minio:9000`.** These variables change host
access only; the API and workers reach MinIO by service name inside the Docker
network, where the port is always 9000. Pointing `S3_ENDPOINT_URL` at the new
host port breaks every upload with a connection error that looks unrelated.

Provider examples:
```env
# AWS S3
S3_ENDPOINT_URL=https://s3.amazonaws.com

# DigitalOcean Spaces
S3_ENDPOINT_URL=https://nyc3.digitaloceanspaces.com

# Vultr Object Storage
S3_ENDPOINT_URL=https://ewr1.vultrobjects.com
```

## Processing

| Variable | Default | Description |
|----------|---------|-------------|
| `PROCESSING_TIMEOUT` | `3600` | Worker processing timeout in seconds |
| `WORKER_INTERVAL` | `10` | Seconds between worker poll cycles |
| `MAX_RETRIES` | `3` | How often the workers retry an entry after a temporary error, such as an unreachable ASR server. Then it ends in `ERROR`. `0` means no retries. Downloads and transcriptions of an entry share the count; retranscribing it, or setting its status back to `NEW` or `IN_PROGRESS`, starts it again from zero. |
| `RETRY_DELAY` | `60` | Seconds to wait, at least, before each retry. With the defaults an entry survives an outage of about three minutes; raise either value to cover longer ones. |
| `DOWNLOAD_CONCURRENCY` | `4` | URL imports downloaded at the same time. One user gets at most all but one of these slots, so nobody can block the imports of others. Read by the download worker. |
| `DOWNLOAD_TIMEOUT` | `3600` | Seconds a single download may take before the entry ends in `ERROR`. Raise it for very long recordings from slow servers. |
| `BATCH_SIZE` | `5` | Entries the ASR worker takes per cycle, and uploads queued for it per cycle |
| `MAX_UPLOAD_SIZE` | `2147483648` | Maximum size (bytes) of an uploaded file or downloaded URL media (default 2 GB). Read by the API, both workers and the `ui` container, whose nginx sets `client_max_body_size` from it (plus 1 MiB for the multipart form), so changing it in `.env` is enough with the compose files. A reverse proxy of your own in front of VoiceVault (such as [nginx-proxy.conf](nginx-proxy.conf)) has its own limit, which must be at least as large. |
| `MAX_FILE_SIZE` | `26214400` | Upload limit (bytes) for the Groq ASR API (default 25 MB). `ASR_MAX_FILE_SIZE` takes precedence; see [ASR provider](#asr-provider). |
| `CALLBACK_ALLOW_PRIVATE_NETWORKS` | `false` | `true` lets [processing callbacks](api.md#processing-callbacks) reach hosts on private, loopback and link-local addresses. Leave it off unless your receivers run on your own network: otherwise anyone who can upload could make the workers send requests to services there. Callbacks use `HTTP_PROXY`/`HTTPS_PROXY` only when this is `true`. Read by both workers. |
| `UPLOAD_SESSION_TTL_MINUTES` | `60` | Minutes a single-use upload link stays valid before its upload starts. Links are created by the MCP `upload_file` tool and built from `PUBLIC_BASE_URL`, which must be set. See [MCP: uploading files](mcp.md#uploading-files). |
