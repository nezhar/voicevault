"""Manual transcript edits, recorded as annotations.

An edit replaces the text of one line (see `transcript_lines`). The ASR output
is copied to `entries.original_*` on the first edit; `transcript`,
`transcript_segments` and `transcript_words` then hold the final version with
every current edit applied, so chat, summaries, subtitles, MCP and search use
it without knowing about edits. Each edit adds a `TranscriptAnnotation` row
and none is deleted: reverting a line is an edit back to its original text.
When the last edit is reverted the ASR output is restored unchanged.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.entry import Entry, EntryStatus
from app.models.transcript_annotation import TranscriptAnnotation
from app.models.user import User
from app.services.authz import viewable_entries_filter
from app.services.entry_metrics import count_words, parse_json_list
from app.services.transcript_lines import (
    Line,
    apply_edits,
    build_lines,
    normalize_text,
    word_changes,
)

EDITABLE_STATUSES = (EntryStatus.READY, EntryStatus.COMPLETE)


class TranscriptEditError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@dataclass
class LineView:
    line: Line
    text: str
    annotation: TranscriptAnnotation | None

    def as_dict(self) -> dict[str, Any]:
        edited = self.annotation is not None
        return {
            "index": self.line.index,
            "start": self.line.start,
            "end": self.line.end,
            "speaker": self.line.speaker,
            "text": self.text,
            "original_text": self.line.text,
            "edited": edited,
            "edited_at": self.annotation.created_at if edited else None,
            "edited_by": (
                self.annotation.author.display_name
                if edited and self.annotation.author
                else None
            ),
        }


def _asr_output(entry: Entry) -> tuple[str | None, list | None, list | None]:
    if entry.original_transcript is not None:
        return (
            entry.original_transcript,
            parse_json_list(entry.original_transcript_segments),
            parse_json_list(entry.original_transcript_words),
        )
    return (
        entry.transcript,
        parse_json_list(entry.transcript_segments),
        parse_json_list(entry.transcript_words),
    )


def _active_annotations(db: Session, entry_id: UUID) -> list[TranscriptAnnotation]:
    return (
        db.query(TranscriptAnnotation)
        .filter(
            TranscriptAnnotation.entry_id == entry_id,
            TranscriptAnnotation.active.is_(True),
        )
        .order_by(TranscriptAnnotation.created_at)
        .all()
    )


def _current(
    lines: list[Line],
    annotations: list[TranscriptAnnotation],
) -> dict[int, TranscriptAnnotation]:
    """The annotation that gives each edited line its text."""

    latest: dict[int, TranscriptAnnotation] = {}
    for annotation in annotations:
        index = annotation.line_index
        # A line whose ASR text differs is not the line that was edited.
        if 0 <= index < len(lines) and annotation.original_text == lines[index].text:
            latest[index] = annotation
    return {
        index: annotation
        for index, annotation in latest.items()
        if annotation.text != lines[index].text
    }


def transcript_lines(db: Session, entry: Entry) -> dict[str, Any]:
    lines = build_lines(*_asr_output(entry))
    current = _current(lines, _active_annotations(db, entry.id))
    return {
        "timed": bool(lines) and lines[0].timed,
        "edited": bool(current),
        "lines": [
            LineView(
                line,
                current[line.index].text if line.index in current else line.text,
                current.get(line.index),
            ).as_dict()
            for line in lines
        ],
    }


def edit_line(
    db: Session,
    entry_id: UUID,
    index: int,
    text: str,
    user: User,
    expected_text: str | None = None,
) -> dict[str, Any]:
    """Set the text of one line; returns the line as `transcript_lines` lists it."""

    # Serialise edits of one entry: each rebuilds the final transcript. Only the
    # entry row: PostgreSQL refuses FOR UPDATE on the eager-loaded owner join.
    entry = db.query(Entry).filter(Entry.id == entry_id).with_for_update(of=Entry).one()
    transcript, segments, words = _asr_output(entry)
    if entry.status not in EDITABLE_STATUSES or not transcript:
        raise TranscriptEditError(
            409,
            "The transcript can only be edited once it is ready",
        )

    lines = build_lines(transcript, segments, words)
    if not 0 <= index < len(lines):
        raise TranscriptEditError(404, "Transcript line not found")
    line = lines[index]
    current = _current(lines, _active_annotations(db, entry.id))
    before = current[index].text if index in current else line.text
    if expected_text is not None and normalize_text(line, expected_text) != before:
        raise TranscriptEditError(
            409,
            "This line was changed in the meantime; reload the transcript",
        )

    new = normalize_text(line, text)
    if new == before:
        return LineView(line, before, current.get(index)).as_dict()

    annotation = TranscriptAnnotation(
        entry_id=entry.id,
        user_id=user.id,
        line_index=index,
        start=line.start,
        end=line.end,
        original_text=line.text,
        previous_text=before,
        text=new,
    )
    db.add(annotation)
    db.flush()
    if new == line.text:
        current.pop(index, None)
    else:
        current[index] = annotation

    if current:
        if entry.original_transcript is None:
            entry.original_transcript = entry.transcript
            entry.original_transcript_segments = entry.transcript_segments
            entry.original_transcript_words = entry.transcript_words
        final_text, final_segments, final_words = apply_edits(
            transcript,
            segments,
            words,
            lines,
            {i: a.text for i, a in current.items()},
        )
        entry.transcript = final_text
        entry.transcript_segments = _dump(final_segments)
        entry.transcript_words = _dump(final_words)
    elif entry.original_transcript is not None:
        # Every line is back to the ASR text: restore it exactly.
        entry.transcript = entry.original_transcript
        entry.transcript_segments = entry.original_transcript_segments
        entry.transcript_words = entry.original_transcript_words
        entry.original_transcript = None
        entry.original_transcript_segments = None
        entry.original_transcript_words = None
    entry.word_count = count_words(
        entry.transcript,
        parse_json_list(entry.transcript_words),
    )
    db.commit()
    db.refresh(annotation)

    return LineView(
        line,
        new,
        current.get(index),
    ).as_dict()


def annotation_history(db: Session, entry: Entry) -> list[TranscriptAnnotation]:
    """Every edit of the entry, newest first, including deactivated ones."""

    return (
        db.query(TranscriptAnnotation)
        .filter(TranscriptAnnotation.entry_id == entry.id)
        .order_by(TranscriptAnnotation.created_at.desc())
        .all()
    )


def correction_memory(
    db: Session,
    user: User,
    allowed_projects: set[UUID] | None = None,
    include_private: bool = True,
    project_id: UUID | None = None,
    search: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Corrections people kept, across the entries the caller may view.

    A line counts with its last edit, also after a retranscription: a correction
    reverted later is dropped. Identical word changes are merged and ranked by
    how often they were made, so recurring fixes (names, terms, typical ASR
    mistakes) come first.
    """

    entries = select(Entry.id).where(
        viewable_entries_filter(user, allowed_projects, include_private),
    )
    if project_id is not None:
        entries = entries.where(Entry.project_id == project_id)
    annotations = (
        db.query(TranscriptAnnotation)
        .filter(TranscriptAnnotation.entry_id.in_(entries))
        .order_by(TranscriptAnnotation.created_at, TranscriptAnnotation.id)
        .all()
    )
    last: dict[tuple, TranscriptAnnotation] = {}
    for annotation in annotations:
        last[(annotation.entry_id, annotation.line_index, annotation.original_text)] = (
            annotation
        )

    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for annotation in last.values():
        if annotation.text == annotation.original_text:
            continue
        # count is lines: a change made twice in one line counts once.
        changes = dict.fromkeys(
            (change["from"], change["to"])
            for change in word_changes(annotation.original_text, annotation.text)
        )
        for key in changes:
            item = merged.setdefault(
                key,
                {
                    "from": key[0],
                    "to": key[1],
                    "count": 0,
                    "entries": set(),
                    "last_used_at": None,
                },
            )
            item["count"] += 1
            item["entries"].add(annotation.entry_id)
            if (
                item["last_used_at"] is None
                or annotation.created_at > item["last_used_at"]
            ):
                item["last_used_at"] = annotation.created_at

    needle = search.casefold() if search else None
    corrections = [
        {**item, "entries": len(item["entries"])}
        for item in merged.values()
        if needle is None
        or needle in item["from"].casefold()
        or needle in item["to"].casefold()
    ]
    corrections.sort(
        key=lambda item: (-item["count"], -item["last_used_at"].timestamp()),
    )
    return {"total": len(corrections), "corrections": corrections[:limit]}


def forget_edits(db: Session, entry: Entry) -> None:
    """Before a retranscription: the ASR output and the edits on it are replaced.

    The annotations stay, deactivated, as the record of past corrections.
    The caller commits.
    """

    entry.original_transcript = None
    entry.original_transcript_segments = None
    entry.original_transcript_words = None
    db.execute(
        update(TranscriptAnnotation)
        .where(TranscriptAnnotation.entry_id == entry.id)
        .values(active=False),
    )


def _dump(items: list | None) -> str | None:
    return json.dumps(items, ensure_ascii=False) if items else None
