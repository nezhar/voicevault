"""Run an LLM over many transcript sections and fold the results together."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence

from loguru import logger

from app.services.chunking_service import Chunk, estimate_tokens

# One LLM request: chat messages in, reply text out.
LLMCall = Callable[[list[dict[str, str]]], Awaitable[str]]

# Requests in flight at once, to stay below provider rate limits.
CONCURRENCY = 4

SEPARATOR = "\n\n---\n\n"


async def map_chunks(
    llm_call: LLMCall,
    chunks: Sequence[Chunk],
    build_messages: Callable[[Chunk], list[dict[str, str]]],
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> list[str | None]:
    """Send every section through llm_call, at most CONCURRENCY at a time.

    Returns the replies in section order. A section that fails twice gives
    None: the caller has to say that part could not be analysed, never treat
    it as irrelevant. on_progress(done, total) runs after each section.
    """

    results: list[str | None] = [None] * len(chunks)
    limit = asyncio.Semaphore(CONCURRENCY)
    done = 0

    async def run(chunk: Chunk) -> None:
        nonlocal done
        async with limit:
            try:
                results[chunk.index] = await _with_retry(
                    llm_call,
                    build_messages(chunk),
                )
            except Exception as exc:
                logger.warning(f"Section {chunk.index + 1} failed twice: {exc}")
        done += 1
        if on_progress:
            await on_progress(done, len(chunks))

    await asyncio.gather(*(run(chunk) for chunk in chunks))
    return results


async def _with_retry(llm_call: LLMCall, messages: list[dict[str, str]]) -> str:
    try:
        return await llm_call(messages)
    except Exception as exc:
        logger.info(f"Retrying a section once after: {exc}")
        return await llm_call(messages)


async def collapse(
    llm_call: LLMCall,
    notes: list[str],
    build_merge_messages: Callable[[str], list[dict[str, str]]],
    budget: int,
) -> str:
    """Join notes, merging groups of them until the text fits `budget` tokens.

    Every round merges at least two notes into one, so it ends after at most
    log2(len(notes)) rounds even when the model's merges do not get shorter.
    """

    limit = asyncio.Semaphore(CONCURRENCY)

    async def merge(group: list[str]) -> str:
        if len(group) == 1:
            return group[0]
        async with limit:
            return await _with_retry(
                llm_call,
                build_merge_messages(SEPARATOR.join(group)),
            )

    rounds = 0
    while len(notes) > 1 and estimate_tokens(SEPARATOR.join(notes)) > budget:
        rounds += 1
        notes = list(await asyncio.gather(*map(merge, _groups(notes, budget))))
    if rounds:
        logger.info(f"Merged section notes in {rounds} round(s)")
    return SEPARATOR.join(notes)


def _groups(notes: list[str], budget: int) -> list[list[str]]:
    """Pack notes in order into groups that fit the budget, two at least."""

    groups: list[list[str]] = []
    current: list[str] = []
    size = 0
    for note in notes:
        tokens = estimate_tokens(note)
        if len(current) >= 2 and size + tokens > budget:
            groups.append(current)
            current, size = [], 0
        current.append(note)
        size += tokens
    if current:
        if len(current) == 1 and groups:
            groups[-1].append(current[0])
        else:
            groups.append(current)
    return groups
