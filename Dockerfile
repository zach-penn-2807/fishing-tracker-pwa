# Stage 1: Build the Carp Radar React + Vite PWA bundle (including /sw.js)
FROM node:22-slim AS frontend-builder

WORKDIR /frontend

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
RUN npm run build

# Stage 2: Lean Python 3.13 runtime serving SPA + /sw.js + FastAPI directly on port 8080
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH" \
    FRONTEND_DIST_DIR="/app/frontend/dist"

# Install locked production Python dependencies first to leverage Docker layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy backend source and built frontend SPA bundle
COPY src ./src
COPY --from=frontend-builder /frontend/dist /app/frontend/dist

RUN mkdir -p /app/data

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=3)" || exit 1

# Single-worker uvicorn preserves in-process VisitorSessionStore, rate limits, and caches.
# --proxy-headers trusts Cloud Run's HTTPS load balancer headers (X-Forwarded-Proto/For).
CMD ["uvicorn", "src.api.app:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--forwarded-allow-ips=*"]
