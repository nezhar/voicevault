import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import socket
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from loguru import logger

sys.path.append(str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.models.entry import EntryStatus, SourceType
from app.services.callback_service import (
    CallbackDispatcher,
    build_event,
    sign,
)
from app.services.entry_service import EntryService
from app.services.public_network import is_public_address

logger.remove()

SECRET = "whsec_" + base64.b64encode(b"k" * 32).decode()
PUBLIC_IP = ipaddress.ip_address("93.184.216.34")
ENTRY_ID = uuid.UUID("11111111-2222-3333-4444-555555555555")


def entry(**overrides):
    values = {
        "id": ENTRY_ID,
        "title": "Weekly sync",
        "status": EntryStatus.READY,
        "source_type": SourceType.UPLOAD,
        "language": "en",
        "duration_seconds": 61.5,
        "word_count": 120,
        "error_message": None,
        "callback_url": "https://hooks.example.com/vv?token=abc",
        "callback_secret": SECRET,
    }
    values.update(overrides)
    return values


def verify(secret, headers, body):
    """What a receiver does: recompute the Standard Webhooks signature."""

    key = base64.b64decode(secret.removeprefix("whsec_"))
    signed = f"{headers['webhook-id']}.{headers['webhook-timestamp']}.".encode() + body
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest())
    return headers["webhook-signature"] == "v1," + expected.decode()


class Receiver:
    """MockTransport handler answering with a queue of statuses or exceptions."""

    def __init__(self, *answers):
        self.answers = list(answers) or [204]
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, headers={"Location": "https://elsewhere.test/"})


class Resolver:
    def __init__(self, *answers):
        self.answers = list(answers) or [[PUBLIC_IP]]
        self.calls = []

    async def __call__(self, host, port):
        self.calls.append((host, port))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def dispatcher(receiver, resolver=None, sleeps=None):
    async def sleep(seconds):
        if sleeps is not None:
            sleeps.append(seconds)

    return CallbackDispatcher(
        transport=httpx.MockTransport(receiver),
        resolver=resolver or Resolver(),
        sleep=sleep,
        clock=lambda: 1_700_000_000,
    )


class SigningTests(TestCase):
    def test_matches_the_standard_webhooks_example(self):
        # Published example of the spec, verified by every Standard Webhooks library
        self.assertEqual(
            sign(
                "whsec_MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw",
                "msg_p5jXN8AQM9LWM0D4loKWxJek",
                "1614265330",
                b'{"test": 2432232314}',
            ),
            "v1,g0hM9SsE+OTPJTGt/tmIKtSyZlE3uFJELVlNIOLJ1OE=",
        )

    def test_prefix_is_optional(self):
        bare = SECRET.removeprefix("whsec_")
        self.assertEqual(sign(SECRET, "m", "1", b"{}"), sign(bare, "m", "1", b"{}"))


class AddressTests(TestCase):
    def test_only_public_addresses_pass(self):
        blocked = [
            "127.0.0.1",
            "10.1.2.3",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.169.254",  # cloud metadata
            "100.64.0.1",  # carrier-grade NAT
            "0.0.0.0",
            "224.0.0.1",
            "::1",
            "fc00::1",
            "fe80::1",
            "::ffff:10.0.0.1",
            "ff02::1",
        ]
        for address in blocked:
            with self.subTest(address=address):
                self.assertFalse(is_public_address(ipaddress.ip_address(address)))
        for address in ("93.184.216.34", "2606:4700::1111", "::ffff:8.8.8.8"):
            with self.subTest(address=address):
                self.assertTrue(is_public_address(ipaddress.ip_address(address)))


class EventTests(TestCase):
    def test_ready_event(self):
        event = build_event(entry())
        self.assertEqual(event["type"], "entry.ready")
        self.assertTrue(event["timestamp"].endswith("Z"))
        self.assertEqual(
            event["data"],
            {
                "id": str(ENTRY_ID),
                "title": "Weekly sync",
                "status": "READY",
                "source_type": "upload",
                "language": "en",
                "duration_seconds": 61.5,
                "word_count": 120,
                "error_message": None,
            },
        )

    def test_error_event_carries_the_message_and_no_secret(self):
        event = build_event(
            entry(status=EntryStatus.ERROR, error_message="Download failed"),
        )
        self.assertEqual(event["type"], "entry.error")
        self.assertEqual(event["data"]["status"], "ERROR")
        self.assertEqual(event["data"]["error_message"], "Download failed")
        self.assertNotIn(SECRET, json.dumps(event))
        self.assertNotIn("callback_url", event["data"])


class DeliveryTests(IsolatedAsyncioTestCase):
    async def test_signed_request_goes_to_the_checked_address(self):
        receiver, resolver = Receiver(200), Resolver()
        event = build_event(entry())

        self.assertTrue(
            await dispatcher(receiver, resolver).deliver(
                entry()["callback_url"],
                SECRET,
                event,
                ENTRY_ID,
            ),
        )

        self.assertEqual(resolver.calls, [("hooks.example.com", 443)])
        (request,) = receiver.requests
        self.assertEqual(request.method, "POST")
        self.assertEqual(str(request.url), "https://93.184.216.34/vv?token=abc")
        self.assertEqual(request.headers["host"], "hooks.example.com")
        self.assertEqual(request.extensions["sni_hostname"], "hooks.example.com")
        self.assertEqual(request.headers["content-type"], "application/json")
        self.assertEqual(request.headers["webhook-timestamp"], "1700000000")
        self.assertTrue(request.headers["webhook-id"].startswith("msg_"))
        self.assertTrue(verify(SECRET, request.headers, request.content))
        self.assertEqual(json.loads(request.content), event)

    async def test_plain_http_keeps_host_and_port(self):
        receiver = Receiver(204)
        await dispatcher(receiver).deliver(
            "http://hooks.example.com:8080/in",
            None,
            {},
            ENTRY_ID,
        )
        (request,) = receiver.requests
        self.assertEqual(str(request.url), "http://93.184.216.34:8080/in")
        self.assertEqual(request.headers["host"], "hooks.example.com:8080")
        self.assertNotIn("sni_hostname", request.extensions)
        self.assertNotIn("webhook-signature", request.headers)

    async def test_private_addresses_are_refused(self):
        for url, answers in (
            ("https://internal.example.com/hook", [ipaddress.ip_address("10.0.0.5")]),
            # one bad address in the answer is enough
            (
                "https://mixed.example.com/hook",
                [PUBLIC_IP, ipaddress.ip_address("127.0.0.1")],
            ),
            ("http://169.254.169.254/latest/meta-data", None),
            ("http://[::1]:8000/hook", None),
        ):
            with self.subTest(url=url):
                receiver, sleeps = Receiver(200), []
                resolver = Resolver(answers or [PUBLIC_IP])
                delivered = await dispatcher(receiver, resolver, sleeps).deliver(
                    url,
                    SECRET,
                    {},
                    ENTRY_ID,
                )
                self.assertFalse(delivered)
                self.assertEqual(receiver.requests, [])
                self.assertEqual(sleeps, [], "a refused callback is not retried")

    async def test_private_addresses_can_be_allowed(self):
        receiver, resolver = Receiver(200), Resolver()
        with patch.object(settings, "callback_allow_private_networks", True):
            delivered = await dispatcher(receiver, resolver).deliver(
                "http://receiver:9000/hook",
                None,
                {},
                ENTRY_ID,
            )
        self.assertTrue(delivered)
        self.assertEqual(resolver.calls, [])
        self.assertEqual(str(receiver.requests[0].url), "http://receiver:9000/hook")

    async def test_next_checked_address_is_tried_when_one_is_unreachable(self):
        ipv6 = ipaddress.ip_address("2606:2800:220:1:248:1893:25c8:1946")
        receiver, sleeps = Receiver(httpx.ConnectError("unreachable"), 204), []
        delivered = await dispatcher(
            receiver,
            Resolver([ipv6, PUBLIC_IP]),
            sleeps,
        ).deliver("https://hooks.example.com/vv", SECRET, {}, ENTRY_ID)

        self.assertTrue(delivered)
        self.assertEqual(sleeps, [], "both addresses belong to the first attempt")
        first, second = receiver.requests
        self.assertEqual(str(first.url), f"https://[{ipv6}]/vv")
        self.assertEqual(str(second.url), "https://93.184.216.34/vv")
        for request in (first, second):
            self.assertEqual(request.headers["host"], "hooks.example.com")
            self.assertEqual(request.extensions["sni_hostname"], "hooks.example.com")
        self.assertEqual(
            first.headers["webhook-signature"],
            second.headers["webhook-signature"],
        )

    async def test_only_connection_failures_move_to_the_next_address(self):
        other = ipaddress.ip_address("93.184.216.35")
        for failure, requests in (
            # every address unreachable: one attempt is all of them
            (httpx.ConnectError("unreachable"), 2),
            # the request may have arrived: never send it again elsewhere
            (httpx.ReadTimeout("slow"), 1),
        ):
            with self.subTest(failure=type(failure).__name__):
                receiver, sleeps = Receiver(failure), []
                delivered = await dispatcher(
                    receiver,
                    Resolver([PUBLIC_IP, other]),
                    sleeps,
                ).deliver("https://hooks.example.com/vv", None, {}, ENTRY_ID)
                self.assertFalse(delivered)
                self.assertEqual(len(sleeps), 3)
                self.assertEqual(len(receiver.requests), 4 * requests)

    async def test_proxy_settings_apply_only_without_the_address_check(self):
        clients = []
        real_client = httpx.AsyncClient

        def client(**kwargs):
            clients.append(kwargs["trust_env"])
            return real_client(**kwargs)

        for allowed in (False, True):
            with (
                self.subTest(allowed=allowed),
                patch.object(settings, "callback_allow_private_networks", allowed),
                patch("app.services.callback_service.httpx.AsyncClient", client),
            ):
                await dispatcher(Receiver(200)).deliver(
                    "https://hooks.example.com/vv",
                    None,
                    {},
                    ENTRY_ID,
                )
        # Checked (pinned) requests never go through HTTP(S)_PROXY.
        self.assertEqual(clients, [False, True])

    async def test_public_ip_literal_is_used_as_is(self):
        receiver, resolver = Receiver(200), Resolver()
        await dispatcher(receiver, resolver).deliver(
            "https://93.184.216.34/hook",
            None,
            {},
            ENTRY_ID,
        )
        self.assertEqual(resolver.calls, [])
        self.assertEqual(receiver.requests[0].headers["host"], "93.184.216.34")
        self.assertNotIn("sni_hostname", receiver.requests[0].extensions)

    async def test_retries_server_errors_with_the_same_message_id(self):
        receiver, sleeps = Receiver(503, 429, 200), []
        delivered = await dispatcher(receiver, sleeps=sleeps).deliver(
            "https://hooks.example.com/",
            SECRET,
            {"type": "entry.ready"},
            ENTRY_ID,
        )
        self.assertTrue(delivered)
        self.assertEqual(sleeps, [10, 60])
        self.assertEqual(len({r.headers["webhook-id"] for r in receiver.requests}), 1)
        for request in receiver.requests:
            self.assertTrue(verify(SECRET, request.headers, request.content))

    async def test_gives_up_after_four_attempts(self):
        receiver, sleeps = Receiver(httpx.ConnectError("refused")), []
        delivered = await dispatcher(receiver, sleeps=sleeps).deliver(
            "https://hooks.example.com/",
            None,
            {},
            ENTRY_ID,
        )
        self.assertFalse(delivered)
        self.assertEqual(len(receiver.requests), 4)
        self.assertEqual(sleeps, [10, 60, 300])

    async def test_dns_failures_are_retried(self):
        receiver = Receiver(200)
        resolver = Resolver(socket.gaierror("temporary failure"), [PUBLIC_IP])
        self.assertTrue(
            await dispatcher(receiver, resolver).deliver(
                "https://hooks.example.com/",
                None,
                {},
                ENTRY_ID,
            ),
        )
        self.assertEqual(len(resolver.calls), 2)

    async def test_client_errors_and_redirects_are_final(self):
        for status in (400, 401, 404, 302):
            with self.subTest(status=status):
                receiver, sleeps = Receiver(status, 200), []
                delivered = await dispatcher(receiver, sleeps=sleeps).deliver(
                    "https://hooks.example.com/",
                    None,
                    {},
                    ENTRY_ID,
                )
                self.assertFalse(delivered)
                self.assertEqual(len(receiver.requests), 1)
                self.assertEqual(sleeps, [])

    async def test_unusable_urls_are_refused(self):
        for url in ("ftp://hooks.example.com/", "https:///nohost", "not a url"):
            with self.subTest(url=url):
                receiver = Receiver(200)
                self.assertFalse(
                    await dispatcher(receiver).deliver(url, None, {}, ENTRY_ID),
                )
                self.assertEqual(receiver.requests, [])

    async def test_entry_finished_runs_in_the_background(self):
        receiver = Receiver(200)
        callbacks = dispatcher(receiver)

        callbacks.entry_finished(entry(callback_url=None))
        callbacks.entry_finished(entry())
        await callbacks.close()

        (request,) = receiver.requests
        self.assertEqual(json.loads(request.content)["data"]["id"], str(ENTRY_ID))

    async def test_close_drops_callbacks_still_waiting(self):
        receiver = Receiver(503)
        callbacks = CallbackDispatcher(
            transport=httpx.MockTransport(receiver),
            resolver=Resolver(),
            sleep=asyncio.sleep,
            delays=(3600,),
        )
        callbacks.entry_finished(entry())
        (task,) = callbacks._tasks
        await asyncio.sleep(0.05)
        await callbacks.close(timeout=0.05)
        self.assertEqual(len(receiver.requests), 1)
        self.assertTrue(task.cancelled())


class EntryServiceCallbackTests(IsolatedAsyncioTestCase):
    def service(self, row):
        result = MagicMock()
        result.first.return_value = row
        db = MagicMock()
        db.execute = AsyncMock(return_value=result)
        db.commit = AsyncMock()
        db.rollback = AsyncMock()
        callbacks = MagicMock()
        return EntryService(db, callbacks), db, callbacks

    def row(self, **overrides):
        values = entry(**overrides)
        return SimpleNamespace(**values, _mapping=values)

    async def test_ready_starts_the_callback(self):
        service, db, callbacks = self.service(self.row())
        self.assertTrue(await service.update_entry_transcript(ENTRY_ID, "Hello"))
        callbacks.entry_finished.assert_called_once_with(entry())
        self.assertEqual(db.execute.await_count, 2)

    async def test_error_starts_the_callback(self):
        row = self.row(status=EntryStatus.ERROR, error_message="bad file")
        service, _, callbacks = self.service(row)
        await service.update_entry_status(ENTRY_ID, EntryStatus.ERROR, "bad file")
        callbacks.entry_finished.assert_called_once()

    async def test_other_statuses_do_not_look_for_a_callback(self):
        service, db, callbacks = self.service(self.row())
        for status in (EntryStatus.NEW, EntryStatus.IN_PROGRESS):
            await service.update_entry_status(ENTRY_ID, status)
        self.assertEqual(db.execute.await_count, 2)  # the two updates only
        callbacks.entry_finished.assert_not_called()

    async def test_entries_without_callback_are_skipped(self):
        service, _, callbacks = self.service(self.row(callback_url=None))
        await service.update_entry_transcript(ENTRY_ID, "Hello")
        callbacks.entry_finished.assert_not_called()

    async def test_a_failing_lookup_does_not_fail_the_update(self):
        service, db, callbacks = self.service(self.row())
        db.execute.side_effect = [MagicMock(), RuntimeError("connection lost")]
        self.assertTrue(await service.update_entry_transcript(ENTRY_ID, "Hello"))
        callbacks.entry_finished.assert_not_called()
        db.rollback.assert_awaited_once()
