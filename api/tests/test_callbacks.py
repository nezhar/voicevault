"""The optional callback URL and secret on uploads, URL imports and upload links."""

import base64
import sys
from pathlib import Path
from unittest import TestCase
from uuid import UUID

sys.path.append(str(Path(__file__).resolve().parents[1]))

from pydantic import ValidationError

from app.core.callbacks import (
    normalize_callback,
    normalize_callback_secret,
    normalize_callback_url,
)
from app.models.entry import Entry
from app.models.schemas import EntryCreate, UploadSessionCreate
from app.models.upload_session import UploadSession
from tests.test_uploads import UploadTestCase

SECRET = "whsec_" + base64.b64encode(b"s" * 32).decode()
URL = "https://hooks.example.com/voicevault?token=abc"


class NormalizeTests(TestCase):
    def test_urls(self):
        self.assertEqual(normalize_callback_url(f"  {URL} "), URL)
        self.assertEqual(
            normalize_callback_url("http://receiver:9000/in"),
            "http://receiver:9000/in",
        )
        self.assertIsNone(normalize_callback_url(None))
        self.assertIsNone(normalize_callback_url("   "))
        for bad in (
            "ftp://hooks.example.com/",
            "hooks.example.com/in",
            "https:///in",
            "https://hooks.example.com/a b",
            "https://hooks.example.com/\x00",
            "https://hooks.example.com:99999/",
            "https://hooks.example.com/" + "a" * 2048,
        ):
            with self.subTest(url=bad), self.assertRaises(ValueError):
                normalize_callback_url(bad)

    def test_secrets(self):
        self.assertEqual(normalize_callback_secret(f" {SECRET} "), SECRET)
        bare = base64.b64encode(b"s" * 24).decode()
        self.assertEqual(normalize_callback_secret(bare), bare)
        self.assertIsNone(normalize_callback_secret(""))
        for bad in (
            "not base64!",
            "whsec_" + base64.b64encode(b"short").decode(),
            base64.b64encode(b"s" * 65).decode(),
        ):
            with self.subTest(secret=bad), self.assertRaises(ValueError):
                normalize_callback_secret(bad)

    def test_secret_needs_a_url(self):
        self.assertEqual(normalize_callback(URL, None), (URL, None))
        with self.assertRaises(ValueError):
            normalize_callback(None, SECRET)
        with self.assertRaises(ValidationError):
            EntryCreate(title="t", callback_secret=SECRET)
        with self.assertRaises(ValidationError):
            UploadSessionCreate(callback_url="javascript:alert(1)")


class CallbackRouteTests(UploadTestCase):
    def stored(self, entry_id):
        with self.session() as db:
            entry = db.get(Entry, UUID(entry_id))
            return entry.callback_url, entry.callback_secret

    def assert_not_exposed(self, body):
        self.assertNotIn("callback_url", body)
        self.assertNotIn("callback_secret", body)
        self.assertNotIn(SECRET, str(body))

    def upload(self, **form):
        return self.client.post(
            "/api/entries/upload",
            headers=self.auth(self.full),
            data={"title": "Recording", **form},
            files={"file": ("meeting.mp3", b"audio", "audio/mpeg")},
        )

    def test_upload_stores_the_callback(self):
        response = self.upload(callback_url=URL, callback_secret=SECRET)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_not_exposed(response.json())
        self.assertEqual(self.stored(response.json()["id"]), (URL, SECRET))

        detail = self.client.get(
            f"/api/entries/{response.json()['id']}",
            headers=self.auth(self.full),
        )
        self.assert_not_exposed(detail.json())

    def test_upload_without_callback(self):
        response = self.upload(callback_url="", callback_secret="")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.stored(response.json()["id"]), (None, None))

    def test_upload_refuses_a_bad_callback_before_storing(self):
        for form in (
            {"callback_url": "file:///etc/passwd"},
            {"callback_secret": SECRET},
            {"callback_url": URL, "callback_secret": "secret"},
        ):
            with self.subTest(form=form):
                response = self.upload(**form)
                self.assertEqual(response.status_code, 422)
                self.assertIn("callback", response.json()["detail"])
        self.assertEqual(self.entry_count(), 0)
        self.assertEqual(self.s3.objects, {})

    def test_url_import_stores_the_callback(self):
        response = self.client.post(
            "/api/entries/url",
            headers=self.auth(self.full),
            json={
                "title": "Talk",
                "source_url": "https://www.youtube.com/watch?v=abc",
                "callback_url": URL,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_not_exposed(response.json())
        self.assertEqual(self.stored(response.json()["id"]), (URL, None))

        refused = self.client.post(
            "/api/entries/url",
            headers=self.auth(self.full),
            json={
                "title": "Talk",
                "source_url": "https://www.youtube.com/watch?v=abc",
                "callback_url": "gopher://hooks.example.com/",
            },
        )
        self.assertEqual(refused.status_code, 422)

    def test_upload_link_hands_the_callback_to_its_entry(self):
        response = self.client.post(
            "/api/entries/upload-sessions",
            headers=self.auth(self.full),
            json={
                "filename": "talk.mp3",
                "callback_url": URL,
                "callback_secret": SECRET,
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        link = response.json()
        self.assert_not_exposed(link)
        with self.session() as db:
            session = db.get(UploadSession, UUID(link["id"]))
            self.assertEqual(
                (session.callback_url, session.callback_secret),
                (URL, SECRET),
            )

        for info in (
            self.client.get(
                f"/api/uploads/{link['id']}",
                headers=self.auth(link["token"]),
            ),
            self.client.get(
                f"/api/entries/upload-sessions/{link['id']}",
                headers=self.auth(self.full),
            ),
        ):
            self.assertEqual(info.status_code, 200)
            self.assert_not_exposed(info.json())

        uploaded = self.client.put(
            f"/api/uploads/{link['id']}",
            headers=self.auth(link["token"]),
            content=b"audio",
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assert_not_exposed(uploaded.json())
        self.assertEqual(self.stored(uploaded.json()["entry"]["id"]), (URL, SECRET))

    def test_upload_link_refuses_a_bad_callback(self):
        response = self.client.post(
            "/api/entries/upload-sessions",
            headers=self.auth(self.full),
            json={"callback_secret": SECRET},
        )
        self.assertEqual(response.status_code, 422)
