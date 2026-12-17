# Competitive Analysis Workflow - FastAPI + n8n + LLM + per-customer Gmail

A proof of concept for the brief. A customer submits their company and two competitors. A **reusable n8n
workflow** researches public websites and keeps source URLs. An **LLM** (Claude, GPT, Gemini or a local Ollama model,
chosen by config) produces an evidence-backed comparison with insights and recommendations. The report is then **emailed
from that customer's own connected Gmail account** to a separate recipient chosen for the analysis.

```
Customer (X-API-Key) ──► FastAPI ──webhook──► n8n "Competitive Analysis (reusable)"
                           ▲   │                 │  robots.txt → sitemap → pages → text + URLs
                           │   │◄──callbacks─────┘  (Bearer run-token, scoped to one analysis)
                           │   ├──► LLM (Claude|GPT|Gemini|Ollama) → grounded JSON report → HTML / Markdown
                           │   └──► Gmail API: FROM customer's own account → TO analysis recipient
                       PostgreSQL (app DB + n8n DB)
```

## Quick start

You need **Docker** (Docker Desktop on Windows/macOS, Docker Engine + Compose plugin on Linux). Everything else
(Python packages, `.env` with generated secrets, the Postgres / n8n images, about 1 GB on the first run) is set up
by the scripts.

**Linux (or macOS):**

```bash
git clone https://github.com/susheel7860/competitive-analysis-workflow
cd competitive-analysis-workflow
./scripts/setup-linux.sh       # checks Docker, Python 3.12, git, curl; then runs run_all.sh --create-customers
```

**Windows** (runs inside WSL 2 / Ubuntu with Docker Desktop). Download
[`scripts/setup-windows.ps1`](scripts/setup-windows.ps1), then in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File setup-windows.ps1
```

It installs WSL 2 with Ubuntu if needed (restart Windows and run it again), checks that Docker Desktop is running
with *WSL integration* enabled for Ubuntu, clones the repository inside Ubuntu and runs `setup-linux.sh` there.
On Windows, run the scripts and edit `.env` inside Ubuntu (WSL), not in PowerShell. Tested on Linux; the Windows
script targets Windows 10 (2004+) / 11 and has not been tested on a Windows machine.

Already set up? Start and stop with `./scripts/run_all.sh` and `./scripts/run_all.sh --stop`.

The first run creates `.env` with generated secrets and prints an API key for each sample customer (shown once). Then:

1. In `.env`, set `LLM_ENGINE` (`claude`, `gpt`, `gemini` or `ollama`) and its key (`ANTHROPIC_API_KEY`,
   `OPENAI_API_KEY` or `GEMINI_API_KEY`; none for `ollama`), plus `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`.
2. Restart: `./scripts/run_all.sh --stop && ./scripts/run_all.sh`
3. Connect each customer's Gmail: [docs/GMAIL.md](docs/GMAIL.md).
4. Run the two-customer demo with `scripts/demo.sh`, or try the endpoints in Swagger.

| | URL |
|---|---|
| **Swagger UI** (try every endpoint) | <http://localhost:8000/docs> |
| Demo UI (optional) | <http://localhost:8000/ui> |
| n8n (workflow + executions) | <http://localhost:5678> |
| Health check | <http://localhost:8000/healthz> |

Sample request (Customer A's key in the `X-API-Key` header):

```bash
curl -s -X POST localhost:8000/v1/analyses -H "X-API-Key: $KEY_A" -H 'Content-Type: application/json' -d '{
  "company":     {"name": "Plausible Analytics", "website": "https://plausible.io"},
  "competitors": [{"name": "Fathom Analytics", "website": "https://usefathom.com"},
                  {"name": "Simple Analytics", "website": "https://www.simpleanalytics.com"}],
  "priorities":  ["pricing", "positioning"],
  "recipient_email": "managerA@example.com"
}'
```

## Documentation

| Topic | Document |
|---|---|
| Setup by hand: environment variable names, database and n8n setup, API, sample customers | [docs/SETUP.md](docs/SETUP.md) |
| Email-account connection steps (Google Cloud + per customer), testing-mode limits | [docs/GMAIL.md](docs/GMAIL.md) |
| API endpoints, sample API requests, what the recipient gets, status tracking | [docs/API.md](docs/API.md) |
| Tests | [docs/TESTING.md](docs/TESTING.md) |
| Research sources, limitations, LLM options | [docs/RESEARCH.md](docs/RESEARCH.md) |
| Architecture, decisions, trade-offs, challenges | [docs/IMPLEMENTATION_NOTE.md](docs/IMPLEMENTATION_NOTE.md) |
| Requirements → implementation map, build log | [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md) |
| Diagrams (draw.io: architecture, request flow, n8n workflow, data model, Gmail flow) | [docs/diagrams/competitive-analysis.drawio](docs/diagrams/competitive-analysis.drawio) |
| Exported n8n workflows (credential names only, no secrets) | [n8n/workflows/](n8n/workflows/) |
