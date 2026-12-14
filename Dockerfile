FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

# Install lightweight Nginx for root-scoped /sw.js serving + Streamlit WebSocket proxy
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx-light \
    && rm -rf /var/lib/apt/lists/*

# Install locked production dependencies first to leverage Docker layer caching
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application source, Streamlit config, static PWA assets, and Nginx proxy config
COPY app.py ./
COPY .streamlit ./.streamlit
COPY src ./src
COPY static ./static
COPY docker/nginx.conf /etc/nginx/nginx.conf
COPY docker/start.sh /app/docker/start.sh

# Normalize line endings (Windows/WSL2 safety), mark entrypoint executable, and prep data dir
RUN sed -i 's/\r$//' /app/docker/start.sh \
    && chmod +x /app/docker/start.sh \
    && mkdir -p /app/data

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/_stcore/health', timeout=3)" || exit 1

CMD ["/app/docker/start.sh"]