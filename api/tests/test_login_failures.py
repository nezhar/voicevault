import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from loguru import logger

from app.api.routes import auth
from app.core.config import settings


class LoginFailureTests(TestCase):
    def setUp(self):
        app = FastAPI()
        app.include_router(auth.router, prefix="/api/auth")
        self.client = TestClient(app)
        patcher = patch.object(settings, "access_token", "the-right-token")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lines = []
        sink = logger.add(self.lines.append, format="{message}")
        self.addCleanup(logger.remove, sink)

    def test_a_wrong_token_is_logged_without_its_value(self):
        for path in ("/api/auth/login", "/api/auth/verify"):
            with self.subTest(path=path):
                self.lines.clear()
                response = self.client.post(
                    path,
                    json={"token": "a-wrong-token"},
                    headers={"X-Forwarded-For": "203.0.113.7"},
                )
                self.assertEqual(response.status_code, 401)
                [line] = self.lines
                self.assertIn("authentication_failed reason=invalid", line)
                self.assertIn(f"path={path}", line)
                self.assertIn("forwarded_for=203.0.113.7", line)
                self.assertNotIn("a-wrong-token", line)

    def test_a_successful_login_is_not(self):
        response = self.client.post(
            "/api/auth/login",
            json={"token": "the-right-token"},
        )
        self.assertEqual(response.json()["token"], "the-right-token")
        self.assertEqual(self.lines, [])
