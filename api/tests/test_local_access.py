import os
import re
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("LLM_BASE_URL", "http://llm.invalid/v1")
os.environ.setdefault("LLM_MODEL", "test")

from fastapi.testclient import TestClient

from app.core.config import AuthMode, settings
from app.main import app


class LocalAccessTests(TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.set(auth_mode=AuthMode.NONE)
        self.set(cors_origins="http://localhost:3000", public_base_url=None)

    def set(self, **values):
        for name, value in values.items():
            patcher = patch.object(settings, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def status(self, **headers):
        return self.client.get("/health", headers=headers).status_code

    def test_local_names_are_answered(self):
        for host in (
            "localhost:8000",
            "127.0.0.1:8000",
            "[::1]:8000",
            "192.168.1.20:3000",
            "nas:3000",
            "nas.local",
        ):
            with self.subTest(host=host):
                self.assertEqual(self.status(Host=host), 200)

    def test_a_public_domain_is_refused_unless_configured(self):
        for host in ("rebind.example.com", "127.0.0.1.example.com:8000", "[bad"):
            with self.subTest(host=host):
                self.assertEqual(self.status(Host=host), 403)
        self.set(public_base_url="https://vv.example.com")
        self.assertEqual(self.status(Host="vv.example.com"), 200)

    def test_other_origins_are_refused(self):
        for origin, status in (
            ("https://other.example.com", 403),
            ("null", 403),
            ("http://localhost:3000", 200),
            ("http://localhost:8000", 200),
            ("http://192.168.1.20:3000", 403),
        ):
            with self.subTest(origin=origin):
                self.assertEqual(
                    self.status(Host="localhost:8000", Origin=origin),
                    status,
                )
        # nginx in the ui container passes the host on without its port
        self.assertEqual(
            self.status(Host="192.168.1.20", Origin="http://192.168.1.20:3000"),
            200,
        )

    def test_personal_access_tokens_are_checked_by_the_api_itself(self):
        headers = {"Host": "voicevault.internal", "Authorization": "Bearer vvpat_x"}
        self.assertEqual(self.status(**headers), 200)
        headers = {"Host": "rebind.example.com", "Authorization": "Bearer other"}
        self.assertEqual(self.status(**headers), 403)

    def test_modes_with_a_login_are_unaffected(self):
        for mode in (AuthMode.TOKEN, AuthMode.OIDC):
            self.set(auth_mode=mode)
            with self.subTest(mode=mode):
                self.assertEqual(
                    self.status(Host="vv.example.com", Origin="https://x.example"),
                    200,
                )


class PublishedPortTests(TestCase):
    def test_no_service_listens_on_every_network_by_default(self):
        root = Path(__file__).resolve().parents[2]
        for path in root.glob("compose*.yml"):
            ports = re.findall(
                r'^ {4}ports:\n((?: {6}- ".*"\n)+)',
                path.read_text(),
                re.M,
            )
            self.assertTrue(ports, path.name)
            for line in "".join(ports).splitlines():
                with self.subTest(file=path.name, port=line.strip()):
                    self.assertRegex(line, r'- "(127\.0\.0\.1|\$\{BIND_ADDRESS:-127)')
