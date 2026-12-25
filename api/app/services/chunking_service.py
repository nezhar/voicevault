"""Split a long transcript into overlapping sections for map-reduce."""

import re
from dataclasses import dataclass

# Provider-agnostic token estimate. Close for English; text in other languages
# and scripts usually needs more tokens per character.
CHARS_PER_TOKEN = 4

# End of a sentence: punctuation, optional closing quotes or brackets, a space.
_SENTENCE_END = re.compile(r"[.!?…][\"')\]]*\s")


@dataclass(frozen=True)
class Chunk:
    index: int
    text: str
    start: int
    end: int


def estimate_tokens(text: str) -> int:
    return len(text) // CHARS_PER_TOKEN


def split_transcript(text: str, size: int, overlap: int) -> list[Chunk]:
    """Split text into sections of at most about `size` tokens.

    Consecutive sections share about `overlap` tokens, so a passage cut at a
    boundary is still seen whole once. Cuts fall after a sentence where
    possible, else after a word, else mid-word. Every cut lies in the second
    half of what the section adds beyond the overlap, so each section moves at
    least that far: unpunctuated text cannot make it crawl. Deterministic.
    """

    if not text or not text.strip():
        return []
    window = size * CHARS_PER_TOKEN
    overlap_chars = min(overlap * CHARS_PER_TOKEN, window // 2)
    if len(text) <= window:
        return [Chunk(0, text, 0, len(text))]

    chunks: list[Chunk] = []
    start = 0
    while True:
        end = min(start + window, len(text))
        if end < len(text):
            earliest = overlap_chars + (window - overlap_chars) // 2
            end = start + _cut(text[start:end], earliest)
        chunks.append(Chunk(len(chunks), text[start:end], start, end))
        if end >= len(text):
            return chunks
        start = end - overlap_chars
        # Begin the next section on a word, unless that skips the overlap.
        space = text.find(" ", start, end)
        if space != -1:
            start = space + 1


def _cut(window: str, earliest: int) -> int:
    """Where to end a section: the last sentence end, else the last space, at
    or after `earliest`; a hard cut at the end of the window otherwise."""

    last = None
    for match in _SENTENCE_END.finditer(window, earliest):
        last = match.end()
    if last is not None:
        return last
    space = window.rfind(" ", earliest)
    if space != -1:
        return space + 1
    return len(window)
