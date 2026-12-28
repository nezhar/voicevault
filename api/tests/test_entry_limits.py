"""Values the database cannot take are a 422, not a server error."""

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from tests.test_uploads import UploadTestCase


class EntryLimitTests(UploadTestCase):
    def setUp(self):
        super().setUp()
        with self.session() as db:
            token = self.make_pat(
                db,
                self.alice_id,
                [
                    "entries.view",
                    "entries.upload",
                    "entries.import_url",
                    "entries.import_transcript",
                ],
            )
        self.client.headers.update(self.auth(token))

    def test_paging(self):
        for query in (
            "page=0",
            "page=-1",
            f"page={10**20}",
            "per_page=0",
            "per_page=-1",
            "per_page=101",
        ):
            with self.subTest(query=query):
                response = self.client.get(f"/api/entries/?{query}")
                self.assertEqual(response.status_code, 422)
        for query in ("", "?page=1&per_page=1", "?per_page=100", "?page=1000000"):
            with self.subTest(query=query):
                response = self.client.get(f"/api/entries/{query}")
                self.assertEqual(response.status_code, 200)

    def create(self, path, **values):
        if path == "upload":
            files = {"file": ("a.mp3", b"audio", "audio/mpeg")}
            return self.client.post("/api/entries/upload", data=values, files=files)
        body = {
            "url": {"source_url": "https://example.com/a.mp3"},
            "transcript": {"transcript": "Hello."},
        }[path]
        return self.client.post(f"/api/entries/{path}", json={**body, **values})

    def test_titles(self):
        for path in ("upload", "url", "transcript"):
            with self.subTest(path=path):
                self.assertEqual(self.create(path, title="x" * 256).status_code, 422)
                self.assertEqual(self.create(path, title="x" * 255).status_code, 200)

    def test_upload_language_and_source_url(self):
        response = self.create("upload", title="a", language="x" * 17)
        self.assertEqual(response.status_code, 422)
        for length, status in ((1024, 200), (1025, 422)):
            url = "https://example.com/".ljust(length, "a")
            with self.subTest(length=length):
                response = self.create("url", title="a", source_url=url)
                self.assertEqual(response.status_code, status)
        # 400 characters that take 9 each once they are percent-encoded
        response = self.create(
            "url",
            title="a",
            source_url="https://example.com/" + "€" * 400,
        )
        self.assertEqual(response.status_code, 422)
