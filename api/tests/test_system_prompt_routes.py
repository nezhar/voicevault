import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import uuid4

sys.path.append(str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import system_prompts
from app.core import auth as auth_module
from app.core.auth import get_current_user
from app.core.config import AuthMode, Settings
from app.db.database import get_db
from permission_stubs import stub_permissions

ADMIN = SimpleNamespace(
    id=uuid4(),
    email="ada@corp.com",
    display_name="Ada",
    is_system=False,
)
MEMBER = SimpleNamespace(
    id=uuid4(),
    email="bob@corp.com",
    display_name="Bob",
    is_system=False,
)
LOCAL_USER = SimpleNamespace(
    id=uuid4(),
    email="local@voicevault.local",
    display_name="Local User",
    is_system=True,
)


def make_prompt(task="chat", body="Talk about {transcript}") -> SimpleNamespace:
    return SimpleNamespace(
        task=task,
        body=body,
        updated_at=datetime(2026, 12, 15, 9, 30),
    )


class SystemPromptRouteTestCase(TestCase):
    """The router on its own, with the auth and DB dependencies overridden."""

    auth_mode = AuthMode.OIDC
    admin_emails = "ada@corp.com"

    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(system_prompts.router, prefix="/api/system-prompts")
        self.app.dependency_overrides[get_db] = lambda: MagicMock()
        self.client = TestClient(self.app)
        stub_permissions(self)

        service_patch = patch.object(system_prompts, "SystemPromptService")
        self.service = service_patch.start().return_value
        self.addCleanup(service_patch.stop)

        settings = Settings(
            _env_file=None,
            auth_mode=self.auth_mode,
            admin_emails=self.admin_emails,
        )
        settings_patch = patch.object(auth_module, "settings", settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)

    def act_as(self, user: SimpleNamespace) -> None:
        self.app.dependency_overrides[get_current_user] = lambda: user


class TemplateManagerTests(SystemPromptRouteTestCase):
    def test_lists_prompts_with_utc_timestamps(self):
        self.act_as(ADMIN)
        self.service.list_prompts.return_value = [
            make_prompt("chat"),
            make_prompt("summary", "Summarize"),
        ]

        response = self.client.get("/api/system-prompts/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()[0],
            {
                "task": "chat",
                "body": "Talk about {transcript}",
                "updated_at": "2026-12-15T09:30:00Z",
            },
        )
        self.assertEqual(response.json()[1]["task"], "summary")

    def test_updates_a_prompt(self):
        self.act_as(ADMIN)
        self.service.update_prompt.return_value = make_prompt("summary", "Short")

        response = self.client.put(
            "/api/system-prompts/summary",
            json={"body": "Short"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["body"], "Short")
        self.service.update_prompt.assert_called_once_with("summary", "Short")

    def test_resets_a_prompt(self):
        self.act_as(ADMIN)
        self.service.reset_to_default.return_value = make_prompt("chat")

        response = self.client.post("/api/system-prompts/chat/reset")

        self.assertEqual(response.status_code, 200)
        self.service.reset_to_default.assert_called_once_with("chat")

    def test_unknown_task_is_rejected(self):
        self.act_as(ADMIN)

        response = self.client.put("/api/system-prompts/other", json={"body": "x"})

        self.assertEqual(response.status_code, 422)
        self.service.update_prompt.assert_not_called()


class InvalidPromptTests(SystemPromptRouteTestCase):
    """A broken prompt is refused with a detail the settings page can show."""

    def test_blank_body_is_422_with_a_message(self):
        self.act_as(ADMIN)

        response = self.client.put("/api/system-prompts/summary", json={"body": " "})

        self.assertEqual(response.status_code, 422)
        self.assertIn("cannot be empty", response.json()["detail"])
        self.service.update_prompt.assert_not_called()

    def test_chat_prompt_without_transcript_is_422(self):
        self.act_as(ADMIN)

        response = self.client.put(
            "/api/system-prompts/chat",
            json={"body": "Be helpful"},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("{transcript}", response.json()["detail"])
        self.service.update_prompt.assert_not_called()


class EveryoneElseTests(SystemPromptRouteTestCase):
    """Without templates.manage the routes do not exist, reads included."""

    def test_list_is_404(self):
        self.act_as(MEMBER)

        response = self.client.get("/api/system-prompts/")

        self.assertEqual(response.status_code, 404)
        self.service.list_prompts.assert_not_called()

    def test_update_is_404_and_nothing_is_written(self):
        self.act_as(MEMBER)

        response = self.client.put("/api/system-prompts/chat", json={"body": "x"})

        self.assertEqual(response.status_code, 404)
        self.service.update_prompt.assert_not_called()

    def test_reset_is_404_and_nothing_is_written(self):
        self.act_as(MEMBER)

        response = self.client.post("/api/system-prompts/chat/reset")

        self.assertEqual(response.status_code, 404)
        self.service.reset_to_default.assert_not_called()


class SharedLocalUserTests(SystemPromptRouteTestCase):
    """none/token mode: the shared local user is the operator."""

    auth_mode = AuthMode.TOKEN
    admin_emails = ""

    def test_shared_local_user_may_edit_prompts(self):
        self.act_as(LOCAL_USER)
        self.service.update_prompt.return_value = make_prompt()

        response = self.client.put(
            "/api/system-prompts/chat",
            json={"body": "Talk about {transcript}"},
        )

        self.assertEqual(response.status_code, 200)
