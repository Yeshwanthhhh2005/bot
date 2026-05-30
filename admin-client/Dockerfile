# BotGPT Admin Console — production image.
# Multi-stage build: Node builds the SPA, nginx serves the static bundle.
# Two-stage matters because the Vite dev deps (TypeScript, plugins) shouldn't
# ship into the runtime container.

# ── Stage 1: build ───────────────────────────────────────────────────────────
FROM node:20-alpine AS build
WORKDIR /app

# Install deps using the lockfile so the build is reproducible.
COPY package.json package-lock.json* ./
RUN npm ci --no-audit --no-fund

# Build args. VITE_ADMIN_API_BASE points the admin SPA at the backend
# Cloud Run service (the admin is deployed to its own subdomain, so it can't
# use same-origin /api/admin/* paths). Provided at build time because Vite
# bakes env vars into the bundle.
ARG VITE_ADMIN_API_BASE=""
ENV VITE_ADMIN_API_BASE=${VITE_ADMIN_API_BASE}

COPY . .
RUN npm run build

# ── Stage 2: serve ───────────────────────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime

# Replace default config with one that does SPA fallback (any unknown route
# → index.html so client-side routing works on hard refresh / direct URL).
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

# Cloud Run injects $PORT (usually 8080); nginx needs to listen on it.
# The default nginx config listens on 80 — we template it via envsubst at
# startup. CMD swaps the literal `listen 8080` for `listen ${PORT}`.
EXPOSE 8080

# Run nginx in the foreground; replace 8080 with $PORT (Cloud Run default 8080
# but be explicit so the same image works locally with a different port).
CMD ["sh", "-c", "sed -i \"s/listen 8080/listen ${PORT:-8080}/g\" /etc/nginx/conf.d/default.conf && nginx -g 'daemon off;'"]
