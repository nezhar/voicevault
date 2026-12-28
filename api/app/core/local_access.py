"""Keeps websites out of an installation without a login (AUTH_MODE=none).

Such an API answers whoever can reach it, and every page open in a browser on the
same machine or network can: by sending requests across origins, or by pointing a
domain of its own at the API's address (DNS rebinding), which even lets it read the
answers. So a request must address the API by a name an attacker cannot own, and
may only come from the web app itself.

The other modes need no such check: another website has neither the token nor, with
SameSite cookies, the session.
"""

import ipaddress
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.core.config import AuthMode, settings
from app.services.pat_service import PAT_MARKER


def _hostname(value: str) -> str | None:
    """Host without the port: `ui:3000` and `[::1]:3000` give `ui` and `::1`."""

    try:
        return urlsplit(value if "://" in value else f"//{value}").hostname
    except ValueError:
        return None


def _known_hosts() -> set[str]:
    addresses = [*settings.cors_origins_list, settings.public_base_url or ""]
    return {host for host in map(_hostname, addresses) if host}


# Top-level names nobody can register a domain under
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def _is_local(host: str) -> bool:
    """Addresses, single names such as `localhost` or `nas`, and private suffixes."""

    if "." not in host or host.endswith(_PRIVATE_SUFFIXES):
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def refusal(headers: Headers) -> str | None:
    """Why the request is refused, or None."""

    if headers.get("authorization", "").startswith(f"Bearer {PAT_MARKER}"):
        return None  # a personal access token is checked in every mode
    host = _hostname(headers.get("host", ""))
    if host is None or not (_is_local(host) or host in _known_hosts()):
        return (
            f"Without a login (AUTH_MODE=none) VoiceVault does not answer as {host}. "
            "Set PUBLIC_BASE_URL to its address, or better, set ACCESS_TOKEN."
        )
    origin = headers.get("origin")
    if origin is not None and origin not in settings.cors_origins_list:
        # Host names only: a proxy in front may drop the port from Host
        if _hostname(origin) != host:
            return "Requests from other websites need a login (AUTH_MODE)."
    return None


class LocalAccessMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and settings.effective_auth_mode == AuthMode.NONE:
            detail = refusal(Headers(scope=scope))
            if detail is not None:
                response = JSONResponse({"detail": detail}, status_code=403)
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
