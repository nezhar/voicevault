"""Bounds what a request can make the API buffer.

FastAPI reads and parses a body before any dependency runs, so without these a
caller who is not signed in could fill memory (JSON) or disk (multipart).

- `BodyLimitMiddleware` caps every body: uploads at MAX_UPLOAD_SIZE plus room for
  the form, everything else at MAX_REQUEST_BODY.
- `AuthenticateFirstRoute` checks the credentials of a route before its body is read.
"""

import re

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from app.core.auth import get_current_user, security
from app.core.config import settings
from app.db.database import get_db

# The largest JSON bodies are pasted transcripts, about 1 MB for 15 hours of
# speech. ui/nginx.conf.template and docs/nginx-proxy.conf use the same limit.
MAX_REQUEST_BODY = 10 * 1024 * 1024
MULTIPART_ROOM = 1024 * 1024
_UPLOAD_PATHS = re.compile(r"/api/(?:entries/upload|uploads/[^/]+)")


def body_limit(path: str) -> int:
    if _UPLOAD_PATHS.fullmatch(path):
        return settings.max_upload_size + MULTIPART_ROOM
    return MAX_REQUEST_BODY


class BodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        limit = body_limit(scope["path"])
        detail = f"Request body too large. Maximum size is {limit} bytes."
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            response = JSONResponse({"detail": detail}, status_code=413)
            await response(scope, receive, send)
            return

        received = 0

        async def counted():
            # Chunked requests declare no length
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                raise HTTPException(status_code=413, detail=detail)
            return message

        await self.app(scope, counted, send)


class AuthenticateFirstRoute(APIRoute):
    """Answers 401/403 before the body is read; the route still declares
    get_current_user itself, which then runs again to provide the user."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def authenticated(request: Request):
            credentials = await security(request)
            provider = request.app.dependency_overrides.get(get_db, get_db)
            await run_in_threadpool(_authenticate, request, credentials, provider)
            return await handler(request)

        return authenticated


def _authenticate(request, credentials, provider) -> None:
    sessions = provider()
    try:
        get_current_user(request, credentials, next(sessions))
    finally:
        sessions.close()
