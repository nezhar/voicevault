"""The optional callback a client can attach to a new entry.

The worker POSTs to callback_url once processing ends (READY or ERROR) and,
when callback_secret is set, signs the request in the Standard Webhooks format
(https://www.standardwebhooks.com). The secret therefore has that format too:
base64, optionally prefixed with whsec_, so receivers can verify with any
Standard Webhooks library. Neither value is ever returned by the API.
"""

import base64
import binascii
from urllib.parse import urlsplit

CALLBACK_URL_MAX_LENGTH = 2048
SECRET_PREFIX = "whsec_"
SECRET_MIN_BYTES = 24
SECRET_MAX_BYTES = 64

CALLBACK_URL_DESCRIPTION = (
    "http(s) URL that receives a POST once processing ends (READY or ERROR)"
)
CALLBACK_SECRET_DESCRIPTION = (
    "Signs the callback (Standard Webhooks): base64 of 24-64 random bytes, "
    "optionally prefixed with whsec_"
)


def normalize_callback_url(value: str | None) -> str | None:
    """The URL without surrounding spaces, None when blank; ValueError if invalid."""

    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > CALLBACK_URL_MAX_LENGTH:
        raise ValueError(
            f"callback_url is too long (maximum {CALLBACK_URL_MAX_LENGTH} characters)",
        )
    if any(char.isspace() or not char.isprintable() for char in value):
        raise ValueError("callback_url must not contain spaces or control characters")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("callback_url must be an absolute http or https URL")
    try:
        parts.port
    except ValueError:
        raise ValueError("callback_url has an invalid port") from None
    return value


def normalize_callback_secret(value: str | None) -> str | None:
    """The secret without surrounding spaces, None when blank; ValueError if invalid."""

    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    encoded = value.removeprefix(SECRET_PREFIX)
    try:
        key = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(
            "callback_secret must be base64, optionally prefixed with whsec_",
        ) from None
    if not SECRET_MIN_BYTES <= len(key) <= SECRET_MAX_BYTES:
        raise ValueError(
            f"callback_secret must decode to {SECRET_MIN_BYTES}-{SECRET_MAX_BYTES} "
            "bytes, e.g. the output of: openssl rand -base64 32",
        )
    return value


def normalize_callback(
    url: str | None,
    secret: str | None,
) -> tuple[str | None, str | None]:
    """Both values checked together: a secret without a URL is refused."""

    url = normalize_callback_url(url)
    secret = normalize_callback_secret(secret)
    if secret is not None and url is None:
        raise ValueError("callback_secret requires a callback_url")
    return url, secret
