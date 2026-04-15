# ── Stage 1: Build frontend ───────────────────────────────────────────────────
FROM node:20-alpine AS frontend

WORKDIR /app

# Install deps first (cached layer)
COPY package.json package-lock.json ./
RUN npm ci

# Copy only files needed for the build
COPY client/ ./client/
COPY shared/ ./shared/
COPY vite.config.ts tsconfig.json components.json postcss.config.js ./
# vite-plugin-meta-images is imported by vite.config.ts
COPY vite-plugin-meta-images.ts ./

RUN npm run build


# ── Stage 2: Python backend ───────────────────────────────────────────────────
FROM python:3.11-slim AS backend

# System deps for PyMuPDF (libGL) and python-docx
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libglib2.0-0 \
    libgl1 \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps (cached layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY server/ ./server/

# Pull in built frontend from stage 1
COPY --from=frontend /app/dist/public ./dist/public

# Runtime config
ENV SERVE_STATIC=true \
    ENVIRONMENT=production \
    HOST=0.0.0.0 \
    PORT=5000

RUN mkdir -p uploads

EXPOSE 5000

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "5000", "--workers", "1", "--limit-concurrency", "100"]
