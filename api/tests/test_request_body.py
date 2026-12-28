"""Request bodies are bounded, and a file is only received from a known caller."""

import asyncio
import os
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LLM_BASE_URL", "http://llm.invalid/v1")
os.environ.setdefault("LLM_MODEL", "test")

from fastapi.testclient import TestClient

from app.core import request_body
from app.core.config import settings
from app.core.request_body import MAX_REQUEST_BODY, MULTIPART_ROOM, body_limit
from app.main import app
from tests.test_uploads import UploadTestCase


class BodyLimitTests(TestCase):
    def setUp(self):
        self.client = TestClient(app)
        patcher = patch.object(request_body, "MAX_REQUEST_BODY", 1000)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_only_uploads_may_be_large(self):
        large = settings.max_upload_size + MULTIPART_ROOM
        for path, limit in (
            ("/api/entries/upload", large),
            ("/api/uploads/11111111-2222-3333-4444-555555555555", large),
            ("/api/entries/upload-sessions", 1000),
            ("/api/entries/transcript", 1000),
            ("/api/auth/login", 1000),
            ("/api/uploads/a/b", 1000),
            ("/mcp", 1000),
        ):
            with self.subTest(path=path):
                self.assertEqual(body_limit(path), limit)

    def test_a_declared_length_over_the_limit_is_refused(self):
        for path in ("/api/auth/login", "/api/entries/transcript", "/api/none"):
            with self.subTest(path=path):
                response = self.client.post(path, content=b"x" * 1001)
                self.assertEqual(response.status_code, 413)
                self.assertIn("1000 bytes", response.json()["detail"])

    def test_a_chunked_body_over_the_limit_is_refused(self):
        sent = []

        def body():
            for _ in range(100):
                sent.append(1)
                yield b"x" * 100

        response = self.client.post(
            "/api/auth/login",
            content=body(),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)

    def test_other_requests_are_unaffected(self):
        with patch.object(settings, "access_token", "right"):
            response = self.client.post("/api/auth/login", json={"token": "right"})
        self.assertEqual(response.status_code, 200)

    def test_a_browser_on_another_origin_can_read_the_error(self):
        origin = settings.cors_origins_list[0]
        response = self.client.post(
            "/api/auth/login",
            content=b"x" * 1001,
            headers={"Origin": origin},
        )
        self.assertEqual(response.headers["access-control-allow-origin"], origin)


class ProxyLimitTests(TestCase):
    def test_nginx_uses_the_same_limit(self):
        root = Path(__file__).resolve().parents[2]
        megabytes = MAX_REQUEST_BODY // 1024 // 1024
        for name in (
            "ui/nginx.conf",
            "ui/nginx.conf.template",
            "docs/nginx-proxy.conf",
        ):
            with self.subTest(name=name):
                self.assertIn(
                    f"client_max_body_size {megabytes}M;",
                    (root / name).read_text(),
                )


class AuthenticateFirstTests(UploadTestCase):
    def upload(self, headers):
        """Status and how many body chunks the app asked for."""

        read = []
        sent = []

        async def receive():
            read.append(1)
            return {"type": "http.request", "body": b"x" * 1000, "more_body": True}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/entries/upload",
            "raw_path": b"/api/entries/upload",
            "root_path": "",
            "query_string": b"",
            "http_version": "1.1",
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 1),
            "headers": [
                (b"content-type", b"multipart/form-data; boundary=b"),
                *headers,
            ],
        }
        asyncio.run(self.client.app(scope, receive, send))
        return sent[0]["status"], len(read)

    def test_the_file_is_not_read_without_valid_credentials(self):
        with self.session() as db:
            viewer = self.make_pat(db, self.alice_id, ["entries.view"])
        for headers, status in (
            ([], 401),
            ([(b"authorization", b"Bearer vvpat_unknown")], 401),
            ([(b"authorization", f"Bearer {viewer}".encode())], 403),
        ):
            with self.subTest(headers=headers):
                self.assertEqual(self.upload(headers), (status, 0))

    def test_a_valid_upload_still_works(self):
        with self.session() as db:
            token = self.make_pat(db, self.alice_id, ["entries.upload"])
        response = self.client.post(
            "/api/entries/upload",
            data={"title": "Weekly sync"},
            files={"file": ("sync.mp3", b"audio", "audio/mpeg")},
            headers=self.auth(token),
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(self.s3.objects), 1)

    def test_the_form_stays_documented(self):
        operation = self.client.app.openapi()["paths"]["/api/entries/upload"]["post"]
        self.assertIn("multipart/form-data", operation["requestBody"]["content"])
