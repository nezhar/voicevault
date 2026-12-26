"""SUMMARY_ON_READY: new entries are summarised once their transcript is ready."""

import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from tests.sqlite_support import sqlite_sessionmaker

from app.core.config import settings
from app.models.entry import Entry, EntryStatus, SourceType
from app.models.system_prompt import SystemPrompt
from app.services import summary_on_ready
from app.services.entry_service import EntryService


class SummaryOnReadyTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = sqlite_sessionmaker(self)
        patcher = patch.object(summary_on_ready, "SessionLocal", self.session)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.chat = patch("app.services.summary_on_ready.ChatService").start()
        self.addCleanup(patch.stopall)
        self.chat.return_value.generate_summary = AsyncMock(return_value="Summary.")
        self.chat.return_value.model = "llama-test"

    def create(self, on=True, status=EntryStatus.READY, transcript="Talk."):
        with patch.object(settings, "summary_on_ready", on), self.session() as db:
            entry = EntryService(db).create_entry(
                title="Standup",
                source_type=SourceType.UPLOAD,
                status=status,
                transcript=transcript,
            )
            return entry.id

    def stored(self, entry_id):
        with self.session() as db:
            entry = db.get(Entry, entry_id)
            return entry.summary, entry.summary_pending

    def set_status(self, entry_id, status):
        with self.session() as db:
            db.get(Entry, entry_id).status = status
            db.commit()

    async def drain(self):
        rounds = 0
        while await summary_on_ready.summarize_next():
            rounds += 1
        return rounds

    async def test_only_entries_created_with_the_setting_are_flagged(self):
        flagged, unflagged = self.create(on=True), self.create(on=False)
        self.assertEqual(self.stored(flagged), (None, True))
        self.assertEqual(self.stored(unflagged), (None, False))

        self.assertEqual(await self.drain(), 1)
        self.assertEqual(self.stored(flagged), ("Summary.", False))
        self.assertEqual(self.stored(unflagged), (None, False))
        with self.session() as db:
            # The default model wrote it; the stored summary says so.
            self.chat.assert_called_with()
            self.assertEqual(db.get(Entry, flagged).summary_model, "llama-test")

    async def test_waits_for_the_transcript_then_uses_the_stored_prompt(self):
        with self.session() as db:
            db.add(SystemPrompt(task="summary", body="House style for {entry_title}."))
            db.commit()
        entry_id = self.create(status=EntryStatus.IN_PROGRESS, transcript=None)

        self.assertEqual(await self.drain(), 0)
        self.assertEqual(self.stored(entry_id), (None, True))

        with self.session() as db:
            entry = db.get(Entry, entry_id)
            entry.transcript = "Ana: ship it. Ben: agreed."
            entry.speakers = "Ana, Ben"
            entry.status = EntryStatus.READY
            db.commit()
        self.assertEqual(await self.drain(), 1)

        (entry,), kwargs = self.chat.return_value.generate_summary.call_args
        self.assertEqual(entry.transcript, "Ana: ship it. Ben: agreed.")
        self.assertEqual(entry.speakers, "Ana, Ben")
        self.assertEqual(kwargs["prompt_body"], "House style for {entry_title}.")
        self.assertEqual(self.stored(entry_id), ("Summary.", False))

    async def test_failed_entries_are_dropped(self):
        entry_id = self.create(status=EntryStatus.IN_PROGRESS, transcript=None)
        self.set_status(entry_id, EntryStatus.ERROR)
        self.assertEqual(await self.drain(), 0)
        self.assertEqual(self.stored(entry_id), (None, False))
        self.chat.return_value.generate_summary.assert_not_called()

    async def test_a_failed_summary_is_not_retried(self):
        entry_id = self.create()
        self.chat.return_value.generate_summary.side_effect = RuntimeError("down")
        self.assertEqual(await self.drain(), 1)
        self.assertEqual(self.stored(entry_id), (None, False))
        self.assertEqual(await self.drain(), 0)

    async def test_two_replicas_never_summarise_the_same_entry(self):
        for _ in range(3):
            self.create()
        started = asyncio.Event()

        async def slow(entry, prompt_body):
            started.set()
            await asyncio.sleep(0.01)
            return f"Summary of {entry.id}"

        self.chat.return_value.generate_summary.side_effect = slow
        results = await asyncio.gather(self.drain(), self.drain())
        self.assertEqual(sum(results), 3)
        self.assertEqual(self.chat.return_value.generate_summary.await_count, 3)
        with self.session() as db:
            for entry in db.query(Entry).all():
                self.assertEqual(entry.summary, f"Summary of {entry.id}")
                self.assertFalse(entry.summary_pending)

    async def test_a_summary_of_a_replaced_transcript_is_dropped(self):
        entry_id = self.create(transcript="Old talk.")

        async def retranscribed_meanwhile(entry, prompt_body):
            with patch.object(settings, "summary_on_ready", True), self.session() as db:
                EntryService(db).requeue_for_transcription(entry_id)
            return "Summary of the old talk."

        self.chat.return_value.generate_summary.side_effect = retranscribed_meanwhile
        self.assertEqual(await self.drain(), 1)
        self.assertEqual(self.stored(entry_id), (None, True))

        with self.session() as db:
            entry = db.get(Entry, entry_id)
            entry.transcript = "New talk."
            entry.status = EntryStatus.READY
            db.commit()
        self.chat.return_value.generate_summary.side_effect = None
        self.assertEqual(await self.drain(), 1)
        (entry,), _ = self.chat.return_value.generate_summary.call_args
        self.assertEqual(entry.transcript, "New talk.")
        self.assertEqual(self.stored(entry_id), ("Summary.", False))

    async def test_an_entry_retranscribed_after_it_was_listed_keeps_its_flag(self):
        entry_id = self.create()
        with patch.object(settings, "summary_on_ready", True), self.session() as db:
            EntryService(db).requeue_for_transcription(entry_id)
        with self.session() as db:
            self.assertIsNone(summary_on_ready._take(db, entry_id))
        self.assertEqual(self.stored(entry_id), (None, True))

    async def test_retranscribing_follows_the_current_setting(self):
        entry_id = self.create(on=False)
        for on in (True, False):
            with patch.object(settings, "summary_on_ready", on), self.session() as db:
                EntryService(db).requeue_for_transcription(entry_id)
            self.assertEqual(self.stored(entry_id), (None, on))

    async def test_loop_survives_errors_and_keeps_polling(self):
        calls = 0

        async def flaky():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError("database away")
            if calls >= 3:
                raise asyncio.CancelledError
            return False

        with patch.object(summary_on_ready, "summarize_next", flaky):
            with self.assertRaises(asyncio.CancelledError):
                await summary_on_ready.run(interval=0)
        self.assertEqual(calls, 3)
