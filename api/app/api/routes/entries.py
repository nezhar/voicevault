from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session
from uuid import UUID
from datetime import datetime
from types import SimpleNamespace
import asyncio
import json
import re
from loguru import logger

from app.db.database import get_db
from app.models.entry import EntryStatus, SourceType
from app.models.user import User
from app.models.schemas import (
    EntryResponse,
    EntryCreate,
    EntryTranscriptCreate,
    EntryStatusUpdate,
    EntryArchiveUpdate,
    EntryMetadataUpdate,
    EntryProjectUpdate,
    EntryList,
    ChatRequest,
    ChatResponse,
    SummaryRequest,
    SummaryResponse,
    ASR_MODEL_DESCRIPTION,
    check_asr_model,
    SubtitleFormat,
    TranscriptAnnotationResponse,
    TranscriptCorrectionList,
    TranscriptLineResponse,
    TranscriptLinesResponse,
    TranscriptLineUpdate,
    _normalize_language,
)
from app.services.entry_service import EntryService, RecordingNotDeleted
from app.services.s3_service import S3Service
from app.services.chat_service import ChatService
from app.services.system_prompt_service import SystemPromptService
from app.services.entry_metrics import parse_json_list
from app.services import transcript_edit_service
from app.services.transcript_edit_service import TranscriptEditError
from app.services.subtitle_service import (
    SRT_ENCODING,
    SRT_MEDIA_TYPE,
    build_cues,
    content_disposition,
    subtitle_filenames,
    to_srt,
)
from app.services.authz import (
    AccessLevel,
    require_entry_access,
    require_project_editor,
)
from app.services.upload_service import ingest_upload
from app.core.auth import get_current_user
from app.core.callbacks import (
    CALLBACK_SECRET_DESCRIPTION,
    CALLBACK_URL_DESCRIPTION,
    normalize_callback,
)
from app.core.capabilities import Capability
from app.services.permission_service import current_effective, require_capability

router = APIRouter()


def _load_entry_or_404(db: Session, entry_id: UUID):
    entry = EntryService(db).get_entry(entry_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")
    return entry


def _entry_for(
    request: Request,
    db: Session,
    user: User,
    entry_id: UUID,
    level: AccessLevel,
    capability: Capability,
):
    """Load an entry the caller can reach (404/403 by role) and may act on
    with this capability in the entry's project (403)."""

    entry = _load_entry_or_404(db, entry_id)
    require_entry_access(db, entry, user, level)
    require_capability(request, db, user, capability, entry.project_id)
    return entry


@router.post("/upload", response_model=EntryResponse)
async def upload_file(
    request: Request,
    title: str = Form(...),
    file: UploadFile = File(...),
    language: str | None = Form(default=None),
    asr_model: str | None = Form(default=None, description=ASR_MODEL_DESCRIPTION),
    project_id: str | None = Form(default=None),
    callback_url: str | None = Form(default=None, description=CALLBACK_URL_DESCRIPTION),
    callback_secret: str | None = Form(
        default=None,
        description=CALLBACK_SECRET_DESCRIPTION,
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload audio or video file"""

    language = _normalize_language(language)
    try:
        callback_url, callback_secret = normalize_callback(
            callback_url,
            callback_secret,
        )
        asr_model = check_asr_model(asr_model)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    # form fields arrive as strings; treat "" like an omitted field
    try:
        target_project_id = UUID(project_id) if project_id else None
    except ValueError:
        raise HTTPException(status_code=422, detail="project_id must be a valid UUID")
    require_capability(
        request,
        db,
        current_user,
        Capability.ENTRIES_UPLOAD,
        target_project_id,
    )

    file.file.seek(0, 2)  # Seek to end
    file_size = file.file.tell()
    file.file.seek(0)  # Reset to beginning

    # Validation, entry creation and the S3 transfer; off the event loop
    # because a large upload would otherwise stall every other request.
    entry = await run_in_threadpool(
        ingest_upload,
        db,
        current_user,
        title=title,
        filename=file.filename,
        fileobj=file.file,
        size=file_size,
        content_type=file.content_type,
        language=language,
        asr_model=asr_model,
        project_id=target_project_id,
        callback_url=callback_url,
        callback_secret=callback_secret,
    )
    return EntryResponse.from_orm(entry)


@router.post("/url", response_model=EntryResponse)
async def create_from_url(
    request: Request,
    entry_data: EntryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create entry from URL"""

    if not entry_data.source_url:
        raise HTTPException(status_code=400, detail="source_url is required")

    # TODO: Validate URL and check if it's from supported services

    require_capability(
        request,
        db,
        current_user,
        Capability.ENTRIES_IMPORT_URL,
        entry_data.project_id,
    )
    if entry_data.project_id:
        require_project_editor(db, entry_data.project_id, current_user)

    entry_service = EntryService(db)
    entry = entry_service.create_entry(
        title=entry_data.title,
        source_type=SourceType.URL,
        source_url=str(entry_data.source_url),
        language=entry_data.language,
        asr_model=entry_data.asr_model,
        user_id=current_user.id,
        project_id=entry_data.project_id,
        callback_url=entry_data.callback_url,
        callback_secret=entry_data.callback_secret,
    )

    # TODO: Start background processing for URL download and ASR

    return EntryResponse.from_orm(entry)


@router.post("/transcript", response_model=EntryResponse)
async def create_from_transcript(
    request: Request,
    entry_data: EntryTranscriptCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Create entry from an existing transcript"""

    transcript = entry_data.transcript.strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="transcript is required")

    title = entry_data.title.strip() or "Transcript entry"

    require_capability(
        request,
        db,
        current_user,
        Capability.ENTRIES_IMPORT_TRANSCRIPT,
        entry_data.project_id,
    )
    if entry_data.project_id:
        require_project_editor(db, entry_data.project_id, current_user)

    entry_service = EntryService(db)
    entry = entry_service.create_transcript_entry(
        title=title,
        transcript=transcript,
        language=entry_data.language,
        user_id=current_user.id,
        project_id=entry_data.project_id,
    )

    return EntryResponse.from_orm(entry)


@router.get("/", response_model=EntryList)
async def get_entries(
    request: Request,
    page: int = 1,
    per_page: int = 12,
    search: str | None = None,
    archived: bool = False,
    project_id: str | None = None,
    owner: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get all entries with pagination and optional search"""

    parsed_project_id: UUID | None = None
    private_only = False
    if project_id == "none":
        private_only = True
    elif project_id:
        try:
            parsed_project_id = UUID(project_id)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid project_id")

    effective = current_effective(request, db, current_user)
    entry_service = EntryService(db)
    entries, total = entry_service.get_entries(
        allowed_projects=effective.projects_with(Capability.ENTRIES_VIEW),
        include_private=effective.includes_personal(Capability.ENTRIES_VIEW),
        user=current_user,
        page=page,
        per_page=per_page,
        search=search,
        archived=archived,
        project_id=parsed_project_id,
        private_only=private_only,
        owner_only=(owner == "me"),
    )

    total_pages = (total + per_page - 1) // per_page if total > 0 else 0

    return EntryList(
        entries=[EntryResponse.from_orm(entry) for entry in entries],
        total=total,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_previous=page > 1,
    )


@router.get("/corrections", response_model=TranscriptCorrectionList)
async def list_transcript_corrections(
    request: Request,
    project_id: UUID | None = None,
    search: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Word changes kept in manual transcript edits, across viewable entries.

    The memory of past corrections: most frequent first, so they can be applied
    to other transcripts.
    """

    effective = current_effective(request, db, current_user)
    return transcript_edit_service.correction_memory(
        db,
        current_user,
        allowed_projects=effective.projects_with(Capability.ENTRIES_VIEW),
        include_private=effective.includes_personal(Capability.ENTRIES_VIEW),
        project_id=project_id,
        search=search,
        limit=limit,
    )


@router.get("/{entry_id}", response_model=EntryResponse)
async def get_entry(
    entry_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get specific entry by ID"""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_VIEW,
    )

    return EntryResponse.from_orm(entry)


@router.put("/{entry_id}/status", response_model=EntryResponse)
async def update_entry_status(
    entry_id: UUID,
    status_update: EntryStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update entry status"""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.EDIT,
        Capability.ENTRIES_EDIT,
    )

    entry_service = EntryService(db)
    entry = entry_service.update_entry_status(entry_id, status_update.status)

    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    return EntryResponse.from_orm(entry)


@router.put("/{entry_id}/metadata", response_model=EntryResponse)
async def update_entry_metadata(
    entry_id: UUID,
    metadata_update: EntryMetadataUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update title/metadata and optionally requeue the entry for retranscription."""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.EDIT,
        Capability.ENTRIES_EDIT,
    )

    title = metadata_update.title.strip() if metadata_update.title else None
    if metadata_update.title is not None and not title:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    speakers = metadata_update.speakers.strip() if metadata_update.speakers else None
    additional_context = (
        metadata_update.additional_context.strip()
        if metadata_update.additional_context
        else None
    )

    regenerate = metadata_update.regenerate_transcript
    update_language = metadata_update.language_set
    if (
        not title
        and not speakers
        and not additional_context
        and not regenerate
        and not update_language
    ):
        raise HTTPException(
            status_code=400,
            detail=(
                "At least one of 'title', 'speakers', 'additional_context', "
                "'language', or 'regenerate_transcript' must be provided."
            ),
        )

    entry_service = EntryService(db)
    entry = entry_service.update_entry_metadata(
        entry_id=entry_id,
        speakers=speakers or None,
        additional_context=additional_context or None,
        title=title,
        language=metadata_update.language,
        update_language=update_language,
    )

    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    if regenerate:
        if not entry.file_path:
            raise HTTPException(
                status_code=400,
                detail="Cannot regenerate transcript: this entry has no audio file.",
            )
        if entry.status in (EntryStatus.NEW, EntryStatus.IN_PROGRESS):
            raise HTTPException(
                status_code=409,
                detail="Cannot regenerate transcript: the entry is already queued or processing.",
            )

        entry = entry_service.requeue_for_transcription(
            entry_id,
            asr_model=metadata_update.asr_model,
        )
        if not entry:
            raise HTTPException(status_code=404, detail="Entry not found")

    return EntryResponse.from_orm(entry)


@router.get("/{entry_id}/transcript/lines", response_model=TranscriptLinesResponse)
async def get_transcript_lines(
    entry_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The transcript as editable lines, each with its ASR text and current text."""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_VIEW,
    )
    return transcript_edit_service.transcript_lines(db, entry)


@router.put(
    "/{entry_id}/transcript/lines/{line_index}",
    response_model=TranscriptLineResponse,
)
async def edit_transcript_line(
    entry_id: UUID,
    line_index: int,
    line_update: TranscriptLineUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Replace one line's text; the change is stored as an annotation."""

    _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.EDIT,
        Capability.ENTRIES_EDIT,
    )
    try:
        return transcript_edit_service.edit_line(
            db,
            entry_id,
            line_index,
            line_update.text,
            current_user,
            expected_text=line_update.expected_text,
        )
    except TranscriptEditError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail)


@router.get(
    "/{entry_id}/annotations",
    response_model=list[TranscriptAnnotationResponse],
)
async def list_transcript_annotations(
    entry_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Every manual edit of the transcript, newest first, deactivated ones included."""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_VIEW,
    )
    return transcript_edit_service.annotation_history(db, entry)


@router.put("/{entry_id}/archive", response_model=EntryResponse)
async def update_entry_archive(
    entry_id: UUID,
    archive_update: EntryArchiveUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Archive or unarchive an entry"""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.EDIT,
        Capability.ENTRIES_EDIT,
    )

    entry_service = EntryService(db)

    try:
        entry = entry_service.set_entry_archived(entry_id, archive_update.archived)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not entry:
        raise HTTPException(status_code=404, detail="Entry not found")

    return EntryResponse.from_orm(entry)


@router.delete("/{entry_id}")
async def delete_entry(
    entry_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an entry and its recording; 503 keeps both when storage is unavailable"""

    _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.OWNER,
        Capability.ENTRIES_DELETE,
    )

    entry_service = EntryService(db)
    try:
        success = await run_in_threadpool(entry_service.delete_entry, entry_id)
    except RecordingNotDeleted:
        raise HTTPException(
            status_code=503,
            detail="The recording could not be deleted from storage, so the entry "
            "was kept. Try again later.",
        ) from None

    if not success:
        raise HTTPException(status_code=404, detail="Entry not found")

    return {"message": "Entry deleted successfully"}


@router.put("/{entry_id}/project", response_model=EntryResponse)
async def move_entry_to_project(
    entry_id: UUID,
    data: EntryProjectUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Move an entry into a project or back to private (project_id=null).

    Moving requires entry ownership; the target project needs editor+ role.
    Removing from a project is allowed for the entry owner or project editors+.
    """

    entry = _load_entry_or_404(db, entry_id)

    if data.project_id is not None:
        # into a project: must own the entry AND be editor+ in the target
        # (OWNER access never passes for non-owners, so past this line the
        # caller is the entry owner — no separate source-side check needed)
        if entry.user_id != current_user.id:
            require_entry_access(db, entry, current_user, AccessLevel.OWNER)
        require_project_editor(db, data.project_id, current_user)
    else:
        # out of a project: entry owner or editor+ in the current project
        require_entry_access(db, entry, current_user, AccessLevel.EDIT)

    # Moving changes both sides: it needs entries.edit where the entry is and
    # where it goes (None = the owner's private entries).
    require_capability(
        request,
        db,
        current_user,
        Capability.ENTRIES_EDIT,
        entry.project_id,
    )
    require_capability(
        request,
        db,
        current_user,
        Capability.ENTRIES_EDIT,
        data.project_id,
    )

    entry = EntryService(db).set_entry_project(entry, data.project_id)
    return EntryResponse.from_orm(entry)


# A comment line this often keeps proxies from closing a quiet event stream.
_CHAT_KEEPALIVE_SECONDS = 15


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event)}\n\n"


async def _chat_events(chat_service: ChatService, entry, message, history, prompt_body):
    """The chat as server-sent events: progress, then answer or error."""

    events: asyncio.Queue = asyncio.Queue()

    async def answer():
        try:
            reply = await chat_service.chat_with_entry(
                entry=entry,
                user_message=message,
                conversation_history=history,
                prompt_body=prompt_body,
                on_progress=events.put,
            )
            response = ChatResponse(
                message=reply,
                timestamp=datetime.utcnow(),
                model=chat_service.model,
            )
            await events.put({"type": "answer", **response.model_dump(mode="json")})
        except Exception as e:
            logger.error(f"Chat error for entry {entry.id}: {str(e)}")
            await events.put(
                {"type": "error", "detail": "Failed to generate chat response"},
            )

    task = asyncio.create_task(answer())
    try:
        while True:
            try:
                event = await asyncio.wait_for(
                    events.get(),
                    _CHAT_KEEPALIVE_SECONDS,
                )
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            yield _sse(event)
            if event["type"] in ("answer", "error"):
                return
    finally:
        # The client went away: stop paying for the remaining LLM calls.
        task.cancel()


@router.post(
    "/{entry_id}/chat",
    response_model=ChatResponse,
    responses={
        200: {
            "content": {
                "text/event-stream": {
                    "description": (
                        "Sent instead of JSON when the request accepts "
                        "text/event-stream: progress events, then answer or error"
                    ),
                },
            },
        },
    },
)
async def chat_with_entry(
    entry_id: UUID,
    chat_request: ChatRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Chat about an entry's transcript using the configured LLM.

    A transcript longer than CHAT_CHUNK_SIZE is read section by section first.
    With `Accept: text/event-stream` the reply is a stream of `data: {json}`
    events: `progress` (`stage` `map` with `done`/`total`, then `reduce`), then
    `answer` (`message`, `timestamp`, `model`) or `error` (`detail`). `model`
    picks one of the LLM models GET /api/models offers.
    """

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_CHAT,
    )

    if not entry.transcript:
        raise HTTPException(
            status_code=400,
            detail="Entry must have a transcript to chat about. Please wait for processing to complete.",
        )

    if entry.status != EntryStatus.READY:
        raise HTTPException(
            status_code=400,
            detail=f"Entry is not ready for chat. Current status: {entry.status.value}",
        )

    # Initialize chat service
    try:
        chat_service = ChatService(model=chat_request.model)
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))

    # Convert conversation history to dict format
    conversation_history = None
    if chat_request.conversation_history:
        conversation_history = [
            {"role": msg.role, "content": msg.content}
            for msg in chat_request.conversation_history
        ]

    prompt_body = SystemPromptService(db).get_prompt("chat")

    if "text/event-stream" in request.headers.get("accept", ""):
        # The database session closes before the stream runs: keep only what
        # the prompts read.
        snapshot = SimpleNamespace(
            id=entry.id,
            title=entry.title,
            transcript=entry.transcript,
            speakers=entry.speakers,
            additional_context=entry.additional_context,
        )
        return StreamingResponse(
            _chat_events(
                chat_service,
                snapshot,
                chat_request.message,
                conversation_history,
                prompt_body,
            ),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                # nginx (ui/nginx.conf) must pass each event on at once
                "X-Accel-Buffering": "no",
            },
        )

    try:
        # Generate response
        response_message = await chat_service.chat_with_entry(
            entry=entry,
            user_message=chat_request.message,
            conversation_history=conversation_history,
            prompt_body=prompt_body,
        )

        return ChatResponse(
            message=response_message,
            timestamp=datetime.utcnow(),
            model=chat_service.model,
        )

    except Exception as e:
        logger.error(f"Chat error for entry {entry_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to generate chat response")


_RANGE_HEADER = re.compile(r"^bytes=(\d*)-(\d*)$")
_AUDIO_STREAM_CHUNK = 64 * 1024  # 64 KiB per S3 read


@router.get("/{entry_id}/audio")
async def stream_entry_audio(
    entry_id: UUID,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Stream the entry's audio file with HTTP Range support."""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_VIEW,
    )
    if not entry.file_path:
        raise HTTPException(
            status_code=404,
            detail="Audio not available for this entry",
        )

    s3_service = S3Service()
    info = s3_service.get_file_info(entry.file_path)
    if not info:
        raise HTTPException(status_code=404, detail="Audio file missing in storage")

    total_size = int(info.get("size") or 0)
    content_type = info.get("content_type") or "audio/mpeg"

    range_header = request.headers.get("range") or request.headers.get("Range")
    start = 0
    end = total_size - 1 if total_size else 0
    is_partial = False

    if range_header and total_size:
        match = _RANGE_HEADER.match(range_header.strip())
        if not match:
            raise HTTPException(status_code=416, detail="Invalid Range header")
        start_str, end_str = match.group(1), match.group(2)
        if start_str:
            start = int(start_str)
            end = int(end_str) if end_str else total_size - 1
        elif end_str:
            # Suffix range: last N bytes
            suffix = int(end_str)
            start = max(total_size - suffix, 0)
            end = total_size - 1
        if start > end or end >= total_size:
            raise HTTPException(
                status_code=416,
                detail="Range not satisfiable",
                headers={"Content-Range": f"bytes */{total_size}"},
            )
        is_partial = True

    s3_range = f"bytes={start}-{end}" if total_size else None

    try:
        kwargs = {
            "Bucket": s3_service.bucket_name,
            "Key": entry.file_path,
        }
        if s3_range:
            kwargs["Range"] = s3_range
        s3_response = s3_service.s3_client.get_object(**kwargs)
    except Exception as exc:
        logger.error(f"Failed to fetch audio for entry {entry_id}: {exc}")
        raise HTTPException(
            status_code=500,
            detail="Failed to fetch audio from storage",
        )

    body = s3_response["Body"]

    def iter_chunks():
        try:
            while True:
                chunk = body.read(_AUDIO_STREAM_CHUNK)
                if not chunk:
                    break
                yield chunk
        finally:
            body.close()

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(end - start + 1) if total_size else "0",
        "Cache-Control": "private, max-age=0, no-cache",
    }
    if is_partial:
        headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"

    return StreamingResponse(
        iter_chunks(),
        status_code=206 if is_partial else 200,
        media_type=content_type,
        headers=headers,
    )


@router.get(
    "/{entry_id}/subtitles",
    response_class=Response,
    responses={
        200: {"content": {SRT_MEDIA_TYPE: {}}, "description": "Subtitle file"},
        404: {"description": "Entry not found or no timestamps available"},
    },
)
async def download_entry_subtitles(
    entry_id: UUID,
    request: Request,
    format: SubtitleFormat = SubtitleFormat.SRT,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Download the transcript as a subtitle file built from ASR timestamps."""

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.VIEW,
        Capability.ENTRIES_EXPORT,
    )

    cues = build_cues(
        parse_json_list(entry.transcript_segments),
        parse_json_list(entry.transcript_words),
    )
    if not cues:
        raise HTTPException(
            status_code=404,
            detail="Timestamps are not available for this entry",
        )

    ascii_name, unicode_name = subtitle_filenames(entry, format.value)
    return Response(
        content=to_srt(cues).encode(SRT_ENCODING),
        media_type=f"{SRT_MEDIA_TYPE}; charset=utf-8",
        headers={
            "Content-Disposition": content_disposition(ascii_name, unicode_name),
            "Cache-Control": "private, no-cache",
        },
    )


@router.post("/{entry_id}/summary", response_model=SummaryResponse)
async def generate_entry_summary(
    entry_id: UUID,
    request: Request,
    summary_request: SummaryRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Generate an AI summary of the entry's transcript.

    The body is optional; `model` picks one of the LLM models GET /api/models
    offers. The model is stored with the summary (`summary_model`).
    """

    entry = _entry_for(
        request,
        db,
        current_user,
        entry_id,
        AccessLevel.EDIT,
        Capability.ENTRIES_SUMMARIZE,
    )

    entry_service = EntryService(db)

    if not entry.transcript:
        raise HTTPException(
            status_code=400,
            detail="Entry must have a transcript to summarize",
        )

    if entry.status != EntryStatus.READY:
        raise HTTPException(
            status_code=400,
            detail=f"Entry is not ready for summary. Current status: {entry.status.value}",
        )

    # Initialize chat service
    try:
        chat_service = ChatService(
            model=summary_request.model if summary_request else None,
        )
    except ValueError as e:
        raise HTTPException(status_code=500, detail=str(e))

    try:
        # Generate summary
        summary = await chat_service.generate_summary(
            entry,
            prompt_body=SystemPromptService(db).get_prompt("summary"),
        )

        # Update entry with summary
        entry_service.update_entry_summary(entry_id, summary, chat_service.model)

        return SummaryResponse(
            summary=summary,
            timestamp=datetime.utcnow(),
            model=chat_service.model,
        )

    except Exception as e:
        logger.error(f"Summary generation error for entry {entry_id}: {str(e)}")
        raise HTTPException(status_code=500, detail="Failed to generate summary")
