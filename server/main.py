"""
FastAPI backend for BotGPT (Phase 1: Infrastructure & MVP).
Serves API routes and, in production, static client + SPA fallback.

Phase 2+ will use FastAPI BackgroundTasks (or Celery) for file parsing and embedding.
"""
from __future__ import annotations

# Load .env before any other server imports so get_settings() always sees DATABASE_URL
# (e.g. when _cors_config() runs at module load time)
from pathlib import Path
if True:
    _root = Path(__file__).resolve().parent.parent
    try:
        from dotenv import load_dotenv
        load_dotenv(_root / ".env", override=True)
        load_dotenv(Path.cwd() / ".env", override=True)
    except ImportError:
        pass

import asyncio
import hashlib
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response as StarletteResponse

from server.database import close_db, init_db
from server.middleware.logging_middleware import LoggingMiddleware
from server.middleware.rate_limit import RateLimitMiddleware
from server.metrics import get_metrics
from server.routes import (
    analytics, auth_routes, documents, health, projects, query,
    settings_routes, widget_public,
)
from server.routes import conversations, stream, billing, api_keys, handoffs, ai_assist, leads, webhooks as webhooks_routes, templates as templates_routes
from server.routes import slack as slack_routes
from server.routes import teams as teams_routes
from server.routes import contacts as contacts_routes
from server.routes import whatsapp as whatsapp_routes
from server.routes import custom_actions as custom_actions_routes
from server.routes import integrations_hub as integrations_hub_routes
from server.routes import suggestions as suggestions_routes
from server.routes import telegram as telegram_routes
from server.routes import discord as discord_routes
from server.routes import email_integration as email_routes
from server.routes.account import router as account_router
from server.routes import tools as tools_routes
from server.routes import secrets as secrets_routes
from server.routes import tool_executions as tool_executions_routes
from server.routes import guardrails as guardrails_routes
from server.routes import action_packs as action_packs_routes
from server.routes import customers as customers_routes
from server.routes import evals as evals_routes
from server.routes import egress_log as egress_log_routes
from server.routes import webhook_receiver as webhook_receiver_routes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startup: init DB pool and schema. Shutdown: close pool."""
    from server.config import get_settings

    # Force fresh .env load and clear cached settings so this process always sees DATABASE_URL
    # (avoids empty settings if get_settings() was ever called before .env was loaded)
    _env_path = Path(__file__).resolve().parent.parent / ".env"
    try:
        from dotenv import load_dotenv
        load_dotenv(_env_path, override=True)
    except ImportError:
        pass
    get_settings.cache_clear()

    s = get_settings()
    _db_url = (s.database_url or "").strip()
    _cwd_env = Path.cwd() / ".env"
    logger.info(
        ".env from project root: %s (exists=%s); cwd .env exists=%s",
        _env_path,
        _env_path.exists(),
        _cwd_env.exists(),
    )
    logger.info(
        "DATABASE_URL present: %s (length %d)",
        bool(_db_url),
        len(_db_url),
    )
    if _db_url:
        logger.info("DATABASE_URL is set (Neon/Postgres); connecting...")
    else:
        logger.warning("DATABASE_URL is empty. Set it in .env (project root) and restart.")

    # Wait for DB to be ready before accepting traffic so upload/list work immediately (no "still connecting" 503).
    # Neon cold start can take 15-30s; allow up to 90s then start without DB so server is at least reachable.
    INIT_DB_TIMEOUT = 90.0
    try:
        pool = await asyncio.wait_for(init_db(), timeout=INIT_DB_TIMEOUT)
        if pool is not None:
            logger.info("Database pool and schema ready.")
            uploads_dir = (getattr(s, "uploads_dir", "") or "uploads").strip() or "uploads"
            upload_root = _project_root() / uploads_dir
            logger.info("Uploads directory (check file permissions): %s", upload_root.resolve())
            from server.sync_worker import (
                recover_stuck_on_startup,
                start_recovery_loop,
                start_sync_loop,
            )
            from server.webhooks import start_delivery_worker
            await start_sync_loop(pool)
            await start_recovery_loop(pool)
            await start_delivery_worker(pool)
            # Re-queue any documents orphaned by a previous restart.
            await recover_stuck_on_startup(pool)
        else:
            logger.warning(
                "Database not initialized. Set DATABASE_URL in .env (project root) and restart."
            )
    except asyncio.TimeoutError:
        logger.error(
            "STARTUP_DB_TIMEOUT: init_db() did not complete within %.0fs",
            INIT_DB_TIMEOUT,
        )
        logger.warning(
            "Database init did not complete within %.0fs. Server starting without DB; /api/* will return 503.",
            INIT_DB_TIMEOUT,
        )
    except Exception as e:
        logger.exception("Database init failed: %s", e)
        logger.error("STARTUP_DB_FAILED: %s: %s", type(e).__name__, str(e))
        logger.warning("Running without database; set DATABASE_URL and restart.")
    # ── Validate OPENAI_API_KEY ───────────────────────────────────────────────
    openai_key = (s.openai_api_key or "").strip()
    if not openai_key:
        logger.error(
            "STARTUP_MISSING_CONFIG: OPENAI_API_KEY is not set. "
            "Add OPENAI_API_KEY to .env (project root) and restart. "
            "Embeddings and chat will not work until this is fixed."
        )
    else:
        try:
            from openai import AsyncOpenAI as _AsyncOpenAI
            _test_client = _AsyncOpenAI(api_key=openai_key)
            _models = await _test_client.models.list()
            logger.info("OpenAI API key validated (%d models available).", len(list(_models.data)))
        except Exception as _oe:
            logger.warning(
                "OpenAI API key validation failed: %s. "
                "Check that OPENAI_API_KEY is correct and has API access.",
                _oe,
            )

    # ── Validate Supabase config ──────────────────────────────────────────────
    supabase_jwt = (getattr(s, "supabase_jwt_secret", "") or "").strip()
    supabase_url = (os.getenv("VITE_SUPABASE_URL", "") or "").strip()
    if not supabase_jwt and not supabase_url:
        logger.warning(
            "STARTUP_MISSING_CONFIG: Neither SUPABASE_JWT_SECRET nor VITE_SUPABASE_URL is set. "
            "Authentication will not work. Add them to .env and restart."
        )
    else:
        logger.info(
            "Supabase config present (jwt_secret=%s, url=%s).",
            bool(supabase_jwt),
            bool(supabase_url),
        )

    # ── Validate storage backend ──────────────────────────────────────────────
    storage_backend = (getattr(s, "storage_backend", "") or "local").lower()
    if s.environment == "production" and storage_backend == "local":
        logger.warning(
            "STARTUP_CONFIG_WARNING: STORAGE_BACKEND=local in production. "
            "Uploaded files will be lost if the container restarts or is replaced. "
            "Set STORAGE_BACKEND=s3 and configure S3_BUCKET, AWS_ACCESS_KEY_ID, "
            "AWS_SECRET_ACCESS_KEY (or use Cloudflare R2 with S3_ENDPOINT_URL). "
            "See .env.example for the full S3 configuration."
        )

    try:
        yield
    finally:
        await close_db()
        logger.info("Database pool closed")


app = FastAPI(
    title="BotGPT API",
    description=(
        "AI-powered customer support chatbot platform built on RAG. "
        "Upload documents and get a ready-to-embed chatbot. "
        "\n\n**Quickstart:** Upload docs → embed → query with GPT-4o → copy the widget embed code."
        "\n\n**Auth:** All `/api/*` endpoints (except `/widget-public/*`) require a Supabase JWT "
        "in the `Authorization: Bearer <token>` header."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


def _get_correlation_id(request: Request | None) -> str:
    if request is None:
        return ""
    return getattr(request.state, "correlation_id", "") or ""


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """Return consistent JSON for HTTP exceptions; include correlation_id for support."""
    correlation_id = _get_correlation_id(request)
    body = {"detail": exc.detail, "status_code": exc.status_code}
    if correlation_id:
        body["request_id"] = correlation_id
    return JSONResponse(status_code=exc.status_code, content=body)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Production-safe 500: no stack trace; log full error server-side; return clean message."""
    import traceback
    correlation_id = _get_correlation_id(request)
    # Enrich Sentry scope with user and request context where available.
    # Auth dependencies that set request.state.user_id will be picked up here.
    try:
        import sentry_sdk
        user_id = getattr(request.state, "user_id", None)
        if user_id:
            sentry_sdk.set_user({"id": str(user_id)})
        if correlation_id:
            sentry_sdk.set_tag("request_id", correlation_id)
    except Exception:
        pass
    logger.exception(
        "unhandled_exception request_id=%s path=%s error=%s traceback=%s",
        correlation_id,
        getattr(request.scope, "path", ""),
        exc,
        traceback.format_exc(),
    )
    # User-friendly message only; never expose internals
    body = {
        "detail": "An unexpected error occurred. Please try again or contact support.",
        "status_code": 500,
    }
    if correlation_id:
        body["request_id"] = correlation_id
    return JSONResponse(status_code=500, content=body)

# CORS: dashboard (Vite) and widget on customer sites; set CORS_ORIGINS=* for any-origin widget
# In production, set CORS_ORIGINS to explicit comma-separated origins (e.g. https://app.example.com) for security.
def _cors_config():
    from server.config import get_settings
    s = get_settings()
    raw = (getattr(s, "cors_origins", "") or "").strip()
    if s.environment == "production" and (not raw or raw == "*"):
        logger.warning(
            "Production CORS: set CORS_ORIGINS to explicit origins (e.g. https://yourdomain.com). "
            "Currently allowing default dev origins only."
        )
    if raw == "*":
        return ["*"], False  # any origin for widget; credentials forbidden with *
    base = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5175",
        "http://127.0.0.1:5175",
        "http://localhost:5050",
        "http://127.0.0.1:5050",
    ]
    extra = [x.strip() for x in raw.split(",") if x.strip()]
    return base + extra, True

_origins, _credentials = _cors_config()

# ── HTTPS redirect middleware (production only) ───────────────────────────────
class HTTPSRedirectMiddleware(BaseHTTPMiddleware):
    """Redirect HTTP → HTTPS in production using X-Forwarded-Proto.

    The app runs behind a reverse proxy (Cloudflare, Railway, etc.) so the raw
    connection is always TLS-terminated at the proxy; the actual scheme is
    communicated via X-Forwarded-Proto.

    TRUSTED_PROXIES (comma-separated IPs): when set, only trust the header if
    the immediate connecting IP is in that list.  Leave empty to trust all
    proxies — the correct default for single-proxy setups.
    """

    async def dispatch(self, request: Request, call_next) -> StarletteResponse:
        from server.config import get_settings
        s = get_settings()
        if s.environment != "production":
            return await call_next(request)

        # If TRUSTED_PROXIES is set, only inspect the header for known proxy IPs.
        trusted_raw = (s.trusted_proxies or "").strip()
        if trusted_raw:
            trusted = frozenset(ip.strip() for ip in trusted_raw.split(",") if ip.strip())
            client_host = (request.client.host if request.client else "") or ""
            if client_host not in trusted:
                return await call_next(request)

        proto = request.headers.get("x-forwarded-proto", "").lower()
        if proto == "http":
            https_url = str(request.url).replace("http://", "https://", 1)
            return RedirectResponse(url=https_url, status_code=301)

        return await call_next(request)


# ── Security headers middleware ───────────────────────────────────────────────
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to every response.
    /widget-preview gets X-Frame-Options: SAMEORIGIN (must be embeddable in dashboard iframe).
    All other routes get DENY.
    """

    async def dispatch(self, request: Request, call_next) -> StarletteResponse:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        # HSTS: only in production — dev runs on plain HTTP.
        from server.config import get_settings
        if get_settings().environment == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        path = request.scope.get("path", "")
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if path == "/widget-preview" else "DENY"
        # Widget API paths are embedded on external sites; all other paths forbid framing.
        if path.startswith("/api/widget/") or path == "/widget-preview":
            csp_frame = "*"
        else:
            csp_frame = "'none'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; "
            "font-src 'self' https://fonts.gstatic.com; "
            "connect-src 'self' https://api.openai.com https://*.supabase.co https://*.stripe.com; "
            f"frame-ancestors {csp_frame}; "
            "base-uri 'self'; "
            "form-action 'self';"
        )
        return response


# Phase 7: rate limit /api/query and /api/chat (per-IP, 429 when exceeded)
def _rate_limit_rpm() -> int:
    from server.config import get_settings
    return getattr(get_settings(), "rate_limit_queries_per_minute", 60) or 60

app.add_middleware(
    RateLimitMiddleware,
    requests_per_minute=_rate_limit_rpm(),
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)

# F1: GZip compression (minimum 500 bytes — skips small responses)
from starlette.middleware.gzip import GZipMiddleware
app.add_middleware(GZipMiddleware, minimum_size=500)

# HTTP → HTTPS redirect (production only); sits inside SecurityHeaders so
# HSTS is also present on 301 redirect responses.
app.add_middleware(HTTPSRedirectMiddleware)

# Security headers on every response (including redirects from HTTPSRedirectMiddleware)
app.add_middleware(SecurityHeadersMiddleware)

# Phase 7: structured request logging + Prometheus metrics (outermost so all responses logged)
app.add_middleware(LoggingMiddleware)

# F6: Sentry error tracking (optional — only if SENTRY_DSN is set)
def _init_sentry():
    from server.config import get_settings
    s = get_settings()
    dsn = (getattr(s, "sentry_dsn", "") or "").strip()
    if not dsn:
        return
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration

        is_prod = s.environment == "production"
        sentry_sdk.init(
            dsn=dsn,
            integrations=[StarletteIntegration(), FastApiIntegration()],
            # Sample 10% of transactions in production; skip tracing overhead in dev.
            traces_sample_rate=0.1 if is_prod else 0.0,
            # Tag every event with the deployment environment.
            environment=s.environment,
            # Don't send raw PII (emails, IPs) — Sentry enriches from request headers.
            send_default_pii=False,
        )
        logger.info("Sentry initialized (environment=%s, tracing=%s)", s.environment, is_prod)
    except ImportError:
        logger.warning("sentry-sdk not installed; skipping Sentry init")

_init_sentry()


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


# ----- Phase 7: Prometheus /metrics -----

@app.get("/metrics")
def metrics():
    """Phase 7: Prometheus metrics (request count, latency). Scrape this endpoint for monitoring."""
    body, content_type = get_metrics()
    from fastapi.responses import Response
    return Response(content=body, media_type=content_type)

# ----- Routers -----

app.include_router(health.router)
app.include_router(auth_routes.router)
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(widget_public.router)
app.include_router(analytics.router)
app.include_router(settings_routes.router)
# Phase B
app.include_router(conversations.router)
app.include_router(stream.router)
# Phase C
app.include_router(billing.router)
# Phase D
app.include_router(api_keys.router)
# Phase 4
app.include_router(handoffs.router)
app.include_router(ai_assist.router)
app.include_router(leads.router)
app.include_router(webhooks_routes.router)
app.include_router(templates_routes.router)
app.include_router(templates_routes.projects_router)
# Phase 4: Channel integrations (Slack events endpoint has NO auth middleware)
app.include_router(slack_routes.router)
# Phase 5: Team management and audit log
app.include_router(teams_routes.router)
# Phase 6: Cross-channel contacts + WhatsApp (webhook has no auth middleware)
app.include_router(contacts_routes.router)
app.include_router(whatsapp_routes.router)
# Phase 7: Custom actions + pre-built integrations hub
app.include_router(custom_actions_routes.router)
app.include_router(integrations_hub_routes.router)
# Phase 8: Knowledge suggestions
app.include_router(suggestions_routes.router)
# New integrations: Telegram, Discord, Email
app.include_router(telegram_routes.router)
app.include_router(discord_routes.router)
app.include_router(email_routes.router)
app.include_router(account_router)
# Agentic tools + secrets (Phase Agentic)
app.include_router(tools_routes.router)
app.include_router(secrets_routes.router)
app.include_router(tool_executions_routes.router)
app.include_router(guardrails_routes.router)
app.include_router(action_packs_routes.router)
app.include_router(customers_routes.router)
app.include_router(evals_routes.router)
app.include_router(egress_log_routes.router)
app.include_router(webhook_receiver_routes.router)


# ----- Phase 5: Widget (embed script + preview page) -----

_widget_js_path = _project_root() / "server" / "static" / "widget.js"
_widget_etag: str = ""


def _get_widget_etag() -> str:
    """Return a SHA-256 ETag for widget.js, computed once and cached."""
    global _widget_etag
    if not _widget_etag and _widget_js_path.exists():
        digest = hashlib.sha256(_widget_js_path.read_bytes()).hexdigest()
        _widget_etag = f'"{digest[:32]}"'
    return _widget_etag


def _widget_response(request: Request, max_age: int):
    """Shared handler: returns 304 on ETag match, otherwise FileResponse."""
    if not _widget_js_path.exists():
        return JSONResponse({"error": "Widget not found"}, status_code=404)
    etag = _get_widget_etag()
    if request.headers.get("if-none-match") == etag:
        return StarletteResponse(status_code=304)
    return FileResponse(
        str(_widget_js_path),
        media_type="application/javascript",
        headers={
            "Cache-Control": f"public, max-age={max_age}",
            "ETag": etag,
        },
    )


@app.get("/widget.js")
def serve_widget_js(request: Request):
    """Serve the latest widget — short cache so updates propagate within 5 minutes."""
    return _widget_response(request, max_age=300)


@app.get("/widget.v1.js")
def serve_widget_v1_js(request: Request):
    """Pinned widget route for embed snippets — longer cache, stable URL."""
    return _widget_response(request, max_age=3600)


@app.get("/widget-preview")
def widget_preview(project_id: str = ""):
    """Phase 5: Test Chat — minimal HTML that loads the widget (for dashboard iframe)."""
    import html as _html
    from fastapi.responses import HTMLResponse
    pid = (project_id or "").strip()
    if not pid:
        return HTMLResponse(
            "<html><body><p style='font-family:system-ui;padding:20px;color:#991b1b'>"
            "Missing project_id. Open the Embed page in your dashboard to get the correct preview link."
            "</p></body></html>",
            status_code=400,
        )
    # Escape to prevent XSS via crafted project_id query parameter
    escaped_pid = _html.escape(pid, quote=True)
    # Use request base URL in production; for same-origin iframe, script and API share origin
    html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Chat Preview</title></head>
<body>
<script src="/widget.js" data-project-id="{escaped_pid}" data-api-base=""></script>
</body></html>"""
    return HTMLResponse(html)


# ----- Dashboard: serve SPA only in production -----
# In development, the backend port is API-only; use the frontend dev server (e.g. port 5173) for the UI.

def _should_serve_spa() -> bool:
    """Serve built SPA from backend only in production (or when SERVE_STATIC=1 in production)."""
    from server.config import get_settings
    s = get_settings()
    if s.environment != "production":
        return False
    return os.getenv("SERVE_STATIC", "1") != "0"

_dist_public = _project_root() / "dist" / "public"
_serve_spa = _should_serve_spa() and _dist_public.exists()

if _serve_spa:
    _assets_dir = _dist_public / "assets"
    if _assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="assets")


@app.get("/")
def index_html():
    """In development: API-only message. In production: serve SPA index."""
    if not _serve_spa:
        return JSONResponse(
            {
                "message": "BotGPT API",
                "docs": "/docs",
                "health": "/health",
                "frontend": "In development, use the frontend at http://localhost:5173",
            },
            status_code=200,
        )
    index = _dist_public / "index.html"
    if not index.exists():
        return JSONResponse(
            {"error": "Client not built", "hint": "Run npm run build"},
            status_code=503,
        )
    return FileResponse(str(index), media_type="text/html")


if _serve_spa:
    @app.get("/dashboard")
    def dashboard_redirect():
        """Serve dashboard app: redirect to SPA root."""
        return RedirectResponse(url="/", status_code=302)

    @app.get("/{full_path:path}")
    def spa_fallback(full_path: str):
        """SPA fallback: unknown paths serve index.html for client-side routing."""
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = _dist_public / full_path
        if candidate.is_file():
            return FileResponse(str(candidate))
        index = _dist_public / "index.html"
        if index.exists():
            return FileResponse(str(index), media_type="text/html")
        return JSONResponse(
            {"error": "Client not built", "hint": "Run npm run build"},
            status_code=503,
        )


if __name__ == "__main__":
    import uvicorn
    from server.config import get_settings
    s = get_settings()
    uvicorn.run(
        "server.main:app",
        host=s.host,
        port=s.port,
        reload=(s.environment == "development"),
    )
