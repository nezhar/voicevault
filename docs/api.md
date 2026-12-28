# API Reference

Base URL: `http://localhost:8000` (development)

Interactive documentation is available at `/api/docs` (Swagger UI) and `/api/redoc`.

Every timestamp in a response is UTC and carries an explicit `Z`, e.g.
`"2026-10-04T12:00:00Z"`. Inbound timestamps may carry any offset; they are
converted to UTC on the way in.

## Authentication

Authentication is optional. When `ACCESS_TOKEN` is set, all API requests must include:

```
Authorization: Bearer <token>
```


User PATs use the same header and start with `vvpat_`. They are scoped and may
be used in OIDC or token mode. See [authentication.md](authentication.md) for
the permission matrix.

### Personal access tokens

- `POST /api/auth/pats` — create a token; accepts `name`, `permissions`, and an
  optional ISO-8601 `expires_at`; returns the raw `token` once.
- `GET /api/auth/pats` — list the current user's token metadata, never secrets.
- `PATCH /api/auth/pats/{token_id}` — rename an owned token and/or change its
  expiry. Send only the fields to change; `"expires_at": null` removes the
  expiry. Only active tokens can be edited (`409` for expired or revoked ones)
  so an expired credential cannot be revived. Permissions are immutable.
- `DELETE /api/auth/pats/{token_id}` — revoke an owned token.

Tokens can only be created by and for the signed-in user; there is no way to
mint a token on someone else's behalf. Administrators have interactive-only,
cross-user review and revocation endpoints:

- `GET /api/admin/pat-users` — server-side user search, returning at most 50 matches.
- `GET /api/admin/pats` — paginated token metadata; supports `page`, `per_page`,
  `user_id`, token `name`, and `status` (`active`, `expired`, or `revoked`).
- `DELETE /api/admin/pats/{token_id}` — revoke any user's token.

These management endpoints require interactive authentication and return `403`
when called with a PAT. `expires_at`, wherever it is accepted, must lie in the
future (`422` otherwise); timezone-aware values are stored as UTC.
See [authentication.md](authentication.md) for details.

## Entries

### Upload a file
`POST /api/entries/upload`

Multipart form upload. Accepts audio and video files.

**Request:** `multipart/form-data` with `title` (string, required) and `file` fields.
Optional: `language`, `asr_model` (see [models](#models)), `project_id`, and
`callback_url` / `callback_secret` (see [processing callbacks](#processing-callbacks)).

**Response:** Entry object with `id` and `status: NEW`.

Unsupported formats and files over `MAX_UPLOAD_SIZE` return 400; if file storage
is unavailable the call returns 503 and no entry is left behind.

---

### Upload links
Single-use links for uploading one file without a login, used by the MCP
`upload_file` tool. Creating and checking a link authenticates like every other
entries route (PATs need `entries:write` / `entries:read`); using it needs only
the link's own token. Links require `PUBLIC_BASE_URL` (503 otherwise).

`POST /api/entries/upload-sessions` creates a link. All fields are optional and
checked before any bytes are sent: `title`, `filename` (supported extension),
`size_bytes` (≤ `MAX_UPLOAD_SIZE`), `sha256` (hex), `language`, `asr_model`
(see [models](#models)), `project_id` (editor role required), `callback_url` and `callback_secret` (passed on to the
entry, see [processing callbacks](#processing-callbacks)). At most 20 unused
links per user (429).

```json
{
  "id": "…",
  "state": "pending",
  "token": "vvupl_…",
  "upload_url": "https://voicevault.example.com/api/uploads/…",
  "browser_url": "https://voicevault.example.com/upload#….vvupl_…",
  "expires_at": "2026-11-12T13:00:00Z",
  "max_bytes": 2147483648
}
```

`token` is shown only here. `GET /api/entries/upload-sessions/{id}` returns the
link's `state` (`pending`, `uploading`, `completed`, `expired`) and, once
completed, its `entry_id` (owner only, 404 otherwise).

`PUT /api/uploads/{id}` with `Authorization: Bearer vvupl_…` and the raw file as
body uploads the file; add `?filename=` when the link has none. Expiry, the
creator's PAT and account, and the project role are checked when the upload
starts. Responses: 200 `{"status": "uploaded", "upload_id", "entry"}`; 400
unsupported type, empty, or incomplete/corrupted body (size or SHA-256 mismatch);
401 invalid or revoked link; 409 already used (the message names the entry) or
another upload in progress; 410 expired; 413 too large; 503 storage unavailable.
A failed upload commits nothing, so the same link can be retried.

`GET /api/uploads/{id}` with the same token returns the link details plus
`supported_formats` for the browser upload page at `/upload#<id>.<token>`.

```bash
curl --fail-with-body -T meeting.mp3 \
  -H "Authorization: Bearer vvupl_…" \
  "https://voicevault.example.com/api/uploads/<id>?filename=meeting.mp3"
```

---

### Submit a URL
`POST /api/entries/url`

Submit a URL for download and transcription (YouTube, Vimeo, SoundCloud, direct links).
The host must have a public address, also after redirects; otherwise the entry ends in
`ERROR`. `DOWNLOAD_ALLOW_PRIVATE_NETWORKS=true` on the download worker allows hosts on
your own network.

**Request:**
```json
{ "title": "My Recording", "source_url": "https://example.com/audio.mp3" }
```

Optional: `language`, `asr_model` (see [models](#models)), `project_id`, and
`callback_url` / `callback_secret` (see [processing callbacks](#processing-callbacks)).

**Response:** Entry object with `status: NEW`.

---

### Create from transcript
`POST /api/entries/transcript`

Create an entry directly from an existing transcript (no audio processing required).

**Request:**
```json
{ "title": "My Meeting", "transcript": "Full transcript text here..." }
```

**Response:** Entry object with `status: READY`.

---

### Processing callbacks
Uploads, upload links and URL imports accept an optional `callback_url`. Once
processing ends, the worker sends a `POST` with a JSON event to it, so a client
does not have to poll the entry:

| Event | When |
|-------|------|
| `entry.ready` | The transcript is stored (`status: READY`) |
| `entry.error` | Processing failed for good (`status: ERROR`); `error_message` says why |

```json
{
  "type": "entry.ready",
  "timestamp": "2026-12-20T17:40:00Z",
  "data": {
    "id": "…",
    "title": "Weekly sync",
    "status": "READY",
    "source_type": "upload",
    "language": "en",
    "duration_seconds": 1834.2,
    "word_count": 5120,
    "error_message": null
  }
}
```

The event carries no transcript: fetch it with `GET /api/entries/{id}`. The API
never returns the callback URL or secret. A URL that is not an absolute `http(s)`
URL, an invalid secret, or a secret without a URL is refused with 422.

**Signature.** With a `callback_secret`, requests are signed in the
[Standard Webhooks](https://www.standardwebhooks.com) format, so any Standard
Webhooks library can verify them. The secret is base64 of 24 to 64 random bytes,
optionally prefixed with `whsec_`:

```bash
echo "whsec_$(openssl rand -base64 32)"
```

Every request carries `webhook-id` (the same on every attempt of one event; use
it to drop duplicates) and `webhook-timestamp` (Unix seconds). With a secret it
also carries `webhook-signature: v1,<signature>`: the base64 HMAC-SHA256, keyed
with the decoded secret, of `<webhook-id>.<webhook-timestamp>.<body>`. Checking it
without a library:

```python
import base64, hashlib, hmac, time

def verify(secret: str, headers, body: bytes) -> bool:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    fresh = abs(time.time() - int(headers["webhook-timestamp"])) < 300
    return fresh and any(
        hmac.compare_digest(signature.removeprefix("v1,"), expected)
        for signature in headers["webhook-signature"].split()
    )
```

**Delivery.** Any 2xx answer counts as delivered. Network errors, timeouts
(10 seconds), 5xx, 408, 425 and 429 are retried after 10 seconds, 1 minute and
5 minutes. Any other answer ends the delivery, including redirects, which are not
followed. Retries are kept in memory, so a worker restart drops them. If a missed
callback matters, keep checking the entry now and then as well. A failed callback
never changes the entry.

**Network.** By default the callback host must resolve to public addresses only:
loopback, private, link-local (including cloud metadata endpoints) and other
non-public addresses are refused, and the worker logs a warning instead. Set
`CALLBACK_ALLOW_PRIVATE_NETWORKS=true` when your receivers run on your own network
(see [configuration](configuration.md#processing)). While the check is on, the worker
connects to the addresses it checked, trying the next one when a connection cannot be
made, and ignores `HTTP_PROXY` and `HTTPS_PROXY`: a proxy would open its own
connection to an address nobody checked. With the setting on, the proxy variables
apply as usual.

---

### List entries
`GET /api/entries/`

Returns all entries, newest first.

**Query params:** `page` (default 1), `per_page` (default 12), `search` (optional), `archived` (default false).

**Response:** Paginated object:
```json
{
  "entries": [...],
  "total": 42,
  "page": 1,
  "per_page": 12,
  "total_pages": 4,
  "has_next": true,
  "has_previous": false
}
```

---

### Get entry
`GET /api/entries/{id}`

Returns a single entry including transcript and summary if available.

**Response fields:** `id`, `title`, `source_type`, `source_url`, `filename`, `status`, `archived`, `transcript`, `transcript_edited`, `summary`, `language`, `duration_seconds`, `error_message`, `created_at`, `updated_at`.

`duration_seconds` is the length of the audio, taken from the transcript's timestamps;
it is `null` until the entry is transcribed and for imported transcripts.

Models (see [models](#models)): `asr_model` is the ASR model asked for (`null`: the
server default), `transcription_provider` and `transcription_model` what made the
current transcript (`null` for transcripts from before they were recorded, imported
ones, and `transcription_model` for `whisper_asr`), `summary_model` the LLM model of
the stored summary.

`transcript`, `transcript_words` and `transcript_segments` always hold the final
version, with every [manual edit](#edit-the-transcript) applied;
`transcript_edited` is `true` while at least one line differs from the ASR output.

---

### Download subtitles (SRT)
`GET /api/entries/{id}/subtitles?format=srt`

Returns the transcript as a SubRip (`.srt`) file built from the stored ASR
timestamps, ready to load next to the source media in VLC, mpv, or a video
platform's caption upload. Requires view access; with a PAT, `entries:read`.

- `format`: `srt` (default and currently the only value).
- Headers: `Content-Type: application/x-subrip; charset=utf-8` and
  `Content-Disposition: attachment` with filename `transcript_<name>.srt`, where
  `<name>` is the uploaded filename without its extension, or the entry title.
- Body: UTF-8 with a byte-order mark and CRLF line endings, for the widest
  player compatibility. Cues use segment text, split to at most two lines of
  ~42 characters and ~7 seconds each.
- `404` when the entry has no timestamps (e.g. created from a pasted transcript,
  or still transcribing).

```bash
curl -OJ -H "Authorization: Bearer $TOKEN" \
  "http://localhost:8000/api/entries/$ID/subtitles?format=srt"
```

---

### Edit the transcript
A transcript is edited one line at a time, and every change is stored as an
annotation next to the ASR output, which is kept unchanged. The final version
(ASR output with the current edits) is what the entry returns and what chat,
summaries, subtitles, search and MCP use. The dashboard's entry page has the
editor: "Edit transcript" above the transcript, or the pen on an entry card. Its
History tab lists every saved edit, word by word.

Lines come from the ASR output: one per segment; without segments, words grouped
like the player groups them; without timestamps (a pasted transcript), a
paragraph cut at sentence ends into lines of at most 300 characters (a longer
sentence is cut at spaces), with `start`/`end` `null`. An edited timed line keeps its timecodes; its words get
timestamps spread across the line, so the player and subtitles keep following
the audio.

`GET /api/entries/{id}/transcript/lines` (view access, `entries.view`)

```json
{
  "timed": true,
  "edited": true,
  "lines": [
    {
      "index": 1,
      "start": 4.2,
      "end": 7.9,
      "speaker": null,
      "text": "We meet at one.",
      "original_text": "We meet at noon.",
      "edited": true,
      "edited_at": "2026-12-25T10:00:00Z",
      "edited_by": "Alice"
    }
  ]
}
```

`PUT /api/entries/{id}/transcript/lines/{index}` (editor access, `entries.edit`)

```json
{ "text": "We meet at one.", "expected_text": "We meet at noon." }
```

Returns the line as listed above. Whitespace in a timed line collapses to single
spaces; plain lines keep their line breaks. An empty text removes the line's
words. Sending the `original_text` reverts the line; once no line differs, the
ASR output is restored exactly. A text equal to the current one records nothing.

- `expected_text` (optional): the text the change was made against. `409` when the
  line has changed since, so a second editor does not overwrite the first unseen.
- `409` while the entry is not `READY` or `COMPLETE`; `404` for an unknown line.

`GET /api/entries/{id}/annotations` (view access, `entries.view`) lists every
edit, newest first: `id`, `line_index`, `start`, `end`, `original_text` (ASR),
`previous_text`, `text`, `changes` (the words this edit changed, e.g.
`[{"from": "noon", "to": "one"}]`), `active`, `created_at` and `author`. Nothing
is ever rewritten. Regenerating the transcript, or setting the status back to
`NEW` or `IN_PROGRESS`, replaces the ASR output: its edits are no longer applied
and stay listed with `active: false`, as a record of the corrections made.

`GET /api/entries/corrections` (`entries.view`) is the memory of those
corrections across every entry the caller can view: each line counts with its
last edit (reverted corrections drop out, those on an earlier transcription stay),
its word changes are merged, and the most frequent come first: `count` is the
number of lines with the change (twice in one line counts once), `entries` the
number of entries. Optional
`project_id`, `search` (in either side) and `limit` (1–500, default 100). The MCP
tools use it to apply recurring fixes to other transcripts (see
[MCP](mcp.md#correcting-transcripts)).

```json
{
  "total": 1,
  "corrections": [
    {"from": "voice vault", "to": "VoiceVault", "count": 3, "entries": 2,
     "last_used_at": "2026-12-26T10:00:00Z"}
  ]
}
```

---

### Update status
`PUT /api/entries/{id}/status`

**Request:**
```json
{ "status": "COMPLETE" }
```

Valid statuses: `NEW`, `IN_PROGRESS`, `READY`, `COMPLETE`, `ERROR`. `NEW` and
`IN_PROGRESS` queue the entry for processing again, so its
[transcript edits](#edit-the-transcript) are no longer applied.

---

### Archive / unarchive
`PUT /api/entries/{id}/archive`

**Request:**
```json
{ "archived": true }
```

Archived entries are hidden from the default list view.

---

### Delete entry
`DELETE /api/entries/{id}`

Deletes the entry and its associated S3 files.

**Response:**
```json
{ "message": "Entry deleted successfully" }
```

---

## Chat & Analysis

### Chat with a transcript
`POST /api/entries/{id}/chat`

Send a message and receive an AI response in the context of the entry's transcript. The entry must have `status: READY`.

**Request:**
```json
{
  "message": "What were the key decisions made?",
  "conversation_history": [
    { "role": "user", "content": "Previous question" },
    { "role": "assistant", "content": "Previous answer" }
  ]
}
```

`conversation_history` is optional. Each item requires `role` (`"user"` or `"assistant"`) and `content`.
`model` (optional) answers with another of the offered LLM models (see [models](#models)).

**Response:**
```json
{ "message": "...", "timestamp": "2024-01-01T00:00:00Z", "model": "llama-3.3-70b-versatile" }
```

`model` is the model that wrote the answer.

A transcript longer than `CHAT_CHUNK_SIZE` is read section by section before the
answer is written (see [long transcripts](configuration.md#long-transcripts)), which
takes longer. To follow along, send `Accept: text/event-stream`: the response is
then a stream of server-sent events instead of JSON, each a `data:` line with one
JSON object:

```text
data: {"type": "progress", "stage": "map", "done": 0, "total": 12}
data: {"type": "progress", "stage": "map", "done": 5, "total": 12}
data: {"type": "progress", "stage": "reduce"}
data: {"type": "answer", "message": "...", "timestamp": "2024-01-01T00:00:00", "model": "llama-3.3-70b-versatile"}
```

`map` events count the sections read and only appear for a long transcript;
`reduce` means the answer is being written. The stream ends with `answer` or with
`{"type": "error", "detail": "Failed to generate chat response"}`. Lines starting
with `:` are keep-alive comments, sent every 15 seconds. Refusals (no access, entry
not ready) are ordinary HTTP errors before any stream starts. Closing the
connection stops the remaining LLM requests. The web UI uses the stream to show
"Reading the transcript: section 5 of 12".

---

### Generate a summary
`POST /api/entries/{id}/summary`

Generate an AI summary of the entry transcript. The entry must have `status: READY`. The generated summary is also saved back to the entry, replacing any earlier one, so calling it again after editing speakers, context or the summary prompt brings the summary up to date. A transcript longer than `SUMMARY_CHUNK_SIZE` is summarised from notes on each of its sections. With `SUMMARY_ON_READY=true` new entries get a summary automatically once they are ready (see [long transcripts](configuration.md#long-transcripts)).

**Request (optional):** `{ "model": "llama-3.1-8b-instant" }` writes it with another of the
offered LLM models (see [models](#models)); without a body the default is used.

**Response:**
```json
{ "summary": "...", "timestamp": "2024-01-01T00:00:00Z", "model": "llama-3.1-8b-instant" }
```

The entry stores the model with the summary (`summary_model`).

---

### Models
`GET /api/models`

The LLM and ASR models a request may name, set by the administrator with `LLM_MODELS`
and `ASR_MODELS` (see [choosing models](configuration.md#choosing-models)). Any
signed-in caller, PATs included.

```json
{
  "llm": {
    "default": "llama-3.3-70b-versatile",
    "options": [
      {"id": "llama-3.3-70b-versatile", "label": "llama-3.3-70b-versatile", "description": null},
      {"id": "llama-3.1-8b-instant", "label": "Fast", "description": "Quick answers"}
    ]
  },
  "asr": {"default": null, "options": []}
}
```

`default` is used when a request names no model; the ASR default is `null` when the
worker uses its provider's own default. One option or none means there is nothing to
choose. A model outside `options` is refused with 422:

- `model` in `POST /chat` and `POST /summary`
- `asr_model` in uploads, upload links and `POST /url`, and in
  `PUT /api/entries/{id}/metadata` together with `regenerate_transcript: true`
  (the new transcription uses it, `null` or omitted for the default; without
  `regenerate_transcript` it is refused, as the existing transcript was not made
  with it)

---

## Prompt Templates

Prompt templates are reusable system-prompt snippets for customising LLM behaviour.
They are one global collection. Listing is open to every authenticated user;
creating, updating, and deleting require an admin — the same rule as the
[Admin](#admin) endpoints, so in `none` and `token` mode the shared local user
qualifies and in `oidc` mode the caller must be listed in `ADMIN_EMAILS`.
Non-admins receive `404` on the write endpoints.

### List templates
`GET /api/prompt-templates/`

**Query param:** `active_only=true` to filter inactive templates. Inactive
templates are configurator drafts, so the flag is honoured for admins only:
non-admins always receive the active set, whatever they pass.

**Response:** Array of template objects.

---

### Create template
`POST /api/prompt-templates/`

**Request:**
```json
{
  "label": "Meeting Summary",
  "preview_text": "Extracts action items and decisions",
  "body_markdown": "Extract action items and decisions from this meeting transcript.",
  "sort_order": 0,
  "is_active": true
}
```

`label` and `body_markdown` are required. `preview_text` (max 512 chars), `sort_order` (default 0), and `is_active` (default true) are optional.

**Response fields:** `id`, `label`, `preview_text`, `body_markdown`, `sort_order`, `is_active`, `created_at`, `updated_at`.

---

### Update template
`PUT /api/prompt-templates/{template_id}`

Partial update — include only the fields to change. All fields are optional.

**Request:**
```json
{ "label": "Updated Label", "is_active": false }
```

---

### Delete template
`DELETE /api/prompt-templates/{template_id}`

**Response:**
```json
{ "message": "Prompt template deleted successfully" }
```

---

## System Prompts

The system prompts sent with every chat (`chat`) and summary (`summary`) request.
Each task has exactly one prompt; the API seeds the built-in defaults on startup.
All endpoints need the `templates.manage` capability, like writing prompt
templates; everyone else receives `404`.

A prompt may contain these placeholders, filled from the entry on every request:

| Placeholder | Value |
|-------------|-------|
| `{entry_title}` | Title of the entry |
| `{transcript}` | Full transcript text |
| `{speakers}` | Speakers field, empty when not set |
| `{additional_context}` | Additional context field, empty when not set |

The chat prompt is the only place the transcript reaches the chat model, so it
must contain `{transcript}`. A summary request also sends the transcript as the
user message. Literal braces are written as `{{` and `}}`. A blank prompt, an
unknown placeholder or an unmatched brace is refused with `422` and a `detail`
message saying what to fix.

### List system prompts
`GET /api/system-prompts/`

**Response:** Array of `{ "task", "body", "updated_at" }`.

---

### Update a system prompt
`PUT /api/system-prompts/{task}`

`task` is `chat` or `summary`.

**Request:**
```json
{ "body": "You summarize meeting transcripts from \"{entry_title}\" ..." }
```

**Response:** The updated prompt.

---

### Reset a system prompt
`POST /api/system-prompts/{task}/reset`

Restores the built-in default. **Response:** The updated prompt.

---

## Project Access Requests

A project is reachable at the permalink `/projects/{project_id}`. Anyone signed
in may look it up; joining it requires an owner's approval. These endpoints
exist only when `AUTH_MODE=oidc` — in `none` and `token` mode they return `404`,
because those modes share a single local user. `/preview` is the exception and
works in every mode.

### Preview a project
`GET /api/projects/{project_id}/preview`

Permalink landing data. Unlike `GET /api/projects/{project_id}`, this does not
return `404` for non-members: it deliberately reveals the name and owners to
whoever holds the project UUID.

**Response:**
```json
{
  "id": "8f3c1d2e-4b5a-4c6d-9e8f-0a1b2c3d4e5f",
  "name": "Q3 Customer Calls",
  "owners": [{ "display_name": "Ada Lovelace", "email": "ada@example.com" }],
  "my_role": null,
  "request_status": null,
  "request_id": null,
  "can_request": true
}
```

`404` only when no project with that id exists.

---

### Request access
`POST /api/projects/{project_id}/access-requests`

Ask the project's owners for membership. A previously denied request is reopened
rather than duplicated, so one user never produces more than one row.

**Request:**
```json
{ "message": "I'm joining the QBR team" }
```

`message` is optional and capped at 500 characters.

**Response:** Access request object with `status: pending`. Returns `409` when
the caller is already a member.

---

### Cancel your request
`DELETE /api/projects/{project_id}/access-requests/{request_id}`

Withdraw your own pending request. `404` if the request is not yours, `409` if
an owner has already decided it.

**Response:**
```json
{ "message": "Access request cancelled" }
```

---

### List access requests
`GET /api/projects/{project_id}/access-requests?status=pending`

Owner only. `status` accepts `pending` (default), `approved`, `denied`, or `all`.

**Response:**
```json
[
  {
    "id": "1f0e...",
    "project_id": "8f3c...",
    "user_id": "b21d...",
    "email": "bob@example.com",
    "display_name": "Bob Miller",
    "status": "pending",
    "message": "I'm joining the QBR team",
    "created_at": "2026-08-20T10:00:00Z",
    "decided_at": null,
    "decided_by_name": null
  }
]
```

---

### Approve a request
`POST /api/projects/{project_id}/access-requests/{request_id}/approve`

Owner only. Creates the membership with the chosen role and marks the request
approved. Calling it again on an approved request is a no-op.

**Request:**
```json
{ "role": "viewer" }
```

`role` defaults to `viewer`, the lowest role.

**Response:** Access request object with `status: approved`.

---

### Deny a request
`POST /api/projects/{project_id}/access-requests/{request_id}/deny`

Owner only. Keeps the row with `status: denied` plus the decider and timestamp.
The requester may ask again later.

**Response:** Access request object with `status: denied`.

---

## Admin

Platform statistics for the `/admin` dashboard, plus account activation and the
cross-user token management listed under *Personal access tokens*. Who may call
them depends on the auth mode: in `none` and `token` mode the single shared local
user is the admin, so they are available without extra configuration. In `oidc`
mode they are restricted to users listed in the `ADMIN_EMAILS` environment
variable, and changing that list requires an API restart. Callers who are not
admins receive `404` rather than `403`, so the area stays undiscoverable; this
holds for a non-admin's PAT too, whatever its scopes. The read endpoints accept
an admin's PAT carrying `admin:read`; the mutations require an interactive login.

### Platform statistics
`GET /api/admin/stats`

System-wide totals. User counts exclude the synthetic system user.
`entries_total` includes archived entries; `entries_archived` is reported as a
subset rather than subtracted.

**Response:**
```json
{
  "users_total": 12,
  "users_active_30d": 8,
  "users_new_30d": 2,
  "entries_total": 340,
  "entries_archived": 15,
  "entries_by_status": { "NEW": 1, "IN_PROGRESS": 2, "READY": 330, "COMPLETE": 5, "ERROR": 2 },
  "entries_by_source": { "upload": 200, "url": 140 },
  "storage_bytes_total": 10737418240,
  "duration_seconds_total": 432000.0,
  "words_total": 1250000,
  "projects_total": 6,
  "entries_missing_metrics": 0,
  "entries_unassigned": 0
}
```

`entries_missing_metrics` counts entries with no recorded size, duration, or
word count. When it is non-zero the totals are a lower bound. The API backfills
them in the background on every startup, so restarting it normally clears this;
some entries can never be completed (no object in S3, or a pasted transcript
with no audio) and keep counting. To run the backfill by hand (for example with
`BACKFILL_METRICS_ON_STARTUP=false`):

```bash
docker compose exec api python -m app.scripts.backfill_entry_metrics --dry-run
docker compose exec api python -m app.scripts.backfill_entry_metrics
```

The script is idempotent (only NULL fields are written) and accepts `--limit N`
to process at most N entries per run.

`entries_unassigned` counts entries with no owner (`user_id IS NULL`). They are
included in `entries_total` but belong to no row in `/api/admin/users`, so when
it is non-zero the per-user breakdown will not add up to the system totals. This
happens on OIDC deployments where `INITIAL_OWNER_EMAIL` was never set, leaving
pre-existing entries unclaimed.

---

### Per-user consumption
`GET /api/admin/users`

Per-user breakdown. Users with no entries still appear. The system user is
excluded unless it still owns entries, in which case it is listed with
`is_system: true` so the per-user rows reconcile with `entries_total`.

**Query params:** `skip` (default 0), `limit` (default 50, max 200),
`sort` (default `storage_bytes`), `order` (`asc` or `desc`, default `desc`).

`sort` must be one of `entry_count`, `storage_bytes`, `duration_seconds`,
`word_count`, `email`, `created_at`. Any other value returns `400` — sort keys
are resolved through a whitelist and never interpolated into SQL.

**Response:**
```json
{
  "total": 12,
  "users": [
    {
      "id": "b21d...",
      "email": "ada@corp.com",
      "display_name": "Ada Lovelace",
      "is_admin": true,
      "is_system": false,
      "created_at": "2026-01-15T09:30:00Z",
      "last_login_at": "2026-08-20T08:12:00Z",
      "entry_count": 42,
      "storage_bytes": 1073741824,
      "duration_seconds": 54000.0,
      "word_count": 180000,
      "error_count": 1,
      "project_count": 3
    }
  ]
}
```

---

## System

### Health check
`GET /health`

Returns `200 OK` when the service is running.

### API info
`GET /`

Returns API version and status.

## MCP access

An optional PAT-authenticated MCP endpoint is available at `/mcp`.
See [MCP setup, tools, and client examples](mcp.md).
