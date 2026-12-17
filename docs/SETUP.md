# Setup (manual)

`./scripts/run_all.sh` does all of this in one command (see the [README](../README.md)). These are the same steps run by hand.

## Repository layout

| Path | What |
|---|---|
| `backend/app/` | FastAPI app: routers, services (n8n client, LLM providers, synthesis, email), models |
| `backend/config/llm.yaml` | LLM engines (`claude`, `ollama`, `gpt`, `gemini`), no secrets |
| `backend/tests/` | pytest suite: end-to-end flow with fakes, customer isolation, grounding, failures |
| `n8n/workflows/` | Exported n8n workflows: `competitive-analysis.json` (main) and `error-handler.json` |
| `scripts/n8n-setup.sh` | Imports n8n credentials (built from `.env` at run time), imports + publishes workflows |
| `scripts/demo.sh` | Sample API requests for the two-customer demo |
| `docker-compose.yml` | PostgreSQL 17 + n8n 3.6.6 + n8n task runner (+ API with `--profile full`) |
| `scripts/run_all.sh` | One-command local start (generates `.env` secrets on first run) |
| `scripts/setup-linux.sh`, `scripts/setup-windows.ps1` | First-time setup: prerequisite checks, then `run_all.sh` (Windows: via WSL 2 + Docker Desktop) |
| `docs/WALKTHROUGH.md` | Goal, objectives → implementation map, step-by-step build log, how to run |
| `infra/postgres/` | Creates the separate `n8n` database on first start |

## Prerequisites

- Docker + Docker Compose v2
- Python 3.12 (to run the API on the host - or use the `full` compose profile)
- One LLM option:
  - **Claude:** an Anthropic API key (`ANTHROPIC_API_KEY`), or
  - **GPT / Gemini:** `OPENAI_API_KEY` / `GEMINI_API_KEY` with `LLM_ENGINE=gpt` / `gemini` (models set in
    `backend/config/llm.yaml`), or
  - **Ollama (free, local):** `ollama pull qwen2.5:7b`. If the API runs *inside* Docker, Ollama must listen on all
    interfaces (`OLLAMA_HOST=0.0.0.0`) and `base_url` in `backend/config/llm.yaml` must point to
    `http://host.docker.internal:11434`. If the API runs on the host, the default `localhost` works.
- For email: a Google Cloud project with an OAuth client (see [GMAIL.md](GMAIL.md)), and two Gmail accounts plus two recipient
  inboxes that you control.

## 1. Environment

```bash
cp .env.example .env
# fill in the secrets - generators are listed at the top of .env.example
```

| Variable | Purpose |
|---|---|
| `ENVIRONMENT`, `LOG_LEVEL` | `production` makes the API refuse to start with weak or default secrets |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DATABASE_URL` | PostgreSQL credentials / SQLAlchemy URL |
| `N8N_ENCRYPTION_KEY` | n8n's key for encrypting its stored credentials |
| `N8N_RUNNERS_AUTH_TOKEN` | Shared token between n8n and its task-runner container (runs Code nodes) |
| `N8N_WEBHOOK_URL` | Production webhook URL of the workflow |
| `N8N_WEBHOOK_SECRET` | Header secret the API sends to the n8n webhook (n8n Header Auth credential) |
| `N8N_CALLBACK_SECRET` | Header secret the n8n Error Workflow sends back to the API |
| `N8N_CALLBACK_BASE_URL` | How n8n reaches the API (`http://host.docker.internal:8000` for an API on the host, `http://api:8000` in compose) |
| `ANALYSIS_TIMEOUT_SECONDS`, `MAX_PAGES_PER_COMPANY` | Watchdog timeout, research depth |
| `LLM_ENGINE` | Engine name from `backend/config/llm.yaml`: `claude`, `ollama`, `gpt` or `gemini` |
| `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` / `GEMINI_API_KEY` | Key for the selected cloud engine only (none needed for `ollama`) |
| `API_PUBLIC_URL` | Base URL used to build the Google OAuth redirect URI |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google OAuth client (Web application) |
| `TOKEN_ENCRYPTION_KEY` | Fernet key used to encrypt Gmail refresh tokens at rest |

## 2. Database and n8n

```bash
docker compose up -d postgres n8n n8n-runners   # Postgres 17 (DBs: compintel + n8n), n8n on http://localhost:5678
./scripts/n8n-setup.sh                   # credentials from .env → n8n (encrypted), import + publish workflows
```

On first visit, open <http://localhost:5678> and create the n8n owner account to see the workflow and its executions.
The workflow export contains **credential names and IDs only - no secret values**.

**Why PostgreSQL?** Isolation depends on ownership (customer → analysis → report → email connection → delivery),
which foreign keys enforce. Transactions keep status changes consistent, and JSONB stores the structured report.
n8n uses the same server (separate database). Details: [implementation note §3](IMPLEMENTATION_NOTE.md).

## 3. API

```bash
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
# or fully in Docker: set N8N_CALLBACK_BASE_URL=http://api:8000 in .env, then
# docker compose --profile full up -d --build
```

Swagger UI: <http://localhost:8000/docs>. Demo UI (optional): <http://localhost:8000/ui>. Health check: `GET /healthz`.

## 4. Create the two sample customers

```bash
cd backend && set -a && source ../.env && set +a
../.venv/bin/python -m app.scripts.create_customer --name "Customer A"   # prints api_key once
../.venv/bin/python -m app.scripts.create_customer --name "Customer B"
```

Only a SHA-256 hash of each key is stored.

Next: [connect each customer's Gmail](GMAIL.md).
