from authlib.integrations.starlette_client import OAuth

from app.core.config import settings


class OIDCError(Exception):
    """OIDC flow failure with a stable, URL-safe error code."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


_oauth: OAuth | None = None


def get_oauth() -> OAuth:
    """Lazy singleton so the discovery URL is only fetched when first needed."""

    global _oauth
    if _oauth is None:
        _oauth = OAuth()
        _oauth.register(
            name="oidc",
            client_id=settings.oidc_client_id,
            client_secret=settings.oidc_client_secret,
            server_metadata_url=settings.oidc_discovery_url,
            client_kwargs={
                "scope": settings.oidc_scopes,
                "code_challenge_method": "S256",  # PKCE
            },
        )
    return _oauth


def redirect_uri() -> str:
    base = (settings.public_base_url or "").rstrip("/")
    return f"{base}/api/auth/oidc/callback"


def _display_name(claims: dict) -> str | None:
    """Compose from given/family name parts; the combined name claim is the
    fallback, so IdPs that emit only e.g. a domain login as `name` still get a
    human-readable display name from the parts."""

    parts = [
        claims.get(settings.oidc_claim_given_name),
        claims.get(settings.oidc_claim_family_name),
    ]
    composed = " ".join(
        str(part).strip() for part in parts if part and str(part).strip()
    )
    return composed or claims.get(settings.oidc_claim_name) or None


def extract_claims(claims: dict) -> dict:
    """Map raw ID-token claims to our identity fields via the configurable mapping."""

    subject = claims.get(settings.oidc_claim_subject)
    email = claims.get(settings.oidc_claim_email)
    issuer = claims.get("iss")

    missing = []
    if not issuer:
        missing.append("iss")
    if not subject:
        missing.append(settings.oidc_claim_subject)
    if not email:
        missing.append(settings.oidc_claim_email)
    if missing:
        raise OIDCError(
            "missing_claim",
            f"Required claim(s) missing from ID token: {', '.join(missing)}. "
            "Check the OIDC_CLAIM_* environment variables.",
        )

    if _email_unverified(claims) and not settings.oidc_allow_unverified_email:
        raise OIDCError(
            "email_not_verified",
            "The identity provider reports the email address as not verified. "
            "Verify it there, or set OIDC_ALLOW_UNVERIFIED_EMAIL=true when only "
            "administrators can set addresses.",
        )

    return {
        "issuer": issuer,
        "subject": str(subject),
        "email": str(email),
        "display_name": _display_name(claims),
        "groups": _groups(claims),
    }


def _email_unverified(claims: dict) -> bool:
    """True when the IdP says the address is not verified.

    Administrators (ADMIN_EMAILS), the initial owner and invitations to projects go
    by email, so an address its holder never proved must not sign in. Many IdPs do
    not send email_verified at all (ADFS, Entra ID); that is no statement either
    way. The claim is about `email` only, not about another claim used instead.
    """

    if settings.oidc_claim_email != "email":
        return False
    # Some IdPs send the string "false"
    return str(claims.get("email_verified")).strip().lower() == "false"


def _groups(claims: dict) -> list[str] | None:
    """The groups claim as a list; None when the IdP did not send it.

    IdPs send a list, a single string for one group, or (some ADFS setups) a
    comma-separated string."""

    value = claims.get(settings.oidc_claim_groups)
    if value is None:
        return None
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value)]
