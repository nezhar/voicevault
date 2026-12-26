"""Map-reduce over transcripts too long for one LLM request."""

import asyncio
import json
import random
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
from openai import AsyncOpenAI
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.models.entry import Entry, EntryStatus, SourceType
from app.services import map_reduce_service
from app.services.chat_service import ChatService
from app.services.chunking_service import CHARS_PER_TOKEN, split_transcript
from app.services.map_reduce_service import SEPARATOR, collapse, map_chunks
from tests.test_chat_service import BASE_URL, COMPLETION
from tests.test_uploads import UploadTestCase

SIZE, OVERLAP = 500, 50  # tokens: 2000-character sections sharing 200
WINDOW, SHARED = SIZE * CHARS_PER_TOKEN, OVERLAP * CHARS_PER_TOKEN


def sentences(count: int) -> str:
    return " ".join(
        f"Sentence number {i} says something worth noting." for i in range(count)
    )


class ChunkingTests(TestCase):
    def assert_well_formed(self, text, chunks):
        self.assertEqual(chunks[0].start, 0)
        self.assertEqual(chunks[-1].end, len(text))
        for index, chunk in enumerate(chunks):
            self.assertEqual(chunk.index, index)
            self.assertEqual(chunk.text, text[chunk.start : chunk.end])
            self.assertLessEqual(len(chunk.text), WINDOW)
        for before, after in zip(chunks, chunks[1:]):
            # nothing is skipped, the overlap stays bounded, and every
            # section moves forward by at least half its new text
            self.assertLessEqual(after.start, before.end)
            self.assertLessEqual(before.end - after.start, SHARED)
            self.assertGreaterEqual(after.start - before.start, (WINDOW - SHARED) // 2)

    def test_short_or_empty_text(self):
        self.assertEqual(split_transcript("", SIZE, OVERLAP), [])
        self.assertEqual(split_transcript("  \n", SIZE, OVERLAP), [])
        (chunk,) = split_transcript("Short.", SIZE, OVERLAP)
        self.assertEqual((chunk.text, chunk.start, chunk.end), ("Short.", 0, 6))

    def test_sections_end_after_a_sentence(self):
        text = sentences(200)
        chunks = split_transcript(text, SIZE, OVERLAP)
        self.assertGreater(len(chunks), 3)
        self.assert_well_formed(text, chunks)
        for chunk in chunks[:-1]:
            self.assertTrue(chunk.text.endswith("noting. "), chunk.text[-20:])
        self.assertEqual(chunks, split_transcript(text, SIZE, OVERLAP))

    def test_unpunctuated_text_after_an_early_sentence_does_not_crawl(self):
        # Codex on #40: a sentence end inside the overlap used to be picked
        # again and again, one character further each time.
        for tail in ("word " * 12_000, "x" * 60_000):
            with self.subTest(spaces=" " in tail):
                text = "A" * 300 + ". " + tail
                chunks = split_transcript(text, SIZE, OVERLAP)
                self.assert_well_formed(text, chunks)
                self.assertLessEqual(len(chunks), len(text) // (WINDOW - SHARED) + 2)

    def test_random_texts(self):
        rng = random.Random(55)
        pieces = ["word", "end.", "Why?", '"Yes."', "(aside)", "\n", "x" * 90]
        for _ in range(200):
            text = " ".join(rng.choice(pieces) for _ in range(rng.randint(1, 3000)))
            chunks = split_transcript(text, SIZE, OVERLAP)
            if len(text) <= WINDOW:
                self.assertEqual(len(chunks), 1)
            else:
                self.assert_well_formed(text, chunks)

    def test_overlap_must_stay_below_half_the_size(self):
        with self.assertRaises(ValidationError) as cm:
            Settings(_env_file=None, chat_chunk_size=1000, chat_chunk_overlap=600)
        self.assertIn("CHAT_CHUNK_OVERLAP (600)", str(cm.exception))
        with self.assertRaises(ValidationError):
            Settings(_env_file=None, summary_chunk_size=100)
        Settings(_env_file=None, summary_chunk_size=1000, summary_chunk_overlap=500)


class MapReduceTests(IsolatedAsyncioTestCase):
    async def test_map_keeps_order_limits_concurrency_and_retries_once(self):
        chunks = split_transcript(sentences(400), SIZE, OVERLAP)
        calls, in_flight, peak = {}, 0, 0

        async def call(messages):
            nonlocal in_flight, peak
            index = int(messages[0]["content"])
            calls[index] = calls.get(index, 0) + 1
            in_flight += 1
            peak = max(peak, in_flight)
            await asyncio.sleep(0.01 * (len(chunks) - index))
            in_flight -= 1
            if index == 1 and calls[index] == 1:
                raise RuntimeError("flaky")
            if index == 2:
                raise RuntimeError("broken")
            return f"note {index}"

        progress = []

        async def on_progress(done, total):
            progress.append((done, total))

        replies = await map_chunks(
            call,
            chunks,
            lambda chunk: [{"role": "user", "content": str(chunk.index)}],
            on_progress,
        )

        expected = [f"note {i}" for i in range(len(chunks))]
        expected[2] = None
        self.assertEqual(replies, expected)
        self.assertEqual(calls[1], 2)
        self.assertEqual(calls[2], 2)
        self.assertLessEqual(peak, map_reduce_service.CONCURRENCY)
        self.assertEqual(progress[-1], (len(chunks), len(chunks)))

    async def test_collapse_merges_until_the_notes_fit(self):
        merged = []

        async def call(messages):
            merged.append(messages[0]["content"])
            return "m" * 100

        notes = ["n" * 400] * 10  # 100 tokens each
        result = await collapse(call, notes, lambda text: [{"content": text}], 400)
        self.assertLessEqual(len(result) // CHARS_PER_TOKEN, 400)
        self.assertTrue(merged)

        self.assertEqual(
            await collapse(call, ["short", "notes"], lambda t: [], 400),
            "short\n\n---\n\nnotes",
        )

    async def test_collapse_keeps_every_merge_request_within_the_budget(self):
        requests = []

        async def call(messages):
            requests.append(messages[0]["content"])
            return "m" * 400

        notes = ["a" * 1560, "b" * 1560, "c" * 1560]  # 390 tokens each
        result = await collapse(call, notes, lambda text: [{"content": text}], 800)

        # The third note fits with neither and is kept, not piled onto the pair.
        self.assertEqual(requests, [notes[0] + SEPARATOR + notes[1]])
        self.assertLessEqual(len(requests[0]) // CHARS_PER_TOKEN, 800)
        self.assertEqual(result, "m" * 400 + SEPARATOR + notes[2])

    async def test_collapse_ends_even_when_merges_do_not_shrink(self):
        async def call(messages):
            return messages[0]["content"]  # echoes everything back

        notes = ["n" * 4000] * 9
        result = await collapse(call, notes, lambda text: [{"content": text}], 100)
        self.assertIn("n" * 4000, result)


def long_entry(**overrides):
    values = {
        "id": "long",
        "title": "Board meeting",
        "transcript": sentences(120),  # about four sections
        "speakers": "Ana, Ben",
        "additional_context": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class Endpoint:
    """A fake chat completions endpoint that answers by request type."""

    def __init__(self, fail_sections=(), fail_all=False):
        self.requests = []
        self.fail_sections = set(fail_sections)
        self.fail_all = fail_all

    def reply(self, text):
        body = json.loads(json.dumps(COMPLETION))
        body["choices"][0]["message"]["content"] = text
        return httpx.Response(200, json=body)

    async def __call__(self, request):
        messages = json.loads(request.content)["messages"]
        self.requests.append(messages)
        system = messages[0]["content"]
        if system.startswith("You are reading section"):
            number = int(system.split()[4])
            if self.fail_all or number in self.fail_sections:
                return httpx.Response(500, json={"error": {"message": "down"}})
            if number == 2:
                return self.reply("NONE")
            return self.reply(f"Note from section {number}.")
        if system.startswith("Rewrite the user's latest message"):
            return self.reply("When is the budget review that Ana proposed?")
        if system.startswith("Merge these notes"):
            return self.reply("Merged notes.")
        return self.reply("Final answer")

    def of_kind(self, prefix):
        return [m for m in self.requests if m[0]["content"].startswith(prefix)]


def service_for(endpoint, **overrides):
    values = {
        "llm_base_url": BASE_URL,
        "llm_model": "test-model",
        "llm_api_key": None,
        "llm_max_tokens": None,
        "llm_extra_body": None,
        "llm_timeout": None,
        "chat_chunk_size": SIZE,
        "chat_chunk_overlap": OVERLAP,
        "summary_chunk_size": SIZE,
        "summary_chunk_overlap": OVERLAP,
    }
    values.update(overrides)
    patcher = patch.multiple(settings, **values)
    patcher.start()

    def client(**kwargs):
        return AsyncOpenAI(
            **kwargs,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(endpoint)),
        )

    with patch("app.services.chat_service.AsyncOpenAI", side_effect=client):
        service = ChatService()
    return service, patcher


class LongChatTests(IsolatedAsyncioTestCase):
    def service(self, endpoint, **overrides):
        service, patcher = service_for(endpoint, **overrides)
        self.addCleanup(patcher.stop)
        return service

    async def test_each_section_is_read_and_the_prompt_gets_the_notes(self):
        endpoint = Endpoint()
        service = self.service(endpoint)
        entry = long_entry()
        total = len(split_transcript(entry.transcript, SIZE, OVERLAP))
        self.assertGreater(total, 2)
        progress = []

        async def on_progress(event):
            progress.append(event)

        answer = await service.chat_with_entry(
            entry,
            "Who proposed the budget review?",
            prompt_body="Custom prompt for {entry_title}.\nTRANSCRIPT:\n{transcript}",
            on_progress=on_progress,
        )

        self.assertEqual(answer, "Final answer")
        self.assertTrue(service.client.is_closed())
        sections = endpoint.of_kind("You are reading section")
        self.assertEqual(len(sections), total)
        self.assertIn("Speakers: Ana, Ben.", sections[0][0]["content"])
        self.assertIn(
            "Question: Who proposed the budget review?",
            sections[0][1]["content"],
        )
        self.assertEqual(endpoint.of_kind("Rewrite"), [], "no history, no rewrite")

        final = endpoint.requests[-1]
        system = final[0]["content"]
        self.assertTrue(system.startswith("Custom prompt for Board meeting."))
        self.assertIn("too long to include in full", system)
        self.assertIn("[Section 1 of", system)
        self.assertIn("Note from section 1.", system)
        self.assertNotIn("Section 2 of", system, "an irrelevant section is left out")
        self.assertNotIn("Sentence number 3 says", system)
        self.assertNotIn("incomplete", system)
        self.assertEqual(
            final[-1],
            {"role": "user", "content": "Who proposed the budget review?"},
        )

        self.assertEqual(
            progress[0],
            {"type": "progress", "stage": "map", "done": 0, "total": total},
        )
        self.assertEqual(progress[-2]["done"], total)
        self.assertEqual(progress[-1], {"type": "progress", "stage": "reduce"})

    async def test_follow_up_is_rewritten_before_the_sections_are_read(self):
        # Codex on #40: sections cannot resolve "that" without the conversation.
        endpoint = Endpoint()
        service = self.service(endpoint)
        history = [
            {"role": "user", "content": "What did Ana propose?"},
            {"role": "assistant", "content": "A budget review."},
        ]

        await service.chat_with_entry(long_entry(), "When is that?", history)

        (rewrite,) = endpoint.of_kind("Rewrite")
        self.assertIn("user: What did Ana propose?", rewrite[1]["content"])
        self.assertIn("Latest message: When is that?", rewrite[1]["content"])
        for section in endpoint.of_kind("You are reading section"):
            self.assertIn(
                "Question: When is the budget review that Ana proposed?",
                section[1]["content"],
            )
        final = endpoint.requests[-1]
        self.assertEqual(
            final[1:],
            [*history, {"role": "user", "content": "When is that?"}],
        )

    async def test_failed_sections_are_reported_not_dropped(self):
        # Codex on #40: a failed section is not an irrelevant one.
        endpoint = Endpoint(fail_sections={3})
        service = self.service(endpoint)

        await service.chat_with_entry(long_entry(), "Anything about money?")

        self.assertEqual(
            len(endpoint.of_kind("You are reading section 3 ")),
            2,
            "one retry",
        )
        system = endpoint.requests[-1][0]["content"]
        self.assertIn("[Section 3 of", system)
        self.assertIn("could not be analysed", system)
        self.assertIn("the notes are incomplete: say so", system)

    async def test_chat_fails_when_no_section_could_be_read(self):
        endpoint = Endpoint(fail_all=True)
        service = self.service(endpoint)
        with self.assertRaises(Exception) as cm:
            await service.chat_with_entry(long_entry(), "Anything?")
        self.assertIn("could be read", str(cm.exception))
        # every section tried twice, and no answer written from nothing
        self.assertEqual(len(endpoint.requests), 8)
        self.assertEqual(endpoint.of_kind("You are reading section"), endpoint.requests)

    async def test_nothing_relevant_anywhere(self):
        class Silent(Endpoint):
            async def __call__(self, request):
                messages = json.loads(request.content)["messages"]
                if messages[0]["content"].startswith("You are reading section"):
                    self.requests.append(messages)
                    return self.reply("None.")
                return await super().__call__(request)

        endpoint = Silent()
        await self.service(endpoint).chat_with_entry(long_entry(), "Weather?")
        system = endpoint.requests[-1][0]["content"]
        self.assertIn("No part of the transcript contains anything relevant", system)

    async def test_notes_too_long_for_one_request_are_merged(self):
        class Verbose(Endpoint):
            async def __call__(self, request):
                messages = json.loads(request.content)["messages"]
                if messages[0]["content"].startswith("You are reading section"):
                    self.requests.append(messages)
                    return self.reply("detail " * 400)  # ~700 tokens per section
                return await super().__call__(request)

        endpoint = Verbose()
        await self.service(endpoint).chat_with_entry(long_entry(), "Everything?")
        self.assertTrue(endpoint.of_kind("Merge these notes"))
        self.assertIn("Merged notes.", endpoint.requests[-1][0]["content"])

    async def test_short_transcript_is_one_request(self):
        endpoint = Endpoint()
        service = self.service(endpoint)
        await service.chat_with_entry(long_entry(transcript="Short talk."), "Explain")
        self.assertEqual(len(endpoint.requests), 1)
        self.assertIn("TRANSCRIPT:\nShort talk.", endpoint.requests[0][0]["content"])

    async def test_long_summary(self):
        endpoint = Endpoint()
        service = self.service(endpoint)
        entry = long_entry()
        total = len(split_transcript(entry.transcript, SIZE, OVERLAP))

        summary = await service.generate_summary(
            entry,
            prompt_body="Summarise {entry_title}.",
        )

        self.assertEqual(summary, "Final answer")
        sections = endpoint.of_kind("You are reading section")
        self.assertEqual(len(sections), total)
        self.assertIn("Write concise notes", sections[0][0]["content"])
        system, user = endpoint.requests[-1]
        self.assertEqual(system["content"], "Summarise Board meeting.")
        self.assertIn("too long to include in full", user["content"])
        # a summary keeps every section, "NONE" included
        self.assertIn("[Section 2 of", user["content"])
        self.assertNotIn("Sentence number 3 says", user["content"])


class ChatStreamRouteTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        with self.session() as db:
            entry = Entry(
                title="Board meeting",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                transcript="Ana proposed a budget review.",
                speakers="Ana",
                user_id=self.alice_id,
            )
            db.add(entry)
            db.commit()
            self.entry_id = str(entry.id)
        self.headers = {"Authorization": f"Bearer {self.full}"}

    def events(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            response.headers["content-type"].startswith("text/event-stream"),
        )
        return [
            json.loads(block.removeprefix("data: "))
            for block in response.text.split("\n\n")
            if block.startswith("data: ")
        ]

    def chat(self, accept=None):
        headers = dict(self.headers)
        if accept:
            headers["Accept"] = accept
        return self.client.post(
            f"/api/entries/{self.entry_id}/chat",
            json={"message": "Who?"},
            headers=headers,
        )

    def test_event_stream_reports_progress_then_the_answer(self):
        async def chat(**kwargs):
            await kwargs["on_progress"](
                {"type": "progress", "stage": "map", "done": 1, "total": 2},
            )
            await kwargs["on_progress"]({"type": "progress", "stage": "reduce"})
            self.assertEqual(kwargs["entry"].speakers, "Ana")
            self.assertIn("{transcript}", kwargs["prompt_body"])
            return "Ana did."

        with patch("app.api.routes.entries.ChatService") as service:
            service.return_value.model = "llama-test"
            service.return_value.chat_with_entry = AsyncMock(side_effect=chat)
            events = self.events(self.chat("text/event-stream"))

        self.assertEqual(
            [event["type"] for event in events],
            ["progress", "progress", "answer"],
        )
        self.assertEqual(
            events[0],
            {"type": "progress", "stage": "map", "done": 1, "total": 2},
        )
        self.assertEqual(events[-1]["message"], "Ana did.")
        self.assertIn("timestamp", events[-1])
        self.assertEqual(events[-1]["model"], "llama-test")

    def test_event_stream_error_hides_provider_details(self):
        with patch("app.api.routes.entries.ChatService") as service:
            service.return_value.model = "llama-test"
            service.return_value.chat_with_entry = AsyncMock(
                side_effect=RuntimeError("sensitive-provider-details"),
            )
            response = self.chat("text/event-stream")
        events = self.events(response)
        self.assertEqual(
            events,
            [{"type": "error", "detail": "Failed to generate chat response"}],
        )
        self.assertNotIn("sensitive", response.text)

    def test_json_stays_the_default(self):
        for accept in (None, "application/json", "*/*"):
            with self.subTest(accept=accept):
                with patch("app.api.routes.entries.ChatService") as service:
                    service.return_value.model = "llama-test"
                    service.return_value.chat_with_entry = AsyncMock(
                        return_value="Ana did.",
                    )
                    response = self.chat(accept)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["message"], "Ana did.")
                kwargs = service.return_value.chat_with_entry.call_args.kwargs
                self.assertNotIn("on_progress", kwargs)

    def test_refusals_happen_before_any_stream(self):
        with self.session() as db:
            db.get(Entry, UUID(self.entry_id)).status = EntryStatus.IN_PROGRESS
            db.commit()
        response = self.chat("text/event-stream")
        self.assertEqual(response.status_code, 400)
        self.assertIn("not ready", response.json()["detail"])

    def test_keepalive_comments_while_waiting(self):
        async def slow(**kwargs):
            await asyncio.sleep(0.05)
            return "Done."

        with (
            patch("app.api.routes.entries.ChatService") as service,
            patch("app.api.routes.entries._CHAT_KEEPALIVE_SECONDS", 0.01),
        ):
            service.return_value.model = "llama-test"
            service.return_value.chat_with_entry = AsyncMock(side_effect=slow)
            response = self.chat("text/event-stream")
        self.assertIn(": keep-alive\n\n", response.text)
        self.assertEqual(self.events(response)[-1]["message"], "Done.")


class ChatEventsTests(IsolatedAsyncioTestCase):
    async def test_closing_the_stream_cancels_the_remaining_work(self):
        from app.api.routes import entries

        cancelled = asyncio.Event()

        class Service:
            async def chat_with_entry(self, **kwargs):
                await kwargs["on_progress"](
                    {"type": "progress", "stage": "map", "done": 0, "total": 3},
                )
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    cancelled.set()
                    raise

        stream = entries._chat_events(
            Service(),
            SimpleNamespace(id="e"),
            "Who?",
            None,
            "{transcript}",
        )
        self.assertIn('"done": 0', await stream.__anext__())
        await stream.aclose()  # what Starlette does when the client disconnects
        await asyncio.wait_for(cancelled.wait(), 1)
