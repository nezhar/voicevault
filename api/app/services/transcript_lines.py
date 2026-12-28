"""Transcript lines, the units a person edits, and the final text built from them.

Lines always come from the ASR output, which an edit never changes, so a line
keeps its index for as long as the transcript exists:

- segments, whose punctuated text is also what subtitles use: one line each;
- otherwise words, grouped into lines like the audio player groups them;
- otherwise plain text (a pasted transcript): each paragraph cut at sentence
  ends into lines of about PLAIN_LINE_CHARS characters, without timecodes.

`apply_edits` writes the edited line texts back into the text, segments and
words. Edited words get timestamps spread over their line by length, so the
player and subtitles keep following the audio.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

# Same grouping as the audio player (ui/src/components/TranscriptTimestampModal.tsx).
LINE_PAUSE_SECONDS = 0.6
LINE_MAX_DURATION_SECONDS = 10
LINE_MAX_WORDS = 18
SENTENCE_END = re.compile(r"[.!?…][\"')\]]?$")

PLAIN_LINE_CHARS = 300
_SENTENCE_BREAK = re.compile(r"[.!?…。！？][\"')\]»”」』]*(\s+)")
_PARAGRAPH = re.compile(r"[^\n]+")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Line:
    index: int
    text: str
    start: float | None = None
    end: float | None = None
    speaker: str | None = None
    # Where the line comes from: a segment, a run of words [first, stop) or a
    # character span [start, stop) of a plain transcript.
    segment: int | None = None
    words: tuple[int, int] | None = None
    span: tuple[int, int] | None = None

    @property
    def timed(self) -> bool:
        return self.start is not None


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _timed(item: Any, text_key: str) -> bool:
    return (
        isinstance(item, dict)
        and _number(item.get("start"))
        and _number(item.get("end"))
        and isinstance(item.get(text_key), str)
        and bool(item[text_key].strip())
    )


def _speaker(item: dict[str, Any]) -> str | None:
    speaker = item.get("speaker")
    return speaker if isinstance(speaker, str) and speaker else None


def build_lines(
    transcript: str | None,
    segments: list[Any] | None,
    words: list[Any] | None,
) -> list[Line]:
    """The editable lines of an ASR output, in transcript order."""

    timed_segments = [
        (position, segment)
        for position, segment in enumerate(segments or [])
        if _timed(segment, "text")
    ]
    if timed_segments:
        return [
            Line(
                index=index,
                text=" ".join(segment["text"].split()),
                start=float(segment["start"]),
                end=float(segment["end"]),
                speaker=_speaker(segment),
                segment=position,
            )
            for index, (position, segment) in enumerate(timed_segments)
        ]
    if words and any(_timed(word, "word") for word in words):
        return _word_lines(words)
    if transcript and transcript.strip():
        return _plain_lines(transcript)
    return []


def _word_lines(words: list[Any]) -> list[Line]:
    groups: list[list[int]] = []
    current: list[int] = []
    for position, word in enumerate(words):
        if not _timed(word, "word"):
            continue
        if current:
            previous = words[current[-1]]
            first = words[current[0]]
            if (
                word["start"] - previous["end"] >= LINE_PAUSE_SECONDS
                or SENTENCE_END.search(previous["word"].strip())
                or previous["end"] - first["start"] >= LINE_MAX_DURATION_SECONDS
                or len(current) >= LINE_MAX_WORDS
            ):
                groups.append(current)
                current = []
        current.append(position)
    if current:
        groups.append(current)

    return [
        Line(
            index=index,
            text=" ".join(words[position]["word"].strip() for position in group),
            start=float(words[group[0]]["start"]),
            end=float(words[group[-1]]["end"]),
            speaker=_speaker(words[group[0]]),
            words=(group[0], group[-1] + 1),
        )
        for index, group in enumerate(groups)
    ]


def _plain_lines(transcript: str) -> list[Line]:
    spans: list[tuple[int, int]] = []
    for paragraph in _PARAGRAPH.finditer(transcript):
        pieces = [
            piece
            for start, stop in _sentences(paragraph.group(), paragraph.start())
            for piece in _bounded(transcript, start, stop)
        ]
        first = last = None
        for start, stop in pieces:
            if first is not None and stop - first > PLAIN_LINE_CHARS:
                spans.append((first, last))
                first = None
            if first is None:
                first = start
            last = stop
        if first is not None:
            spans.append((first, last))
    return [
        Line(index=index, text=transcript[start:stop], span=(start, stop))
        for index, (start, stop) in enumerate(spans)
    ]


def _sentences(paragraph: str, offset: int) -> list[tuple[int, int]]:
    """Character spans of a paragraph's sentences, surrounding spaces excluded."""

    spans = []
    position = 0
    for match in _SENTENCE_BREAK.finditer(paragraph):
        spans.append((position, match.start(1)))
        position = match.end()
    spans.append((position, len(paragraph)))

    stripped = []
    for start, stop in spans:
        text = paragraph[start:stop]
        if text.strip():
            start += len(text) - len(text.lstrip())
            stop -= len(text) - len(text.rstrip())
            stripped.append((offset + start, offset + stop))
    return stripped


def _bounded(transcript: str, start: int, stop: int) -> list[tuple[int, int]]:
    """A sentence longer than PLAIN_LINE_CHARS cut at spaces, or anywhere without one.

    Keeps every line short enough to send back as an edit, however the
    transcript was written.
    """

    spans = []
    while stop - start > PLAIN_LINE_CHARS:
        window = transcript[start : start + PLAIN_LINE_CHARS + 1]
        gaps = [gap for gap in _SPACE.finditer(window) if gap.start() > 0]
        if gaps:
            spans.append((start, start + gaps[-1].start()))
            start += gaps[-1].end()
            # The gap may run on past the window.
            while start < stop and transcript[start].isspace():
                start += 1
        else:
            spans.append((start, start + PLAIN_LINE_CHARS))
            start += PLAIN_LINE_CHARS
    spans.append((start, stop))
    return spans


def normalize_text(line: Line, text: str) -> str:
    """Timed lines are single lines of words; plain lines keep their breaks."""

    return " ".join(text.split()) if line.timed else text.strip()


def apply_edits(
    transcript: str | None,
    segments: list[Any] | None,
    words: list[Any] | None,
    lines: list[Line],
    edits: dict[int, str],
) -> tuple[str | None, list[Any] | None, list[Any] | None]:
    """The final transcript text, segments and words with `edits` applied.

    `edits` maps line indexes to their new text. Inputs are not modified.
    """

    edited = [lines[index] for index in sorted(edits)]
    if not edited:
        return transcript, segments, words

    if edited[0].span is not None:
        return (
            _splice(
                transcript or "",
                [(line.span, edits[line.index]) for line in edited],
            ),
            segments,
            words,
        )

    new_segments = segments
    new_words = list(words) if words else words
    if edited[0].segment is not None:
        new_segments = list(segments or [])
        for line in edited:
            original = new_segments[line.segment]
            text = edits[line.index]
            # Keep the provider's leading space, as Whisper segment texts have one.
            lead = original["text"][
                : len(original["text"]) - len(original["text"].lstrip())
            ]
            new_segments[line.segment] = {
                **original,
                "text": lead + text if text else "",
            }
        if new_words:
            new_words = _retime_ranges(new_words, edited, edits)
    else:
        for line in reversed(edited):
            first, stop = line.words
            new_words[first:stop] = _spread(edits[line.index], line)

    return _final_text(transcript, lines, edits), new_segments, new_words


def _final_text(
    transcript: str | None,
    lines: list[Line],
    edits: dict[int, str],
) -> str:
    """Splice the edits into the ASR text, or rebuild it when its lines cannot be found."""

    spans = _locate(transcript or "", lines)
    if spans is not None:
        return _splice(
            transcript or "",
            [(spans[index], text) for index, text in sorted(edits.items())],
        )
    texts = (edits.get(line.index, line.text) for line in lines)
    return " ".join(text for text in texts if text)


def _locate(transcript: str, lines: list[Line]) -> list[tuple[int, int]] | None:
    spans = []
    position = 0
    for line in lines:
        found = transcript.find(line.text, position)
        if found < 0:
            return None
        position = found + len(line.text)
        spans.append((found, position))
    return spans


def _splice(text: str, replacements: list[tuple[tuple[int, int], str]]) -> str:
    """Replace character spans, from the last one back; a removed line takes one gap with it."""

    for (start, stop), new in sorted(replacements, reverse=True):
        if not new:
            if stop < len(text) and text[stop].isspace():
                while stop < len(text) and text[stop] in " \t":
                    stop += 1
            else:
                while start > 0 and text[start - 1] in " \t":
                    start -= 1
        text = text[:start] + new + text[stop:]
    return text


def _retime_ranges(
    words: list[Any],
    edited: list[Line],
    edits: dict[int, str],
) -> list[Any]:
    """Replace the words inside each edited segment by its new text."""

    def owner(word: Any) -> Line | None:
        if not _timed(word, "word"):
            return None
        middle = (word["start"] + word["end"]) / 2
        for line in edited:
            if line.start <= middle <= line.end:
                return line
        return None

    keyed = []
    last_start = 0.0
    for word in words:
        if _timed(word, "word"):
            last_start = word["start"]
        if owner(word) is None:
            # Untimed words stay right after the word before them.
            keyed.append((last_start, word))
    for line in edited:
        keyed.extend((word["start"], word) for word in _spread(edits[line.index], line))
    # Stable: words with the same start keep their order.
    return [word for _, word in sorted(keyed, key=lambda pair: pair[0])]


def _spread(text: str, line: Line) -> list[dict[str, Any]]:
    """Words of a new line text, timed across the line in proportion to length."""

    tokens = text.split()
    if not tokens:
        return []
    total = sum(len(token) + 1 for token in tokens)
    duration = max(line.end - line.start, 0.0)
    words = []
    position = line.start
    for token in tokens:
        length = duration * (len(token) + 1) / total
        word: dict[str, Any] = {
            "word": token,
            "start": round(position, 3),
            "end": round(position + length, 3),
        }
        if line.speaker:
            word["speaker"] = line.speaker
        words.append(word)
        position += length
    words[-1]["end"] = round(line.end, 3)
    return words


# Words (with inner apostrophes and hyphens) and single punctuation marks, so
# "noon." -> "one." is the change "noon" -> "one".
_TOKEN = re.compile(r"\w+(?:['’-]\w+)*|[^\w\s]")


# SequenceMatcher compares every pair of equal words, over and over: a line of a few
# repeated words takes minutes. A correction has a few hundred such pairs; a text
# above the limit was rewritten and counts as one change.
_MAX_EQUAL_PAIRS = 5000


def word_changes(before: str, after: str) -> list[dict[str, str]]:
    """The words an edit replaced, inserted or removed, as they read in each text."""

    old = list(_TOKEN.finditer(before))
    new = list(_TOKEN.finditer(after))
    old_words = [token.group() for token in old]
    new_words = [token.group() for token in new]

    counts = Counter(new_words)
    pairs = sum(count * counts[word] for word, count in Counter(old_words).items())
    if pairs > _MAX_EQUAL_PAIRS:
        opcodes = _one_change(old_words, new_words)
    else:
        opcodes = SequenceMatcher(
            None,
            old_words,
            new_words,
            autojunk=False,
        ).get_opcodes()

    def text(tokens, first, stop, source):
        return (
            source[tokens[first].start() : tokens[stop - 1].end()]
            if stop > first
            else ""
        )

    return [
        {"from": text(old, i1, i2, before), "to": text(new, j1, j2, after)}
        for tag, i1, i2, j1, j2 in opcodes
        if tag != "equal"
    ]


def _one_change(old: list[str], new: list[str]) -> list[tuple[str, int, int, int, int]]:
    """Everything between the common start and the common end, as one opcode."""

    if old == new:
        return []
    shorter = min(len(old), len(new))
    start = 0
    while start < shorter and old[start] == new[start]:
        start += 1
    end = 0
    while end < shorter - start and old[-1 - end] == new[-1 - end]:
        end += 1
    return [("replace", start, len(old) - end, start, len(new) - end)]
