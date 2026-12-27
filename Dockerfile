# syntax=docker/dockerfile:1.6
# ── Stage 1: Build frontend ───────────────────────────────────────────────────
FROM node:20-alpine AS frontend

WORKDIR /app

# Vite inlines VITE_* at build time. CI can pass them with --build-arg; any
# that are not passed fall back to the public defaults in client-build.env
# (sourced in the build step below). That fallback is what Vercel builds use,
# since Vercel does not document passing build args to a Dockerfile.
# The ARGs have no default on purpose: an unset ARG is absent from the build
# environment, so the fallback can tell "not passed" from "passed".
ARG VITE_SUPABASE_URL
ARG VITE_SUPABASE_ANON_KEY
ARG VITE_API_BASE_URL
ARG VITE_RELEASE
ARG VITE_UPLOAD_MAX_MB

# Install deps first (cached layer).
# Use --include=dev explicitly: vite and the React plugin are devDependencies,
# and `npm ci` skips them whenever NODE_ENV=production is set elsewhere. We
# set NODE_ENV=production AFTER this step so `vite build` still sees it for
# the bundle optimisation pass.
COPY package.json package-lock.json ./
RUN npm ci --include=dev
ENV NODE_ENV=production

# Copy only files needed for the build. The repo previously had a `shared/`
# folder for cross-frontend/backend types but it's been removed — leaving the
# COPY here causes `failed to compute cache key` since BuildKit can't ref a
# nonexistent path.
COPY client/ ./client/
COPY vite.config.ts tsconfig.json components.json postcss.config.js ./
# vite-plugin-meta-images is imported by vite.config.ts
COPY vite-plugin-meta-images.ts ./
# Build orchestrator + SSR prerender of public marketing routes (best-effort).
COPY scripts/build.mjs scripts/vite.ssr.config.mjs scripts/prerender.mjs ./scripts/
# Public (non-secret) defaults for the VITE_* values above.
COPY client-build.env ./

RUN set -a && . ./client-build.env && set +a && npm run build


# ── Stage 2: Python backend ───────────────────────────────────────────────────
FROM python:3.11-slim AS backend

# System deps for PyMuPDF (libGL), python-docx, python-magic, healthcheck curl.
# libmagic1 is required by python-magic for MIME sniffing.
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        libglib2.0-0 \
        libgl1 \
        libmagic1 \
        curl \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Create non-root user with stable UID/GID so volume mounts behave predictably.
RUN groupadd --system --gid 10001 app \
 && useradd  --system --uid 10001 --gid app --home /app --shell /usr/sbin/nologin app

# Install Python deps (cached layer)
COPY --chown=app:app requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY --chown=app:app server/        ./server/
COPY --chown=app:app alembic.ini    ./alembic.ini
# shared/ removed — see comment in stage 1

# Pull in built frontend from stage 1
COPY --from=frontend --chown=app:app /app/dist/public ./dist/public

# Writable uploads dir (override via volume in prod; for ephemeral dev only).
RUN mkdir -p /app/uploads && chown -R app:app /app/uploads

# Runtime config. PORT is 5000 here; hosts that route to a different port
# override it (Cloud Run: --port 5000; Vercel: set PORT=5000 in the project's
# environment variables, since Vercel routes to port 80 unless PORT is set and
# the non-root user below cannot bind port 80).
ENV SERVE_STATIC=true \
    ENVIRONMENT=production \
    HOST=0.0.0.0 \
    PORT=5000 \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    WEB_CONCURRENCY=2

EXPOSE 5000

# Liveness probe — orchestrators (Docker Swarm, ECS, plain `docker run`)
# will mark the container unhealthy after 3 consecutive failures.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD curl --fail --silent "http://127.0.0.1:${PORT:-5000}/health" || exit 1

USER app

# WEB_CONCURRENCY is honored by uvicorn workers; bump in env for multi-CPU pods.
# NOTE: ``--forwarded-allow-ips`` accepts the IP(s) of your reverse proxy
# (Cloudflare, ALB, Railway router, etc.) and rewrites ``request.client.host``
# from ``X-Forwarded-For`` only when the immediate peer is on the list.
# Setting it to ``*`` would let any direct caller spoof their IP and defeat
# the rate limiter — we therefore require the operator to set
# FORWARDED_ALLOW_IPS explicitly (matches the TRUSTED_PROXIES env var used
# by the in-process middleware). Default empty = trust no proxies.
CMD ["sh", "-c", "uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-5000} --workers ${WEB_CONCURRENCY:-2} --limit-concurrency 200 --proxy-headers --forwarded-allow-ips \"${FORWARDED_ALLOW_IPS:-127.0.0.1}\""]
