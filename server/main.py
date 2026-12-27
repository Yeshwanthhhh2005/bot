"""
FastAPI backend for BotPlexus (Phase 1: Infrastructure & MVP).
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
import hmac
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
from server.routes import embed_config as embed_config_routes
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
from server.routes import voice as voice_routes
from server.routes import phone as phone_routes
from server.routes import secrets as secrets_routes
from server.routes import tool_executions as tool_executions_routes
from server.routes import guardrails as guardrails_routes
from server.routes import action_packs as action_packs_routes
from server.routes import customers as customers_routes
from server.routes import evals as evals_routes
from server.routes import egress_log as egress_log_routes
from server.routes import webhook_receiver as webhook_receiver_routes
from server.routes import quick_questions as quick_questions_routes
from server.routes import notifications as notifications_routes
from server.routes import reviews as reviews_routes
from server.routes import complaints as complaints_routes
from server.routes import custom_plans as custom_plans_routes
from server.routes import specific_questions as specific_questions_routes
from server.routes import cron as cron_routes
from server.routes.admin import (
    auth as admin_auth_routes,
    overview as admin_overview_routes,
    users as admin_users_routes,
    billing as admin_billing_routes,
    reviews as admin_reviews_routes,
    complaints as admin_complaints_routes,
    custom_plans as admin_custom_plans_routes,
    llm_usage as admin_llm_usage_routes,
    database as admin_database_routes,
    marketing as admin_marketing_routes,
    notifications as admin_notifications_routes,
    settings as admin_settings_routes,
    audit as admin_audit_routes,
)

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

    # ── Production safety gate ────────────────────────────────────────────────
    # Refuse to boot if .env contains placeholder or unsafe values in prod.
    from server.config import validate_production_config, ConfigValidationError
    _prod_errors = validate_production_config(s)
    if _prod_errors:
        msg = (
            "Refusing to start in production: unsafe configuration detected. "
            "Fix the following before launch:\n  - "
            + "\n  - ".join(_prod_errors)
        )
        logger.error(msg)
        # Make the failure loud — orchestrators will restart-loop and surface it.
        raise ConfigValidationError(msg)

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

    # ── Admin console signing key ─────────────────────────────────────────────
    # When ADMIN_JWT_SECRET is unset the admin auth layer derives a STABLE key
    # from SUPABASE_JWT_SECRET (see server.admin_auth._admin_secret), so admin
    # sessions stay valid across workers/restarts. We still nudge operators to
    # set a dedicated secret in production for clean key separation.
    if s.environment == "production" and not (os.getenv("ADMIN_JWT_SECRET", "") or "").strip():
        logger.warning(
            "STARTUP_CONFIG_WARNING: ADMIN_JWT_SECRET is not set. Admin tokens will "
            "be signed with a key derived from SUPABASE_JWT_SECRET (stable, but "
            "shared with the user JWT secret). Set a dedicated ADMIN_JWT_SECRET for "
            "clean separation."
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

    # ── Background cleanup: expired pending_turns ─────────────────────────────
    # The dedicated retention worker (below) also evicts expired pending_turns
    # every hour. This sweep was every 5 min, but a frequent poll kept the DB
    # awake 24/7 and burned Neon's monthly compute allowance, so it's now hourly
    # (override via PENDING_TURNS_SWEEP_SECONDS). The hourly retention worker
    # covers responsiveness.
    _pending_sweep_secs = int(os.getenv("PENDING_TURNS_SWEEP_SECONDS", "3600"))
    async def _cleanup_pending_turns() -> None:
        while True:
            await asyncio.sleep(_pending_sweep_secs)
            try:
                from server.database import get_pool as _gp
                _pool = await _gp()
                async with _pool.acquire() as _conn:
                    result = await _conn.execute(
                        "DELETE FROM pending_turns WHERE expires_at < now()"
                    )
                logger.debug("pending_turns cleanup: %s", result)
            except Exception as _e:
                logger.warning("pending_turns cleanup failed: %s", _e)

    from server.background import spawn as _spawn, drain as _drain_bg
    _spawn(_cleanup_pending_turns(), name="pending-turns-cleanup")

    # Hourly retention worker — purges per-project chat/egress/audit history
    # past the configured horizon. No-op for projects with retention_days=0.
    try:
        from server.retention import start_retention_worker
        from server.database import get_pool as _gp2
        _pool_for_retention = await _gp2()
        if _pool_for_retention is not None:
            await start_retention_worker(_pool_for_retention)
            logger.info("Retention worker started.")
    except Exception:
        logger.exception("Failed to start retention worker (continuing).")

    try:
        yield
    finally:
        # Drain in-flight background tasks (logging audit, telemetry, etc.)
        try:
            await _drain_bg(timeout=3.0)
        except Exception:
            logger.exception("Background drain failed.")
        await close_db()
        logger.info("Database pool closed")


def _docs_urls() -> dict:
    """Expose interactive API docs + the OpenAPI schema in dev/staging only.

    In production, ``/docs``, ``/redoc`` and ``/openapi.json`` leak the entire
    internal API surface to anyone, so we disable them (override with
    ALLOW_DEBUG_ENDPOINTS=true if you really need them on a prod box). The
    production CSP also blocks the Swagger CDN scripts, so /docs wouldn't render
    there anyway.
    """
    try:
        from server.config import get_settings as _gs
        _s = _gs()
        _expose = _s.environment != "production" or bool(
            getattr(_s, "allow_debug_endpoints", False)
        )
    except Exception:
        _expose = False
    if _expose:
        return {"docs_url": "/docs", "redoc_url": "/redoc", "openapi_url": "/openapi.json"}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(
    title="BotPlexus API",
    description=(
        "AI-powered customer support chatbot platform built on RAG. "
        "Upload documents and get a ready-to-embed chatbot. "
        "\n\n**Quickstart:** Upload docs → embed → query → copy the widget embed code."
        "\n\n**Auth:** All `/api/*` endpoints (except `/widget-public/*`) require a Supabase JWT "
        "in the `Authorization: Bearer <token>` header."
    ),
    version="1.0.0",
    lifespan=lifespan,
    **_docs_urls(),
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

# CORS / rate-limit / Sentry helpers all read configuration at module import
# time, BEFORE the lifespan validator runs. To stop a misconfigured prod
# from binding middleware against placeholder values, run the validator
# eagerly here too (it's idempotent and skipped under pytest).
try:
    from server.config import (
        get_settings as _gs_eager,
        validate_production_config as _validate_eager,
        ConfigValidationError as _CfgErr,
    )
    _eager_errors = _validate_eager(_gs_eager())
    if _eager_errors:
        # Surface the same crash-loud failure here so middleware doesn't
        # silently capture stale values before lifespan can complain.
        raise _CfgErr(
            "Refusing to import server.main in production with unsafe config:\n  - "
            + "\n  - ".join(_eager_errors)
        )
except _CfgErr:
    raise
except Exception:
    # Don't let import-time validation failure mask other bugs in dev.
    pass


# CORS: dashboard (Vite) and widget on customer sites; set CORS_ORIGINS=* for any-origin widget
# In production, set CORS_ORIGINS to explicit comma-separated origins (e.g. https://app.example.com) for security.
def _cors_config():
    from server.config import get_settings
    s = get_settings()
    raw = (getattr(s, "cors_origins", "") or "").strip()
    is_prod = s.environment == "production"

    # Production: CORS=* is refused. Validator already blocked startup, but defend in depth.
    if is_prod and (not raw or raw == "*"):
        # Fail closed — empty allowlist rather than silently widening.
        return [], False

    if raw == "*":
        return ["*"], False  # dev-only any-origin

    # Dev defaults: local Vite ports. Never included in prod.
    base = (
        []
        if is_prod
        else [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
            "http://localhost:5175",
            "http://127.0.0.1:5175",
            "http://localhost:5050",
            "http://127.0.0.1:5050",
        ]
    )
    extra = [x.strip() for x in raw.split(",") if x.strip()]
    return base + extra, True

_origins, _credentials = _cors_config()


# ── Widget-path CORS middleware (any-origin for public widget surfaces) ───────
#
# The standard CORSMiddleware below uses a single allowlist for the whole app,
# which is correct for the dashboard but wrong for the embed widget — that
# surface MUST work on any third-party domain (Shopify, WordPress, custom
# sites, etc.). Security on the widget path is enforced at the route level
# via the per-project ``allowed_origins`` whitelist + the public widget token,
# not via CORS.
#
# This middleware runs BEFORE the standard CORSMiddleware and short-circuits
# only on widget paths. Everything else passes through to the standard CORS
# stack which keeps the dashboard locked to the configured allowlist.
_WIDGET_CORS_PATH_PREFIXES = (
    "/api/widget/",
    "/widget.v1.js",
    "/widget-preview",
    # The widget config endpoint is mounted at /api/widget/config and is
    # already covered by the /api/widget/ prefix above; listed here for clarity.
)

# Headers the widget actually sends. Keep tight so a stray header doesn't
# fail the preflight (which would manifest as a silent fetch error in the
# browser console with no obvious cause).
# Accept the current X-BotPlexus-* names plus the legacy X-BotGPT-* and
# X-BotBlend-* (prior brand) names, so any widget snippet copied before the
# rebrand keeps working through the transition. Drop the legacy names after a
# deprecation window.
_WIDGET_CORS_ALLOW_HEADERS = (
    "Content-Type, Authorization, "
    "X-BotPlexus-Project-Id, X-BotPlexus-Test, "
    "X-BotBlend-Project-Id, X-BotBlend-Test, "
    "X-BotGPT-Project-Id, X-BotGPT-Test, "
    "X-Requested-With, Accept, Origin, Referer"
)

_WIDGET_CORS_ALLOW_METHODS = "GET, POST, OPTIONS"


def _is_widget_path(path: str) -> bool:
    """True when ``path`` is a public widget surface that must accept any origin."""
    return any(path.startswith(p) for p in _WIDGET_CORS_PATH_PREFIXES)


class WidgetCORSMiddleware(BaseHTTPMiddleware):
    """Mirror the requesting Origin on widget paths so the embed works from
    any customer domain. Non-widget paths fall through to the next middleware.

    Why not ``Access-Control-Allow-Origin: *``?  Browsers refuse ``*`` when
    ``allow_credentials`` is true; some flows (auth cookies, signed identity
    tokens) need credentials. Echoing the Origin is the standard pattern when
    you want to behave like ``*`` but keep credentials open.
    """

    async def dispatch(self, request: Request, call_next):
        if not _is_widget_path(request.url.path):
            return await call_next(request)

        origin = request.headers.get("origin")

        # OPTIONS preflight — answer here without invoking the route. The
        # actual POST/GET will be sent next; per-project allowed_origins
        # enforcement happens there.
        if request.method == "OPTIONS":
            from starlette.responses import Response as _Resp
            resp = _Resp(status_code=204)
        else:
            resp = await call_next(request)

        if origin:
            resp.headers["Access-Control-Allow-Origin"] = origin
            # Tell shared caches (and the browser) that the response varies
            # by Origin — without this, a CDN could serve a cached response
            # with the wrong CORS header to a different origin.
            resp.headers["Vary"] = "Origin"
            resp.headers["Access-Control-Allow-Credentials"] = "true"
            resp.headers["Access-Control-Allow-Methods"] = _WIDGET_CORS_ALLOW_METHODS
            resp.headers["Access-Control-Allow-Headers"] = _WIDGET_CORS_ALLOW_HEADERS
            resp.headers["Access-Control-Max-Age"] = "86400"
            # Tell browsers it's safe to fetch this resource cross-origin from
            # within a different-origin <script>. Required so CDN-served
            # widget.v1.js loads on embed sites.
            resp.headers.setdefault("Cross-Origin-Resource-Policy", "cross-origin")
        return resp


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
        # X-XSS-Protection is deprecated; modern browsers ignore it. Send only
        # because some legacy scanners check for its presence.
        response.headers["X-XSS-Protection"] = "0"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # microphone=(self): allow our own pages (widget on botplexus.com, the
        # /embed page, the dashboard) to request the mic for the voice agent —
        # the browser still shows its permission prompt. camera + geolocation
        # stay fully disabled. Widgets embedded on customer sites are governed
        # by that site's own policy, not this header.
        response.headers["Permissions-Policy"] = "camera=(), microphone=(self), geolocation=()"
        # Cross-origin isolation hardening for the dashboard origin.
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        # HSTS: only in production — dev runs on plain HTTP.
        from server.config import get_settings
        if get_settings().environment == "production":
            response.headers["Strict-Transport-Security"] = (
                "max-age=31536000; includeSubDomains; preload"
            )
        path = request.scope.get("path", "")
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if path == "/widget-preview" else "DENY"
        # Widget API paths are embedded on external sites; all other paths forbid framing.
        if path.startswith("/api/widget/") or path == "/widget-preview" or path == "/widget.v1.js":
            csp_frame = "*"
            # Cross-origin resource policy must allow external sites for widget assets.
            response.headers["Cross-Origin-Resource-Policy"] = "cross-origin"
        else:
            csp_frame = "'none'"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            # Razorpay Standard Checkout loads checkout.js from checkout.razorpay.com.
            "script-src 'self' https://checkout.razorpay.com; "
            # 'unsafe-inline' is still required for Tailwind-generated style
            # attributes. We compensate by sanitising any user-provided CSS in
            # css_sanitizer.py and by scoping it to #botgpt-root.
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "img-src 'self' data: https:; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            # Razorpay checkout posts to / pings api.razorpay.com + lumberjack (analytics).
            "connect-src 'self' https://api.openai.com https://*.supabase.co https://*.stripe.com https://*.razorpay.com https://lumberjack.razorpay.com; "
            "object-src 'none'; "
            # Razorpay renders its payment UI in an iframe from api/checkout.razorpay.com.
            "frame-src 'self' https://js.stripe.com https://hooks.stripe.com https://api.razorpay.com https://checkout.razorpay.com; "
            # child-src is the legacy fallback for frame-src on older browsers.
            "child-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
            f"frame-ancestors {csp_frame}; "
            "base-uri 'self'; "
            # Razorpay completes some UPI/netbanking flows via a top-level form post.
            "form-action 'self' https://api.razorpay.com https://*.razorpay.com; "
            "upgrade-insecure-requests;"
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

# Widget-path CORS middleware: runs BEFORE the standard CORSMiddleware in the
# request flow (Starlette middleware is LIFO — the last add_middleware call
# wraps the outermost layer). For widget paths it short-circuits with
# echoed-Origin headers; for everything else it passes through to the standard
# CORSMiddleware above. The two together give us:
#   /api/widget/*  → any origin echoed (widget embed works on any domain)
#   /api/*  (other) → CORSMiddleware allowlist (dashboard locked down)
app.add_middleware(WidgetCORSMiddleware)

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
def metrics(request: Request):
    """Phase 7: Prometheus metrics (request count, latency). Scrape this endpoint for monitoring.

    When ``METRICS_TOKEN`` is set, the caller must present it as
    ``Authorization: Bearer <token>`` or ``?token=<token>`` — otherwise the
    endpoint stays open for back-compat with existing scrapers.
    """
    from server.config import get_settings as _gs
    token = (getattr(_gs(), "metrics_token", "") or "").strip()
    if token:
        auth = request.headers.get("authorization", "")
        provided = (
            auth[7:].strip()
            if auth.lower().startswith("bearer ")
            else request.query_params.get("token", "")
        )
        if not provided or not hmac.compare_digest(provided, token):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    body, content_type = get_metrics()
    from fastapi.responses import Response
    return Response(content=body, media_type=content_type)

# ----- Routers -----

app.include_router(health.router)
app.include_router(cron_routes.router)
app.include_router(auth_routes.router)
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(widget_public.router)
# Lightweight public endpoint that tells the embed-snippet generator which
# domain hosts widget.v1.js. Lets a production deploy split api.botgpt.com
# (Cloud Run) from widget.botgpt.com (Cloud Storage + Cloud CDN).
app.include_router(embed_config_routes.router)
app.include_router(analytics.router)
app.include_router(settings_routes.router)
# Phase B
app.include_router(conversations.router)
app.include_router(stream.router)
# Phase C
app.include_router(billing.router)
app.include_router(billing.webhook_router)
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
app.include_router(voice_routes.router)
app.include_router(phone_routes.router)
app.include_router(secrets_routes.router)
app.include_router(tool_executions_routes.router)
app.include_router(guardrails_routes.router)
app.include_router(action_packs_routes.router)
app.include_router(customers_routes.router)
app.include_router(evals_routes.router)
app.include_router(egress_log_routes.router)
app.include_router(webhook_receiver_routes.router)
app.include_router(quick_questions_routes.router)
app.include_router(notifications_routes.router)
app.include_router(reviews_routes.router)
app.include_router(complaints_routes.router)  # support ticketing
app.include_router(custom_plans_routes.router)  # custom-plan negotiation tickets
app.include_router(specific_questions_routes.router)

# ----- Admin Console (/api/admin/*) — standalone admin-client subdomain -----
app.include_router(admin_auth_routes.router)
app.include_router(admin_overview_routes.router)
app.include_router(admin_users_routes.router)
app.include_router(admin_billing_routes.router)
app.include_router(admin_reviews_routes.router)
app.include_router(admin_complaints_routes.router)
app.include_router(admin_custom_plans_routes.router)
app.include_router(admin_llm_usage_routes.router)
app.include_router(admin_database_routes.router)
app.include_router(admin_marketing_routes.router)
app.include_router(admin_marketing_routes.public_router)
app.include_router(admin_notifications_routes.router)
app.include_router(admin_settings_routes.router)
app.include_router(admin_audit_routes.router)


# ----- Phase 5: Widget (embed script + preview page) -----

_widget_js_path = _project_root() / "server" / "static" / "widget.js"
# Cached as a (mtime_ns, size, etag) tuple so we re-hash when the file
# changes on disk. The old "compute once, cache forever" design meant any
# update to widget.js was invisible to browsers that had seen the OLD
# version — they sent If-None-Match and got 304 forever.
_widget_etag_cache: tuple[int, int, str] | None = None


def _get_widget_etag() -> str:
    """Return a SHA-256 ETag for widget.js, recomputed when the file changes."""
    global _widget_etag_cache
    if not _widget_js_path.exists():
        return ""
    st = _widget_js_path.stat()
    key = (st.st_mtime_ns, st.st_size)
    if _widget_etag_cache and _widget_etag_cache[:2] == key:
        return _widget_etag_cache[2]
    digest = hashlib.sha256(_widget_js_path.read_bytes()).hexdigest()
    etag = f'"{digest[:32]}"'
    _widget_etag_cache = (key[0], key[1], etag)
    return etag


def _widget_response(request: Request):
    """Shared handler: returns 304 on ETag match, otherwise FileResponse.

    Cache policy: ``no-cache`` (NOT "don't cache" — means "cache, but
    revalidate via ETag on every request"). Combined with the mtime-keyed
    ETag, this gives us:
      - one tiny 304 round-trip per page load (no full re-download)
      - widget updates propagate immediately when the file changes

    ``Cross-Origin-Resource-Policy: cross-origin`` is REQUIRED for the
    script to load on third-party embed sites. Without it, Chrome's CORB
    blocks the response with a generic "Cross-Origin Read Blocking" error
    that's notoriously hard to debug. (The WidgetCORSMiddleware also sets
    this via setdefault, but applying it directly here keeps the header
    present on the 304 short-circuit path too.)
    """
    if not _widget_js_path.exists():
        return JSONResponse({"error": "Widget not found"}, status_code=404)
    etag = _get_widget_etag()
    if request.headers.get("if-none-match") == etag:
        return StarletteResponse(status_code=304, headers={
            "ETag": etag,
            # "private" tells Cloudflare (a shared cache) NOT to cache the loader,
            # which also stops its Browser-Cache-TTL from overriding our no-cache
            # and pinning a stale widget in visitors' browsers for hours.
            "Cache-Control": "private, no-cache, must-revalidate",
            "Cross-Origin-Resource-Policy": "cross-origin",
        })
    return FileResponse(
        str(_widget_js_path),
        media_type="application/javascript",
        headers={
            # See note above — "private" keeps Cloudflare from caching/overriding
            # so widget updates reach embedded sites immediately (browser still
            # revalidates cheaply via the ETag).
            "Cache-Control": "private, no-cache, must-revalidate",
            "ETag": etag,
            "Cross-Origin-Resource-Policy": "cross-origin",
        },
    )


@app.get("/widget.js")
def serve_widget_js(request: Request):
    """Serve the latest widget; revalidate every request via ETag."""
    return _widget_response(request)


@app.get("/widget.v1.js")
def serve_widget_v1_js(request: Request):
    """Pinned widget route for embed snippets; revalidate every request via ETag."""
    return _widget_response(request)


@app.get("/embed/{project_id}")
def embed_fullscreen(project_id: str, request: Request):
    """Fullscreen chat page for mobile WebView embedding.

    Customer apps load this URL in a WebView (iOS WKWebView, Android WebView,
    React Native WebView, Flutter InAppWebView) to get the same chat UX as
    the website widget without writing any native chat code.

    Optional URL hash params (not sent to the server — kept out of logs):
      #userIdentity=<base64-url-encoded JSON {email,external_id,signed_jwt}>
    """
    import html as _html
    from fastapi.responses import HTMLResponse

    pid = (project_id or "").strip()
    if not pid:
        return HTMLResponse("Missing project_id", status_code=400)

    # Validate UUID shape to avoid reflecting arbitrary input into HTML
    try:
        from uuid import UUID as _UUID
        _UUID(pid)
    except Exception:
        return HTMLResponse("Invalid project_id", status_code=400)

    escaped_pid = _html.escape(pid, quote=True)
    base = str(request.base_url).rstrip("/")
    escaped_base = _html.escape(base, quote=True)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, user-scalable=no" />
<meta name="apple-mobile-web-app-capable" content="yes" />
<meta name="mobile-web-app-capable" content="yes" />
<meta name="format-detection" content="telephone=no" />
<title>Chat</title>
<style>
html,body{{margin:0;padding:0;height:100%;width:100%;overflow:hidden;overscroll-behavior:contain;background:#fff;-webkit-tap-highlight-color:transparent;-webkit-touch-callout:none}}
body{{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}}
</style>
</head>
<body>
<script>
// Decode identity from URL hash (#userIdentity=<base64 JSON>) before the widget
// loads. Hash fragments are not sent to the server, so this avoids leaking the
// signed JWT into access logs or Referer headers.
(function(){{
  try {{
    var h = (window.location.hash || "").replace(/^#/, "");
    if (!h) return;
    var pairs = h.split("&"), params = {{}};
    for (var i = 0; i < pairs.length; i++) {{
      var p = pairs[i], idx = p.indexOf("=");
      if (idx > 0) params[p.slice(0, idx)] = decodeURIComponent(p.slice(idx + 1));
    }}
    if (params.userIdentity) {{
      // base64url decode + JSON parse
      var raw = params.userIdentity.replace(/-/g, "+").replace(/_/g, "/");
      while (raw.length % 4) raw += "=";
      try {{ window.__botgpt_identity = JSON.parse(decodeURIComponent(escape(atob(raw)))); }}
      catch (_) {{ window.__botgpt_identity = JSON.parse(atob(raw)); }}
    }}
  }} catch (_) {{}}
}})();
</script>
<script src="{escaped_base}/widget.v1.js" data-project-id="{escaped_pid}" data-api-base="{escaped_base}" data-fullscreen="1"></script>
</body>
</html>"""
    return HTMLResponse(content=html)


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
    """Serve the built SPA from the backend in production OR staging.

    Development uses the Vite dev server (port 5173) for hot-reload, so the
    backend stays API-only. Staging mirrors production hosting — same Cloud
    Run container serves both the API and the dashboard SPA — so without
    this it'd 404 the entire dashboard for staging deploys.

    Honor SERVE_STATIC=0 as an explicit opt-out for any environment that
    truly wants to split the SPA off (e.g. CDN-only deploys).
    """
    from server.config import get_settings
    s = get_settings()
    if s.environment not in ("production", "staging"):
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
                "message": "BotPlexus API",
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
        # Guard against path traversal before touching the filesystem.
        _root = _dist_public.resolve()
        try:
            _resolved = candidate.resolve()
            _safe = _resolved == _root or _root in _resolved.parents
        except Exception:
            _safe = False
        if _safe:
            if candidate.is_file():
                return FileResponse(str(candidate))
            # Prerendered per-route marketing page: dist/public/<route>/index.html.
            # Non-JS crawlers get real HTML; the SPA still re-renders on the client.
            route_index = candidate / "index.html"
            if route_index.is_file():
                return FileResponse(str(route_index), media_type="text/html")
        # Non-prerendered / dynamic routes (/app/*, /login, …): serve the neutral
        # empty-#root shell so they never flash the prerendered homepage content.
        # (index.html itself is the prerendered homepage after the build.)
        shell = _dist_public / "_shell.html"
        if shell.is_file():
            return FileResponse(str(shell), media_type="text/html")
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
