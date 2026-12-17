#!/usr/bin/env bash
# One-command local start: .env (generated secrets if missing) → Postgres + n8n + runners → workflows → API.
#
#   ./scripts/run_all.sh                     # start everything (API on http://localhost:8000)
#   ./scripts/run_all.sh --create-customers  # also create "Customer A" and "Customer B" (prints API keys once)
#   ./scripts/run_all.sh --stop              # stop the API and the containers (data is kept)
#
# Afterwards: set LLM_ENGINE (claude/gpt/gemini/ollama) + its key and GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in .env.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
API_LOG="$ROOT/data/api.log"; API_PID="$ROOT/data/api.pid"
mkdir -p data

if [[ "${1:-}" == "--stop" ]]; then
  [[ -f "$API_PID" ]] && kill "$(cat "$API_PID")" 2>/dev/null && rm -f "$API_PID" && echo "API stopped"
  docker compose stop
  exit 0
fi

need() { command -v "$1" >/dev/null || { echo "Missing dependency: $1"; exit 1; }; }
need docker; need python3; need curl

# 1. Python environment
if [[ ! -x .venv/bin/python ]]; then
  echo "==> Creating virtualenv"
  python3 -m venv .venv
fi
.venv/bin/pip install -q -r backend/requirements-dev.txt

# 2. .env with generated secrets (only when it does not exist yet)
if [[ ! -f .env ]]; then
  echo "==> Creating .env with generated secrets"
  .venv/bin/python scripts/gen_env.py
fi

# 3. Containers
echo "==> Starting PostgreSQL, n8n and the n8n task runner"
docker compose up -d postgres n8n n8n-runners
until curl -sf localhost:5678/healthz >/dev/null; do sleep 2; done

# 4. n8n credentials + workflows (idempotent)
echo "==> Importing n8n credentials and workflows"
./scripts/n8n-setup.sh
until curl -sf localhost:5678/healthz >/dev/null; do sleep 2; done

# 5. API (host process; n8n reaches it via host.docker.internal)
if [[ -f "$API_PID" ]] && kill -0 "$(cat "$API_PID")" 2>/dev/null; then
  echo "==> API already running (pid $(cat "$API_PID"))"
else
  echo "==> Starting API (log: $API_LOG)"
  nohup .venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000 >"$API_LOG" 2>&1 &
  echo $! >"$API_PID"
fi
until curl -sf localhost:8000/healthz >/dev/null; do sleep 1; done
curl -s localhost:8000/healthz; echo

# 6. Sample customers (optional)
if [[ "${1:-}" == "--create-customers" ]]; then
  echo "==> Creating sample customers (store the keys - they are shown only once)"
  (cd backend && set -a && source ../.env && set +a &&
    ../.venv/bin/python -m app.scripts.create_customer --name "Customer A" &&
    ../.venv/bin/python -m app.scripts.create_customer --name "Customer B")
fi

echo
echo "Ready:  API docs http://localhost:8000/docs   |   n8n http://localhost:5678"
echo "Setup (once): LLM_ENGINE + its API key and GOOGLE_CLIENT_ID/SECRET in .env, then connect each customer's Gmail (docs/GMAIL.md)."
