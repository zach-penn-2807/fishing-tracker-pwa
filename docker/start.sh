#!/usr/bin/env bash
set -euo pipefail

# Start Streamlit bound to localhost only; Nginx handles external port 8080.
streamlit run app.py \
  --server.port=8501 \
  --server.address=127.0.0.1 \
  --server.headless=true &
STREAMLIT_PID=$!

cleanup() {
  kill "$STREAMLIT_PID" "${NGINX_PID:-}" 2>/dev/null || true
}
trap cleanup TERM INT

# Hold port 8080 closed until Streamlit is healthy on 8501 so Cloud Run keeps
# startup CPU allocated and never routes cold-start traffic into a 502.
STREAMLIT_READY=0
for _ in $(seq 1 120); do
  if ! kill -0 "$STREAMLIT_PID" 2>/dev/null; then
    echo "Streamlit exited before becoming ready." >&2
    wait "$STREAMLIT_PID"
    exit 1
  fi
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=1)" 2>/dev/null; then
    STREAMLIT_READY=1
    break
  fi
  sleep 0.5
done

if [ "$STREAMLIT_READY" -ne 1 ]; then
  echo "Timed out waiting for Streamlit on 127.0.0.1:8501." >&2
  cleanup
  exit 1
fi

echo "Streamlit ready on 127.0.0.1:8501 — starting Nginx on port 8080."

# Start Nginx in the foreground on port 8080.
nginx -c /etc/nginx/nginx.conf -g "daemon off;" &
NGINX_PID=$!

# Exit container if either Streamlit or Nginx exits unexpectedly.
wait -n "$STREAMLIT_PID" "$NGINX_PID"
EXIT_CODE=$?
cleanup
exit "$EXIT_CODE"