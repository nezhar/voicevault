import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

import app.models
from app.api.routes import (
    admin,
    auth,
    entries,
    groups,
    models,
    oauth,
    projects,
    prompt_templates,
    system_prompts,
    uploads,
)
from app.core.config import (
    AuthMode,
    settings,
    validate_auth_settings,
    validate_llm_settings,
)
from app.db.database import SessionLocal, engine
from app.scripts.backfill_entry_metrics import run_on_startup
from app.core.local_access import LocalAccessMiddleware
from app.services import summary_on_ready
from app.services.oauth_service import OAuthService
from app.services.permission_service import PermissionService
from app.services.prompt_template_service import PromptTemplateService
from app.services.system_prompt_service import SystemPromptService
from app.services.user_service import UserService


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Handle startup and shutdown events"""
    # Startup
    try:
        from app.db.database import Base, ensure_auth_schema, ensure_entry_schema

        Base.metadata.create_all(bind=engine)
        ensure_entry_schema()
        ensure_auth_schema()
        db = SessionLocal()
        try:
            PromptTemplateService(db).seed_defaults_if_empty()
            SystemPromptService(db).seed_defaults()
            permissions = PermissionService(db)
            permissions.seed_defaults()
            permissions.convert_legacy_tokens()
            OAuthService(db).prune_stale_clients()

            validate_auth_settings()
            validate_llm_settings()
            if settings.effective_auth_mode == AuthMode.NONE:
                print(
                    "⚠️  No login is set up (AUTH_MODE=none): everybody who can reach "
                    "this API can read, change and delete every entry. Set "
                    "ACCESS_TOKEN or AUTH_MODE=oidc unless this is for development.",
                )
            if settings.effective_auth_mode in (AuthMode.NONE, AuthMode.TOKEN):
                user_service = UserService(db)
                system_user = user_service.get_or_create_system_user()
                user_service.assign_orphan_entries(system_user)
            elif not settings.initial_owner_email:
                print(
                    "⚠️  AUTH_MODE=oidc without INITIAL_OWNER_EMAIL: "
                    "pre-existing entries stay invisible until it is set",
                )
        finally:
            db.close()
        print("✅ Database tables created/verified")
    except Exception as e:
        print(f"❌ Database migration failed: {e!s}")
        raise

    # Off the event loop and un-awaited: the backfill is blocking and does one
    # S3 HEAD per entry, so awaiting it here would hold the app - and its
    # healthcheck - closed for as long as the table is large.
    backfill_task = None
    if settings.backfill_metrics_on_startup:
        backfill_task = asyncio.create_task(asyncio.to_thread(run_on_startup))
    summary_task = None
    if settings.summary_on_ready:
        summary_task = asyncio.create_task(summary_on_ready.run())

    if settings.mcp_enabled:
        async with app.state.mcp_server.session_manager.run():
            yield
    else:
        yield

    # Shutdown. The worker thread cannot be cancelled, so only stop waiting on
    # it; run_on_startup swallows its own errors and commits per batch, so an
    # abandoned pass loses at most the batch in flight and resumes next start.
    if backfill_task is not None and not backfill_task.done():
        print("🔄 Startup metrics backfill still running, leaving it behind")
        backfill_task.cancel()
    if summary_task is not None:
        summary_task.cancel()
    print("🔄 API shutting down")


app = FastAPI(
    title="VoiceVault API",
    description="Enterprise voice intelligence platform",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Lets a cross-origin UI read the server-chosen download filename.
    expose_headers=["Content-Disposition"],
)
# Added last, so it sees every request first
app.add_middleware(LocalAccessMiddleware)

if settings.effective_auth_mode == AuthMode.OIDC:
    # Only used to hold state/code_verifier during the OIDC handshake
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        same_site="lax",
        https_only=settings.session_cookie_secure,
    )

# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["authentication"])
# Upload links: /api/entries/upload-sessions (PAT-scoped like entries) and
# /api/uploads (link token only). Before entries so its paths can't be shadowed.
app.include_router(uploads.router, prefix="/api", tags=["uploads"])
app.include_router(entries.router, prefix="/api/entries", tags=["entries"])
app.include_router(
    prompt_templates.router,
    prefix="/api/prompt-templates",
    tags=["prompt-templates"],
)
app.include_router(
    system_prompts.router,
    prefix="/api/system-prompts",
    tags=["system-prompts"],
)
app.include_router(projects.router, prefix="/api/projects", tags=["projects"])
app.include_router(admin.router, prefix="/api/admin", tags=["admin"])
app.include_router(groups.admin_router, prefix="/api/admin", tags=["admin"])
app.include_router(groups.router, prefix="/api/groups", tags=["groups"])
app.include_router(oauth.router, prefix="/api/oauth", tags=["oauth"])
app.include_router(
    groups.catalog_router,
    prefix="/api/capabilities",
    tags=["capabilities"],
)
app.include_router(models.router, prefix="/api/models", tags=["models"])


@app.get("/")
async def root():
    return {"message": "VoiceVault API", "version": "1.0.0"}


@app.get("/health")
async def health_check():
    return {"status": "healthy"}


if settings.mcp_enabled:
    from app.mcp.server import install_mcp

    install_mcp(app, settings)
