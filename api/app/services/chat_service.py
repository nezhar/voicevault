from collections.abc import Awaitable, Callable

import httpx
from loguru import logger
from openai import AsyncOpenAI

from app.core.config import settings
from app.models.entry import Entry
from app.services.chunking_service import Chunk, split_transcript
from app.services.map_reduce_service import collapse, map_chunks
from app.services.system_prompt_service import DEFAULT_PROMPTS, render_prompt_body


# Default reply wait, below the MCP operation deadline (180 s); LLM_TIMEOUT
# overrides it. No retries, so a timeout is never silently doubled.
DEFAULT_TIMEOUT_SECONDS = 120.0
CONNECT_TIMEOUT_SECONDS = 10.0

# The OpenAI SDK requires a non-None api_key (it raises OpenAIError otherwise),
# so keyless local servers get this placeholder instead; they ignore the header.
PLACEHOLDER_API_KEY = "not-needed"


def completion_text(completion) -> str:
    """Return the reply text, or explain why the endpoint sent none.

    Some OpenAI-compatible servers answer 200 with `content: null`, e.g. a
    reasoning model that spent its whole token budget on `reasoning_content`.
    """

    choice = completion.choices[0]
    content = choice.message.content
    if content:
        return content.strip()

    details = [f"finish_reason={choice.finish_reason}"]
    extra = choice.message.model_extra or {}
    if extra.get("reasoning_content") or extra.get("reasoning"):
        details.append("reply contained only reasoning")
    if choice.message.tool_calls:
        details.append("reply contained only tool calls")
    if choice.message.refusal:
        details.append(f"refusal={choice.message.refusal!r}")
    raise ValueError(f"LLM returned no text content ({', '.join(details)})")


# Reply limits of the steps that only work for the final reply.
MAP_MAX_TOKENS = 512
MERGE_MAX_TOKENS = 1024
QUESTION_MAX_TOKENS = 256

# How much of the conversation the follow-up rewrite sees.
QUESTION_HISTORY_TURNS = 6
QUESTION_HISTORY_CHARS = 6000

Progress = Callable[[dict], Awaitable[None]]


async def _no_progress(event: dict) -> None:
    pass


def _is_nothing(reply: str) -> bool:
    return reply.strip().strip(".").upper() == "NONE"


class ChatService:
    """Chat and summarisation over any OpenAI-compatible chat completions API.

    A transcript longer than the chunk size (CHAT_CHUNK_SIZE, SUMMARY_CHUNK_SIZE)
    is handled by map-reduce: every section is read on its own, the notes are
    merged until they fit one request, and the final reply is written from
    them with the editable system prompt, the notes standing in for
    {transcript}. Shorter transcripts take one request, as before.
    """

    def __init__(self, model: str | None = None):
        """model: one of the LLM models offered (checked by the request schema);
        None for LLM_MODEL. Every call of a chat or summary uses it."""

        if not settings.llm_base_url or not settings.llm_model:
            raise ValueError(
                "LLM_BASE_URL and LLM_MODEL are required for the chat service",
            )
        self.base_url = settings.llm_base_url
        self.model = model or settings.llm_model
        self.max_tokens = settings.llm_max_tokens
        self.extra_body = settings.llm_extra_body
        self.client = AsyncOpenAI(
            base_url=self.base_url,
            api_key=settings.llm_api_key or PLACEHOLDER_API_KEY,
            timeout=httpx.Timeout(
                settings.llm_timeout or DEFAULT_TIMEOUT_SECONDS,
                connect=CONNECT_TIMEOUT_SECONDS,
            ),
            max_retries=0,
        )

        if not settings.llm_api_key:
            logger.warning(
                "No LLM_API_KEY is configured; calling "
                f"{self.base_url} without credentials. If this endpoint "
                "requires an API key, set LLM_API_KEY or requests will fail.",
            )

        logger.info(
            f"Chat Service initialized with endpoint: {self.base_url}, "
            f"model: {self.model}",
        )

    async def _complete(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        **params,
    ):
        """Call the endpoint with the configured token limit and extra body.

        The public methods close the client once their last request is done.
        """

        return await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens or max_tokens,
            extra_body=self.extra_body,
            **params,
        )

    async def _text(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        **params,
    ) -> str:
        return completion_text(await self._complete(messages, max_tokens, **params))

    async def _read_section(self, messages: list[dict[str, str]]) -> str:
        return await self._text(messages, MAP_MAX_TOKENS, temperature=0.2)

    async def _merge_notes(self, messages: list[dict[str, str]]) -> str:
        return await self._text(messages, MERGE_MAX_TOKENS, temperature=0.2)

    async def chat_with_entry(
        self,
        entry: Entry,
        user_message: str,
        conversation_history: list[dict[str, str]] | None = None,
        prompt_body: str | None = None,
        on_progress: Progress | None = None,
    ) -> str:
        """Answer a question about an entry's transcript.

        Args:
            entry: The entry to chat about
            user_message: The user's message/question
            conversation_history: Previous messages in the conversation
            prompt_body: The stored chat system prompt, placeholders unfilled
                (SystemPromptService.get_prompt); None uses the default
            on_progress: Receives {"type": "progress", "stage": "map", "done",
                "total"} while sections are read and {"stage": "reduce"}
                before the answer is written

        Returns:
            AI response as string
        """

        if not entry.transcript:
            raise ValueError("Entry must have a transcript to chat about")

        if prompt_body is None:
            prompt_body = DEFAULT_PROMPTS["chat"]
        progress = on_progress or _no_progress

        try:
            async with self.client:
                chunks = split_transcript(
                    entry.transcript,
                    settings.chat_chunk_size,
                    settings.chat_chunk_overlap,
                )
                notes = None
                if len(chunks) > 1:
                    notes = await self._chat_notes(
                        entry,
                        chunks,
                        user_message,
                        conversation_history,
                        progress,
                    )
                await progress({"type": "progress", "stage": "reduce"})
                messages = self._build_conversation_context(
                    render_prompt_body("chat", prompt_body, entry, transcript=notes),
                    user_message,
                    conversation_history,
                )
                response = await self._text(
                    messages,
                    1024,
                    temperature=0.7,
                    top_p=0.9,
                    stream=False,
                )
            logger.info(
                f"Generated chat response for entry {entry.id} ({len(response)} chars)",
            )
            return response

        except Exception as e:
            logger.error(f"Error generating chat response: {str(e)}")
            raise Exception(f"Failed to generate chat response: {str(e)}")

    async def _chat_notes(
        self,
        entry: Entry,
        chunks: list[Chunk],
        user_message: str,
        conversation_history: list[dict[str, str]] | None,
        progress: Progress,
    ) -> str:
        """Notes from every section that bear on the question."""

        total = len(chunks)
        logger.info(f"Map-reduce chat for entry {entry.id}: {total} sections")
        question = await self._standalone_question(user_message, conversation_history)

        async def mapped(done: int, total: int) -> None:
            await progress(
                {"type": "progress", "stage": "map", "done": done, "total": total},
            )

        await mapped(0, total)
        replies = await map_chunks(
            self._read_section,
            chunks,
            lambda chunk: self._chat_section_messages(entry, chunk, total, question),
            mapped,
        )
        notes, failed = self._section_notes(replies, skip_nothing=True)
        if not notes:
            return (
                "No part of the transcript contains anything relevant to this question."
            )
        merged = await collapse(
            self._merge_notes,
            notes,
            lambda text: [
                {
                    "role": "system",
                    "content": (
                        "Merge these notes, taken from consecutive sections of one "
                        f"transcript for the question: {question}\n"
                        "Keep every relevant fact, name, number and quote, and "
                        "every line saying a section could not be analysed; drop "
                        "repetitions. Reply with the merged notes only."
                    ),
                },
                {"role": "user", "content": text},
            ],
            settings.chat_chunk_size,
        )
        return self._notes_text(merged, failed, total, "for this question")

    async def _standalone_question(
        self,
        user_message: str,
        conversation_history: list[dict[str, str]] | None,
    ) -> str:
        """Rewrite a follow-up so each section can be searched without the chat.

        "What deadline did they give for that?" means nothing to a section on
        its own; the answer itself still sees the whole conversation.
        """

        turns = [
            message
            for message in conversation_history or []
            if message.get("role") in ("user", "assistant")
        ][-QUESTION_HISTORY_TURNS:]
        if not turns:
            return user_message
        conversation = "\n".join(
            f"{message['role']}: {message['content']}" for message in turns
        )[-QUESTION_HISTORY_CHARS:]
        question = await self._text(
            [
                {
                    "role": "system",
                    "content": (
                        "Rewrite the user's latest message as a standalone "
                        "question about the transcript under discussion, one "
                        "that is clear without the conversation: replace "
                        "pronouns and references with what they refer to. Do "
                        "not answer it. Reply with the question only."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Conversation:\n{conversation}\n\n"
                        f"Latest message: {user_message}"
                    ),
                },
            ],
            QUESTION_MAX_TOKENS,
            temperature=0,
        )
        return question or user_message

    @staticmethod
    def _chat_section_messages(
        entry: Entry,
        chunk: Chunk,
        total: int,
        question: str,
    ) -> list[dict[str, str]]:
        return [
            {
                "role": "system",
                "content": (
                    f"You are reading section {chunk.index + 1} of {total} of the "
                    f'transcript of "{entry.title}".{_metadata(entry)} Note '
                    "everything in this section that helps answer the question: "
                    "facts, names, numbers, decisions and short verbatim quotes. "
                    "Do not answer the question itself. If nothing in this "
                    "section is relevant, reply with exactly: NONE"
                ),
            },
            {
                "role": "user",
                "content": f"Question: {question}\n\nSECTION:\n{chunk.text}",
            },
        ]

    @staticmethod
    def _section_notes(
        replies: list[str | None],
        skip_nothing: bool = False,
    ) -> tuple[list[str], int]:
        """Label each reply with its section; mark the ones that failed.

        Raises when no section could be read at all.
        """

        total = len(replies)
        failed = sum(reply is None for reply in replies)
        if failed == total:
            raise RuntimeError(f"none of the {total} transcript sections could be read")
        notes = []
        for index, reply in enumerate(replies, start=1):
            if reply is None:
                notes.append(f"[Section {index} of {total} could not be analysed]")
            elif not (skip_nothing and _is_nothing(reply)):
                notes.append(f"[Section {index} of {total}]\n{reply}")
        return notes, failed

    @staticmethod
    def _notes_text(merged: str, failed: int, total: int, purpose: str) -> str:
        text = (
            "The transcript is too long to include in full. These are notes "
            f"taken from its {total} consecutive sections {purpose}; rely on "
            "them as you would on the transcript."
        )
        if failed:
            text += (
                f" {failed} of the {total} sections could not be analysed, so "
                "the notes are incomplete: say so in your reply."
            )
        return f"{text}\n\n{merged}"

    @staticmethod
    def _build_conversation_context(
        system_prompt: str,
        user_message: str,
        conversation_history: list[dict[str, str]] | None = None,
    ) -> list[dict[str, str]]:
        """Assemble the system prompt, prior turns and the new question"""

        messages = [
            {"role": "system", "content": system_prompt},
        ]

        # Add conversation history if provided
        if conversation_history:
            for msg in conversation_history:
                if msg.get("role") in ["user", "assistant"]:
                    messages.append(
                        {
                            "role": msg["role"],
                            "content": msg["content"],
                        },
                    )

        # Add current user message
        messages.append(
            {
                "role": "user",
                "content": user_message,
            },
        )

        return messages

    async def generate_summary(
        self,
        entry: Entry,
        prompt_body: str | None = None,
    ) -> str:
        """Generate a summary of the entry transcript.

        The transcript is the user message (for a long one: the notes from its
        sections); prompt_body is the stored summary prompt, placeholders
        unfilled (None uses the default).
        """

        if not entry.transcript:
            raise ValueError("Entry must have a transcript to summarize")

        if prompt_body is None:
            prompt_body = DEFAULT_PROMPTS["summary"]

        try:
            async with self.client:
                chunks = split_transcript(
                    entry.transcript,
                    settings.summary_chunk_size,
                    settings.summary_chunk_overlap,
                )
                notes = None
                if len(chunks) > 1:
                    notes = await self._summary_notes(entry, chunks)
                summary = await self._text(
                    [
                        {
                            "role": "system",
                            "content": render_prompt_body(
                                "summary",
                                prompt_body,
                                entry,
                                transcript=notes,
                            ),
                        },
                        {"role": "user", "content": notes or entry.transcript},
                    ],
                    512,
                    temperature=0.3,
                    top_p=0.9,
                )
            logger.info(f"Generated summary for entry {entry.id}")
            return summary

        except Exception as e:
            logger.error(f"Error generating summary: {str(e)}")
            raise Exception(f"Failed to generate summary: {str(e)}")

    async def _summary_notes(self, entry: Entry, chunks: list[Chunk]) -> str:
        total = len(chunks)
        logger.info(f"Map-reduce summary for entry {entry.id}: {total} sections")
        replies = await map_chunks(
            self._read_section,
            chunks,
            lambda chunk: [
                {
                    "role": "system",
                    "content": (
                        f"You are reading section {chunk.index + 1} of {total} of "
                        f'the transcript of "{entry.title}".{_metadata(entry)} '
                        "Write concise notes on this section: topics, key "
                        "points, decisions, action items with owners and "
                        "deadlines, open questions. Use only what the section "
                        "says."
                    ),
                },
                {"role": "user", "content": f"SECTION:\n{chunk.text}"},
            ],
        )
        notes, failed = self._section_notes(replies)
        merged = await collapse(
            self._merge_notes,
            notes,
            lambda text: [
                {
                    "role": "system",
                    "content": (
                        "Merge these notes, taken from consecutive sections of one "
                        "transcript, into one set of notes in the same order. Keep "
                        "every key point, decision, action item and open question, "
                        "and every line saying a section could not be analysed; "
                        "drop repetitions. Reply with the merged notes only."
                    ),
                },
                {"role": "user", "content": text},
            ],
            settings.summary_chunk_size,
        )
        return self._notes_text(merged, failed, total, "for a summary")

    async def health_check(self) -> bool:
        """Check if LLM API is accessible for chat"""
        try:
            async with self.client:
                # Simple test call
                return bool(
                    await self._text([{"role": "user", "content": "Hello"}], 10),
                )
        except Exception as e:
            logger.error(f"Chat service health check failed: {str(e)}")
            return False


def _metadata(entry: Entry) -> str:
    """Speakers and context, so a section's names can be placed."""

    parts = []
    speakers = (getattr(entry, "speakers", None) or "").strip()
    context = (getattr(entry, "additional_context", None) or "").strip()
    if speakers:
        parts.append(f" Speakers: {speakers}.")
    if context:
        parts.append(f" Context: {context}.")
    return "".join(parts)
