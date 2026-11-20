#!/usr/bin/env bash
# Starts Kaeru on Render (render.yaml): the API and the screens in one service.
# The API listens only inside the container (localhost:8000), so the internet sees just the
# screens on Render's $PORT. If either one stops, the script exits and Render restarts both.
set -euo pipefail

uvicorn app.main:app --host 127.0.0.1 --port 8000 &
streamlit run app/web/streamlit_app.py \
  --server.port "${PORT:-8501}" --server.address 0.0.0.0 &

wait -n || true
echo "Kaeru: the API or the screens stopped, so the service restarts." >&2
kill $(jobs -p) 2>/dev/null || true
exit 1
