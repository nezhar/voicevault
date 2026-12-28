import json
import sys
import time
from pathlib import Path
from unittest import TestCase
from uuid import UUID

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.models.entry import Entry, EntryStatus, SourceType
from app.models.project import ProjectMember, ProjectRole
from app.models.transcript_annotation import TranscriptAnnotation
from app.models.user import User
from app.services.entry_service import EntryService
from app.services.transcript_lines import apply_edits, build_lines, word_changes
from tests.test_uploads import UploadTestCase

TRANSCRIPT = " Hello there. We meet at noon. Bye."
SEGMENTS = [
    {"start": 0.0, "end": 1.0, "text": " Hello there."},
    {"start": 1.0, "end": 3.0, "text": " We meet at noon."},
    {"start": 3.0, "end": 4.0, "text": " Bye."},
]
WORDS = [
    {"word": "Hello", "start": 0.0, "end": 0.4},
    {"word": "there", "start": 0.5, "end": 0.9},
    {"word": "We", "start": 1.1, "end": 1.3},
    {"word": "meet", "start": 1.4, "end": 1.8},
    {"word": "at", "start": 1.9, "end": 2.1},
    {"word": "noon", "start": 2.2, "end": 2.8},
    {"word": "Bye", "start": 3.1, "end": 3.6},
]


class TranscriptLineTests(TestCase):
    def test_segments_become_lines_and_take_the_edit(self):
        lines = build_lines(TRANSCRIPT, SEGMENTS, WORDS)
        self.assertEqual(
            [(line.text, line.start, line.end) for line in lines],
            [
                ("Hello there.", 0.0, 1.0),
                ("We meet at noon.", 1.0, 3.0),
                ("Bye.", 3.0, 4.0),
            ],
        )

        text, segments, words = apply_edits(
            TRANSCRIPT,
            SEGMENTS,
            WORDS,
            lines,
            {1: "We meet at one."},
        )
        self.assertEqual(text, " Hello there. We meet at one. Bye.")
        self.assertEqual(
            segments[1],
            {"start": 1.0, "end": 3.0, "text": " We meet at one."},
        )
        self.assertEqual(segments[0], SEGMENTS[0])
        self.assertEqual(
            [word["word"] for word in words],
            ["Hello", "there", "We", "meet", "at", "one.", "Bye"],
        )
        edited = words[2:6]
        self.assertEqual((edited[0]["start"], edited[-1]["end"]), (1.0, 3.0))
        for before, after in zip(edited, edited[1:]):
            self.assertEqual(before["end"], after["start"])
        # The inputs are left alone: they are the ASR output.
        self.assertEqual(SEGMENTS[1]["text"], " We meet at noon.")
        self.assertEqual(WORDS[5]["word"], "noon")

    def test_an_emptied_segment_drops_its_words_and_text(self):
        lines = build_lines(TRANSCRIPT, SEGMENTS, WORDS)
        text, segments, words = apply_edits(TRANSCRIPT, SEGMENTS, WORDS, lines, {1: ""})
        self.assertEqual(text, " Hello there. Bye.")
        self.assertEqual(segments[1]["text"], "")
        self.assertEqual([word["word"] for word in words], ["Hello", "there", "Bye"])

    def test_segments_that_differ_from_the_text_rebuild_it(self):
        lines = build_lines("hello there we meet at noon bye", SEGMENTS, WORDS)
        text, _, _ = apply_edits(
            "hello there we meet at noon bye",
            SEGMENTS,
            WORDS,
            lines,
            {2: "Goodbye."},
        )
        self.assertEqual(text, "Hello there. We meet at noon. Goodbye.")

    def test_words_alone_are_grouped_into_sentences(self):
        words = [
            {"word": "Hello", "start": 0.0, "end": 0.4},
            {"word": "there.", "start": 0.5, "end": 0.9},
            {"word": "Fine", "start": 1.0, "end": 1.2},
            {"word": "thanks", "start": 1.3, "end": 1.6, "speaker": "S2"},
        ]
        lines = build_lines("Hello there. Fine thanks", None, words)
        self.assertEqual([line.text for line in lines], ["Hello there.", "Fine thanks"])

        text, segments, new_words = apply_edits(
            "Hello there. Fine thanks",
            None,
            words,
            lines,
            {0: "Hi."},
        )
        self.assertEqual(text, "Hi. Fine thanks")
        self.assertIsNone(segments)
        self.assertEqual(
            new_words[0],
            {"word": "Hi.", "start": 0.0, "end": 0.9},
        )
        self.assertEqual(new_words[1:], words[2:])

    def test_plain_text_is_cut_at_sentences_and_keeps_its_paragraphs(self):
        transcript = "First point. Second point!\n\nA new paragraph."
        lines = build_lines(transcript, None, None)
        self.assertEqual(
            [line.text for line in lines],
            ["First point. Second point!", "A new paragraph."],
        )
        self.assertFalse(lines[0].timed)

        text, segments, words = apply_edits(
            transcript,
            None,
            None,
            lines,
            {1: "A corrected paragraph."},
        )
        self.assertEqual(text, "First point. Second point!\n\nA corrected paragraph.")
        self.assertIsNone(segments)
        self.assertIsNone(words)

    def test_long_plain_paragraphs_become_several_lines(self):
        sentence = "This sentence is forty characters long. "
        transcript = (sentence * 20).strip()
        lines = build_lines(transcript, None, None)
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(len(line.text), 300)
        self.assertEqual(" ".join(line.text for line in lines), transcript)

        emptied = apply_edits(transcript, None, None, lines, {0: ""})[0]
        self.assertEqual(emptied, " ".join(line.text for line in lines[1:]))

    def test_a_sentence_without_breaks_is_cut_into_editable_lines(self):
        # Codex on #77: a 12,000-character sentence was a single line, longer
        # than an edit may be.
        words = " ".join(f"word{i}" for i in range(2000))
        lines = build_lines(words, None, None)
        self.assertGreater(len(lines), 30)
        for line in lines:
            self.assertLessEqual(len(line.text), 300)
            self.assertEqual(line.text, line.text.strip())
        self.assertEqual(" ".join(line.text for line in lines), words)

        unspaced = "字" * 1000
        lines = build_lines(unspaced, None, None)
        self.assertEqual([len(line.text) for line in lines], [300, 300, 300, 100])
        self.assertEqual("".join(line.text for line in lines), unspaced)

        spaced = "a" * 299 + "   " + "b" * 50
        self.assertEqual(
            [line.text for line in build_lines(spaced, None, None)],
            ["a" * 299, "b" * 50],
        )

    def test_word_changes_name_the_words_that_changed(self):
        self.assertEqual(
            word_changes("We meet at noon.", "We meet at one."),
            [{"from": "noon", "to": "one"}],
        )
        self.assertEqual(
            word_changes("the voice vault demo", "the VoiceVault demo"),
            [{"from": "voice vault", "to": "VoiceVault"}],
        )
        self.assertEqual(
            word_changes("so um we start", "so we start"),
            [{"from": "um", "to": ""}],
        )
        self.assertEqual(
            word_changes("don't stop", "do not stop"),
            [{"from": "don't", "to": "do not"}],
        )
        self.assertEqual(
            word_changes("e.g. this", "e.g., this"),
            [{"from": "", "to": ","}],
        )
        self.assertEqual(word_changes("same", "same"), [])

    def test_word_changes_of_a_long_edit(self):
        words = [f"word{number}" for number in range(1500)]
        edited = [*words[:700], "changed", *words[701:]]
        self.assertEqual(
            word_changes(" ".join(words), " ".join(edited)),
            [{"from": "word700", "to": "changed"}],
        )

    def test_word_changes_of_repeated_words_are_one_change(self):
        # 10,000 characters, the longest line an edit may send; compared word by
        # word this takes minutes
        started = time.monotonic()
        self.assertEqual(
            word_changes(
                "start " + "a b " * 2498 + "end",
                "start " + "b b a " * 9 + "end",
            ),
            [{"from": ("a b " * 2498).strip(), "to": ("b b a " * 9).strip()}],
        )
        self.assertEqual(word_changes("a " * 5000, "a " * 5000), [])
        self.assertEqual(
            word_changes("a " * 5000, "a " * 4999),
            [{"from": "a", "to": ""}],
        )
        self.assertLess(time.monotonic() - started, 1)


class TranscriptEditRouteTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        with self.session() as db:
            carol = User(email="carol@test", display_name="Carol")
            db.add(carol)
            db.flush()
            db.add(
                ProjectMember(
                    project_id=self.project_id_uuid(),
                    user_id=carol.id,
                    role=ProjectRole.VIEWER,
                ),
            )
            self.carol = self.make_pat(db, carol.id, ["entries:read", "entries:write"])
            entry = Entry(
                title="Standup",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                transcript=TRANSCRIPT,
                transcript_segments=json.dumps(SEGMENTS),
                transcript_words=json.dumps(WORDS),
                word_count=len(WORDS),
                user_id=self.alice_id,
                project_id=self.project_id_uuid(),
            )
            db.add(entry)
            db.commit()
            self.entry_id = str(entry.id)

    def project_id_uuid(self):
        return UUID(self.project_id)

    def url(self, suffix=""):
        return f"/api/entries/{self.entry_id}{suffix}"

    def edit(self, index, text, token=None, **extra):
        return self.client.put(
            self.url(f"/transcript/lines/{index}"),
            json={"text": text, **extra},
            headers=self.auth(token or self.full),
        )

    def entry(self):
        response = self.client.get(self.url(), headers=self.auth(self.full))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def lines(self, token=None):
        response = self.client.get(
            self.url("/transcript/lines"),
            headers=self.auth(token or self.full),
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_lines_are_the_asr_segments(self):
        body = self.lines()
        self.assertTrue(body["timed"])
        self.assertFalse(body["edited"])
        self.assertEqual(
            body["lines"][1],
            {
                "index": 1,
                "start": 1.0,
                "end": 3.0,
                "speaker": None,
                "text": "We meet at noon.",
                "original_text": "We meet at noon.",
                "edited": False,
                "edited_at": None,
                "edited_by": None,
            },
        )
        self.assertFalse(self.entry()["transcript_edited"])

    def test_an_edit_becomes_the_transcript_everyone_uses(self):
        response = self.edit(1, "  We meet\nat one. ")
        self.assertEqual(response.status_code, 200)
        line = response.json()
        self.assertEqual(line["text"], "We meet at one.")
        self.assertEqual(line["original_text"], "We meet at noon.")
        self.assertTrue(line["edited"])
        self.assertEqual(line["edited_by"], "Alice")

        entry = self.entry()
        self.assertTrue(entry["transcript_edited"])
        self.assertNotIn("original_transcript", entry)
        self.assertEqual(entry["transcript"], " Hello there. We meet at one. Bye.")
        self.assertEqual(entry["transcript_segments"][1]["text"], " We meet at one.")
        self.assertIn("one.", [word["word"] for word in entry["transcript_words"]])

        subtitles = self.client.get(
            self.url("/subtitles?format=srt"),
            headers=self.auth(self.full),
        )
        self.assertEqual(subtitles.status_code, 200)
        self.assertIn("We meet at one.", subtitles.text)
        self.assertNotIn("noon", subtitles.text)

        body = self.lines()
        self.assertTrue(body["edited"])
        self.assertEqual(body["lines"][1]["text"], "We meet at one.")
        self.assertFalse(body["lines"][0]["edited"])

        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.full),
        )
        self.assertEqual(history.status_code, 200)
        (annotation,) = history.json()
        self.assertEqual(annotation["line_index"], 1)
        self.assertEqual(annotation["original_text"], "We meet at noon.")
        self.assertEqual(annotation["previous_text"], "We meet at noon.")
        self.assertEqual(annotation["text"], "We meet at one.")
        self.assertTrue(annotation["active"])
        self.assertEqual(annotation["author"]["display_name"], "Alice")
        self.assertEqual((annotation["start"], annotation["end"]), (1.0, 3.0))

    def test_reverting_every_line_restores_the_asr_output_exactly(self):
        self.assertEqual(self.edit(0, "Hi there.").status_code, 200)
        self.assertEqual(self.edit(2, "Goodbye.").status_code, 200)
        self.assertEqual(self.edit(0, "Hello there.").status_code, 200)
        self.assertTrue(self.entry()["transcript_edited"])
        self.assertEqual(self.edit(2, "Bye.").status_code, 200)

        with self.session() as db:
            entry = db.get(Entry, UUID(self.entry_id))
            self.assertEqual(entry.transcript, TRANSCRIPT)
            self.assertEqual(entry.transcript_segments, json.dumps(SEGMENTS))
            self.assertEqual(entry.transcript_words, json.dumps(WORDS))
            self.assertIsNone(entry.original_transcript)
            self.assertIsNone(entry.original_transcript_segments)
            self.assertIsNone(entry.original_transcript_words)
            self.assertEqual(entry.word_count, len(WORDS))
        self.assertFalse(self.entry()["transcript_edited"])
        self.assertFalse(self.lines()["edited"])

        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.full),
        )
        # Nothing is rewritten: four edits, newest first.
        self.assertEqual(
            [(a["line_index"], a["previous_text"], a["text"]) for a in history.json()],
            [
                (2, "Goodbye.", "Bye."),
                (0, "Hi there.", "Hello there."),
                (2, "Bye.", "Goodbye."),
                (0, "Hello there.", "Hi there."),
            ],
        )

    def test_an_unchanged_text_records_nothing(self):
        self.assertEqual(self.edit(1, " We meet at noon. ").status_code, 200)
        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.full),
        )
        self.assertEqual(history.json(), [])
        self.assertFalse(self.entry()["transcript_edited"])

    def test_a_line_changed_in_the_meantime_is_refused(self):
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)
        stale = self.edit(1, "We meet at two.", expected_text="We meet at noon.")
        self.assertEqual(stale.status_code, 409)
        self.assertIn("reload", stale.json()["detail"])
        self.assertEqual(self.lines()["lines"][1]["text"], "We meet at one.")

        current = self.edit(1, "We meet at two.", expected_text="We meet at one.")
        self.assertEqual(current.status_code, 200)
        self.assertEqual(current.json()["text"], "We meet at two.")

    def test_editors_edit_and_viewers_read(self):
        bob = self.edit(2, "See you.", token=self.bob)
        self.assertEqual(bob.status_code, 200)
        self.assertEqual(bob.json()["edited_by"], "Bob")

        self.assertEqual(self.edit(2, "Later.", token=self.carol).status_code, 403)
        self.assertEqual(self.edit(2, "Later.", token=self.read).status_code, 403)
        self.assertEqual(self.lines(token=self.carol)["lines"][2]["text"], "See you.")
        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.read),
        )
        self.assertEqual(history.status_code, 200)
        self.assertEqual(len(history.json()), 1)

    def test_unknown_lines_and_unfinished_transcripts(self):
        self.assertEqual(self.edit(3, "Extra.").status_code, 404)
        self.assertEqual(self.edit(-1, "Extra.").status_code, 404)
        with self.session() as db:
            entry = db.query(Entry).one()
            entry.status = EntryStatus.ERROR
            db.commit()
        self.assertEqual(self.edit(0, "Hi.").status_code, 409)

    def test_retranscription_keeps_the_edits_as_history_only(self):
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)
        with self.session() as db:
            entry_id = db.query(Entry).one().id
            EntryService(db).requeue_for_transcription(entry_id)
        with self.session() as db:
            entry = db.query(Entry).one()
            self.assertIsNone(entry.original_transcript)
            # The worker stores a new transcript with the same wording.
            entry.transcript = TRANSCRIPT
            entry.transcript_segments = json.dumps(SEGMENTS)
            entry.transcript_words = json.dumps(WORDS)
            entry.status = EntryStatus.READY
            db.commit()

        body = self.lines()
        self.assertFalse(body["edited"])
        self.assertEqual(body["lines"][1]["text"], "We meet at noon.")
        self.assertFalse(self.entry()["transcript_edited"])
        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.full),
        )
        (annotation,) = history.json()
        self.assertFalse(annotation["active"])
        self.assertEqual(annotation["text"], "We meet at one.")

        # A new edit starts from the new ASR output.
        self.assertEqual(self.edit(0, "Hi there.").status_code, 200)
        self.assertEqual(self.entry()["transcript"], " Hi there. We meet at noon. Bye.")

    def test_queueing_by_status_forgets_the_edits(self):
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)
        response = self.client.put(
            self.url("/status"),
            json={"status": "IN_PROGRESS"},
            headers=self.auth(self.full),
        )
        self.assertEqual(response.status_code, 200)
        with self.session() as db:
            entry = db.query(Entry).one()
            self.assertIsNone(entry.original_transcript)
            self.assertFalse(db.query(TranscriptAnnotation).one().active)

    def test_a_long_pasted_sentence_can_be_edited(self):
        words = " ".join(f"word{i}" for i in range(2000))
        with self.session() as db:
            entry = db.query(Entry).one()
            entry.transcript = words
            entry.transcript_segments = None
            entry.transcript_words = None
            db.commit()

        first = self.lines()["lines"][0]["text"]
        response = self.edit(0, "Corrected start.", expected_text=first)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.entry()["transcript"].startswith("Corrected start. word"))

    def test_a_pasted_transcript_is_edited_without_timecodes(self):
        with self.session() as db:
            entry = db.query(Entry).one()
            entry.transcript = "First point. Second point.\n\nThird point."
            entry.transcript_segments = None
            entry.transcript_words = None
            entry.word_count = 6
            db.commit()

        body = self.lines()
        self.assertFalse(body["timed"])
        self.assertEqual(
            [(line["text"], line["start"]) for line in body["lines"]],
            [("First point. Second point.", None), ("Third point.", None)],
        )
        # Plain lines keep line breaks typed into them.
        response = self.edit(1, "Third point,\nwith a remark.")
        self.assertEqual(response.status_code, 200)
        entry = self.entry()
        self.assertEqual(
            entry["transcript"],
            "First point. Second point.\n\nThird point,\nwith a remark.",
        )
        with self.session() as db:
            self.assertEqual(db.query(Entry).one().word_count, 9)

    def entry_with(self, transcript, owner=None, project=True):
        with self.session() as db:
            entry = Entry(
                title="Other",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                transcript=transcript,
                user_id=owner or self.alice_id,
                project_id=self.project_id_uuid() if project else None,
            )
            db.add(entry)
            db.commit()
            return str(entry.id)

    def corrections(self, token=None, **params):
        response = self.client.get(
            "/api/entries/corrections",
            params=params,
            headers=self.auth(token or self.full),
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_a_correction_repeated_in_one_line_counts_once(self):
        other = self.entry_with("The foo and the foo.")
        response = self.client.put(
            f"/api/entries/{other}/transcript/lines/0",
            json={"text": "The bar and the bar."},
            headers=self.auth(self.full),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [
                (item["from"], item["to"], item["count"])
                for item in self.corrections()["corrections"]
            ],
            [("foo", "bar", 1)],
        )

    def test_kept_corrections_become_a_memory_across_entries(self):
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)
        other = self.entry_with("The meeting is at noon. Bring notes.")
        response = self.client.put(
            f"/api/entries/{other}/transcript/lines/0",
            json={"text": "The meeting is at one. Bring notes."},
            headers=self.auth(self.full),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.edit(0, "Hello, there.").status_code, 200)

        body = self.corrections()
        self.assertEqual(body["total"], 2)
        first, second = body["corrections"]
        self.assertEqual(
            (first["from"], first["to"], first["count"], first["entries"]),
            ("noon", "one", 2, 2),
        )
        self.assertEqual((second["from"], second["to"], second["count"]), ("", ",", 1))
        self.assertEqual(
            [item["from"] for item in self.corrections(search="NOON")["corrections"]],
            ["noon"],
        )
        self.assertEqual(self.corrections(limit=1)["total"], 2)
        self.assertEqual(len(self.corrections(limit=1)["corrections"]), 1)

        # History of one entry: each edit with the words it changed.
        history = self.client.get(
            self.url("/annotations"),
            headers=self.auth(self.full),
        )
        self.assertEqual(
            [edit["changes"] for edit in history.json()],
            [[{"from": "", "to": ","}], [{"from": "noon", "to": "one"}]],
        )

    def test_reverted_corrections_are_forgotten_and_old_transcripts_remembered(self):
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)
        self.assertEqual(self.edit(2, "Goodbye.").status_code, 200)
        self.assertEqual(self.edit(2, "Bye.").status_code, 200)
        with self.session() as db:
            EntryService(db).requeue_for_transcription(UUID(self.entry_id))

        body = self.corrections()
        self.assertEqual(
            [(item["from"], item["to"]) for item in body["corrections"]],
            [("noon", "one")],
        )

    def test_the_memory_only_holds_entries_the_caller_may_view(self):
        private = self.entry_with("A private remark.", project=False)
        self.client.put(
            f"/api/entries/{private}/transcript/lines/0",
            json={"text": "A secret remark."},
            headers=self.auth(self.full),
        )
        self.assertEqual(self.edit(1, "We meet at one.").status_code, 200)

        mine = {(c["from"], c["to"]) for c in self.corrections()["corrections"]}
        self.assertEqual(mine, {("private", "secret"), ("noon", "one")})
        # Bob is an editor of the project, not of Alice's private entry.
        bobs = {(c["from"], c["to"]) for c in self.corrections(self.bob)["corrections"]}
        self.assertEqual(bobs, {("noon", "one")})
        in_project = self.corrections(project_id=self.project_id)["corrections"]
        self.assertEqual([(c["from"], c["to"]) for c in in_project], [("noon", "one")])
