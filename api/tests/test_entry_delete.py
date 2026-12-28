"""Deleting an entry deletes its recording, against real routes and SQLite."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.models.entry import Entry, EntryStatus, SourceType
from app.scripts.delete_orphaned_recordings import clean_up, entry_id_of
from tests.test_uploads import FakeS3, UploadTestCase


class DeleteTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        patcher = patch("app.services.entry_service.S3Service", self.s3)
        patcher.start()
        self.addCleanup(patcher.stop)
        with self.session() as db:
            self.token = self.make_pat(
                db,
                self.alice_id,
                ["entries.upload", "entries.view", "entries.delete"],
            )

    def upload(self):
        response = self.client.post(
            "/api/entries/upload",
            data={"title": "Weekly sync"},
            files={"file": ("sync.mp3", b"audio", "audio/mpeg")},
            headers=self.auth(self.token),
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    def delete(self, entry_id):
        return self.client.delete(
            f"/api/entries/{entry_id}",
            headers=self.auth(self.token),
        )

    def test_the_recording_goes_with_the_entry(self):
        kept, deleted = self.upload(), self.upload()

        self.assertEqual(self.delete(deleted).status_code, 200)

        self.assertEqual(list(self.s3.objects), [f"uploads/{kept}.mp3"])
        self.assertEqual(self.entry_count(), 1)

    def test_a_storage_error_keeps_the_entry(self):
        entry_id = self.upload()

        with patch.object(FakeS3, "delete_file", return_value=False):
            response = self.delete(entry_id)
        self.assertEqual(response.status_code, 503)
        with patch(
            "app.services.entry_service.S3Service",
            side_effect=RuntimeError("storage is down"),
        ):
            self.assertEqual(self.delete(entry_id).status_code, 503)
        self.assertEqual(self.entry_count(), 1)

        self.assertEqual(self.delete(entry_id).status_code, 200)
        self.assertEqual(self.entry_count(), 0)

    def test_an_entry_without_a_recording_needs_no_storage(self):
        with self.session() as db:
            entry = Entry(
                title="Pasted",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                user_id=self.alice_id,
            )
            db.add(entry)
            db.commit()
            entry_id = entry.id

        with patch("app.services.entry_service.S3Service", side_effect=RuntimeError):
            self.assertEqual(self.delete(entry_id).status_code, 200)


class OrphanTests(UploadTestCase):
    def bucket(self, *objects):
        """S3Service over (key, age in hours) pairs, listed one object per page."""

        now = datetime.now(timezone.utc)
        stored = {key: now - timedelta(hours=age) for key, age in objects}

        def paginate(Bucket, Prefix):
            yield {}
            for key, modified in list(stored.items()):
                if key.startswith(Prefix):
                    item = {"Key": key, "Size": 1000, "LastModified": modified}
                    yield {"Contents": [item]}

        paginator = SimpleNamespace(paginate=paginate)
        return stored, SimpleNamespace(
            bucket_name="voicevault",
            s3_client=SimpleNamespace(get_paginator=lambda name: paginator),
            delete_file=lambda key: stored.pop(key, None) is not None,
        )

    def test_only_old_recordings_without_an_entry_are_deleted(self):
        with self.session() as db:
            entry = Entry(
                title="Kept",
                source_type=SourceType.UPLOAD,
                status=EntryStatus.READY,
                user_id=self.alice_id,
            )
            db.add(entry)
            db.commit()
            orphaned = [
                f"uploads/{uuid4()}.mp3",
                f"files/{(gone := uuid4())}/{gone}.mp3",
            ]
            kept = [
                (f"uploads/{entry.id}.mp3", 100),
                (f"files/{entry.id}/{entry.id}.mp3", 100),
                (f"uploads/{uuid4()}.mp3", 1),  # may still be uploading
                ("uploads/notes.txt", 100),  # not written by VoiceVault
                (f"backups/{uuid4()}.mp3", 100),
            ]
            stored, s3 = self.bucket(*[(key, 100) for key in orphaned], *kept)

            listed = clean_up(db, s3)
            self.assertEqual((listed["orphaned"], listed["deleted"]), (2, 0))
            self.assertEqual(len(stored), 7)

            self.assertEqual(clean_up(db, s3, delete=True)["deleted"], 2)
            self.assertEqual(set(stored), {key for key, _ in kept})

    def test_entry_id_of(self):
        entry_id = UUID("11111111-2222-3333-4444-555555555555")
        for key in (f"uploads/{entry_id}.mp3", f"files/{entry_id}/{entry_id}.mp3"):
            self.assertEqual(entry_id_of(key), entry_id)
        for key in ("uploads/a.mp3", f"uploads/{entry_id}", f"{entry_id}.mp3"):
            self.assertIsNone(entry_id_of(key))
