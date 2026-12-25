"""Calls the callback URL a client attached to an entry, once processing ends.

EntryService hands over an entry when it becomes READY (ASR worker) or ERROR
(either worker). Delivery runs in the background with a few retries, so a slow
or unreachable receiver never holds up processing, and a failed callback never
changes the entry. Retries are kept in memory: a worker restart drops them.

Requests follow Standard Webhooks (https://www.standardwebhooks.com): every
attempt carries webhook-id (the same for all attempts of one event) and
webhook-timestamp, plus webhook-signature when the entry has a callback secret.
Redirects are not followed and the response body is never read.

Unless CALLBACK_ALLOW_PRIVATE_NETWORKS is set, every address the host resolves
to must be public, and the request goes to the address that was checked (with
the original Host header and TLS name), so a second DNS answer cannot send it
somewhere else.
"""

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import json
import socket
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from typing import Any

import httpx
from loguru import logger

from app.core.config import settings

# Seconds to wait before the second, third and fourth attempt
RETRY_DELAYS = (10, 60, 300)
TIMEOUT_SECONDS = 10
# Statuses worth another attempt, besides every 5xx
RETRY_STATUSES = {408, 425, 429}
SECRET_PREFIX = "whsec_"
USER_AGENT = "VoiceVault-Callback"

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[IPAddress]]]


class CallbackRefused(Exception):
    """The callback must not be sent at all; another attempt would not help."""


def sign(secret: str, message_id: str, timestamp: str, body: bytes) -> str:
    """webhook-signature value: v1, HMAC-SHA256 of id.timestamp.body, base64."""

    key = base64.b64decode(secret.removeprefix(SECRET_PREFIX))
    signed = f"{message_id}.{timestamp}.".encode() + body
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def is_public_address(address: IPAddress) -> bool:
    if address.version == 6 and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


async def resolve_host(host: str, port: int) -> list[IPAddress]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(ipaddress.ip_address(info[4][0]) for info in infos))


def _value(field: Any) -> Any:
    return getattr(field, "value", field)


def build_event(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The callback body: no transcript, the receiver fetches what it needs."""

    status = _value(entry["status"])
    return {
        "type": f"entry.{status.lower()}",
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "data": {
            "id": str(entry["id"]),
            "title": entry.get("title"),
            "status": status,
            "source_type": _value(entry.get("source_type")),
            "language": entry.get("language"),
            "duration_seconds": entry.get("duration_seconds"),
            "word_count": entry.get("word_count"),
            "error_message": entry.get("error_message"),
        },
    }


class CallbackDispatcher:
    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Resolver = resolve_host,
        delays: tuple[float, ...] = RETRY_DELAYS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.time,
    ):
        self._transport = transport
        self._resolver = resolver
        self._delays = delays
        self._sleep = sleep
        self._clock = clock
        self._tasks: set[asyncio.Task] = set()

    def entry_finished(self, entry: Mapping[str, Any]) -> None:
        """Start delivering the entry's callback in the background, if it has one."""

        url = entry.get("callback_url")
        if not url:
            return
        task = asyncio.get_running_loop().create_task(
            self.deliver(
                url,
                entry.get("callback_secret"),
                build_event(entry),
                entry["id"],
            ),
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def close(self, timeout: float = 5) -> None:
        """Give callbacks in flight a moment to finish, then drop the rest."""

        if not self._tasks:
            return
        _, pending = await asyncio.wait(set(self._tasks), timeout=timeout)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        if pending:
            logger.warning(
                "Stopping with {} callback(s) not delivered",
                len(pending),
            )

    async def deliver(
        self,
        url: str,
        secret: str | None,
        event: dict[str, Any],
        entry_id: Any,
    ) -> bool:
        """Send one event, retrying network errors, timeouts, 5xx and 408/425/429."""

        try:
            return await self._deliver(url, secret, event, entry_id)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Callback for entry {} failed: {!r}", entry_id, exc)
            return False

    async def _deliver(self, url, secret, event, entry_id) -> bool:
        body = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode()
        message_id = f"msg_{uuid.uuid4().hex}"
        attempts = len(self._delays) + 1
        for attempt in range(1, attempts + 1):
            if attempt > 1:
                await self._sleep(self._delays[attempt - 2])
            try:
                status = await self._post(url, secret, message_id, body)
            except CallbackRefused as exc:
                logger.warning("Callback for entry {} not sent: {}", entry_id, exc)
                return False
            except (httpx.HTTPError, OSError) as exc:
                problem = f"{type(exc).__name__}: {exc}".rstrip(": ")
            else:
                if 200 <= status < 300:
                    logger.info(
                        "Callback for entry {} delivered ({}, attempt {})",
                        entry_id,
                        status,
                        attempt,
                    )
                    return True
                if 300 <= status < 400:
                    logger.warning(
                        "Callback for entry {} answered HTTP {}; redirects are "
                        "not followed",
                        entry_id,
                        status,
                    )
                    return False
                if status < 500 and status not in RETRY_STATUSES:
                    logger.warning(
                        "Callback for entry {} rejected with HTTP {}",
                        entry_id,
                        status,
                    )
                    return False
                problem = f"HTTP {status}"
            if attempt < attempts:
                logger.info(
                    "Callback for entry {} failed ({}); retrying in {}s",
                    entry_id,
                    problem,
                    self._delays[attempt - 1],
                )
        logger.warning(
            "Callback for entry {} failed after {} attempts: {}",
            entry_id,
            attempts,
            problem,
        )
        return False

    async def _post(
        self,
        url: str,
        secret: str | None,
        message_id: str,
        body: bytes,
    ) -> int:
        targets = await self._targets(url)
        timestamp = str(int(self._clock()))
        headers = {
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "webhook-id": message_id,
            "webhook-timestamp": timestamp,
        }
        if secret:
            headers["webhook-signature"] = sign(secret, message_id, timestamp, body)
        async with httpx.AsyncClient(
            transport=self._transport,
            timeout=TIMEOUT_SECONDS,
            follow_redirects=False,
            # A proxy (HTTP_PROXY/HTTPS_PROXY) would open its own connection to
            # an address this worker never checked, and for a pinned https URL
            # it would use the IP as the TLS name. Only bypass it when no check
            # applies.
            trust_env=settings.callback_allow_private_networks,
        ) as client:
            for position, (target, extra_headers, extensions) in enumerate(
                targets,
                start=1,
            ):
                try:
                    async with client.stream(
                        "POST",
                        target,
                        content=body,
                        headers={**headers, **extra_headers},
                        extensions=extensions,
                    ) as response:
                        return response.status_code
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    # Nothing reached the receiver, so the next checked address
                    # (e.g. IPv4 after an unreachable IPv6 one) is safe to try.
                    if position == len(targets):
                        raise

    async def _targets(
        self,
        raw_url: str,
    ) -> list[tuple[httpx.URL, dict[str, str], dict[str, Any]]]:
        """The URLs to try in order, with the Host header and TLS name each needs.

        One per checked address: pinning bypasses the HTTP client's own
        fallback across the addresses of a name.
        """

        try:
            url = httpx.URL(raw_url)
        except Exception:
            raise CallbackRefused("the callback URL is not valid") from None
        if url.scheme not in ("http", "https") or not url.raw_host:
            raise CallbackRefused("the callback URL must be an http or https URL")
        if settings.callback_allow_private_networks:
            return [(url, {}, {})]

        host = url.raw_host.decode("ascii")
        try:
            addresses = [ipaddress.ip_address(url.host)]
        except ValueError:
            port = url.port or (443 if url.scheme == "https" else 80)
            # gaierror is an OSError: the caller retries it like a network error
            addresses = await self._resolver(host, port)
            if not addresses:
                raise OSError(f"{host} did not resolve") from None
        for address in addresses:
            if not is_public_address(address):
                raise CallbackRefused(
                    f"{host} resolves to {address}, which is not a public address "
                    "(CALLBACK_ALLOW_PRIVATE_NETWORKS=true allows it)",
                )
        if str(addresses[0]) == url.host:
            return [(url, {}, {})]
        extensions = {"sni_hostname": host} if url.scheme == "https" else {}
        return [
            (
                url.copy_with(host=str(address)),
                {"Host": url.netloc.decode("ascii")},
                extensions,
            )
            for address in addresses
        ]


callbacks = CallbackDispatcher()
