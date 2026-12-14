#!/usr/bin/env bash
set -euo pipefail

# Start Streamlit bound to localhost only; Nginx handles external port 8080.
streamlit run app.py \
  --server.port=8501 \
  --server.address=127.0.0.1 \
  --server.headless=true &
STREAMLIT_PID=$!

# Start Nginx in the foreground on port 8080.
nginx -c /etc/nginx/nginx.conf -g "daemon off;" &
NGINX_PID=$!

cleanup() {
  kill "$STREAMLIT_PID" "$NGINX_PID" 2>/dev/null || true
}
trap cleanup TERM INT

# Exit container if either Streamlit or Nginx exits unexpectedly.
wait -n "$STREAMLIT_PID" "$NGINX_PID"
EXIT_CODE=$?
cleanup
exit "$EXIT_CODE"