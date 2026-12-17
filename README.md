# Competitive Analysis Workflow - FastAPI + n8n + LLM + per-customer Gmail

A proof of concept for the brief. A customer submits their company and two competitors. A **reusable n8n
workflow** researches public websites and keeps source URLs. An **LLM** (Claude, GPT, Gemini or a local Ollama model,
chosen by config) produces an evidence-backed comparison with insights and recommendations. The report is then **emailed
from that customer's own connected Gmail account** to a separate recipient chosen for the analysis.

- Architecture, decisions and trade-offs: [`docs/IMPLEMENTATION_NOTE.md`](docs/IMPLEMENTATION_NOTE.md)
- Diagrams (draw.io, 5 pages: architecture, request flow, n8n workflow, data model, Gmail flow): [`docs/diagrams/competitive-analysis.drawio`](docs/diagrams/competitive-analysis.drawio)

```
Customer (X-API-Key) ──► FastAPI ──webhook──► n8n "Competitive Analysis (reusable)"
                           ▲   │                 │  robots.txt → sitemap → pages → text + URLs
                           │   │◄──callbacks─────┘  (Bearer run-token, scoped to one analysis)
                           │   ├──► LLM (Claude|GPT|Gemini|Ollama) → grounded JSON report → HTML / Markdown
                           │   └──► Gmail API: FROM customer's own account → TO analysis recipient
                       PostgreSQL (app DB + n8n DB)
```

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
- For email: a Google Cloud project with an OAuth client (steps below), and two Gmail accounts plus two recipient
  inboxes that you control.

## Quick start

```bash
./scripts/run_all.sh --create-customers   # .env (generated secrets) → Postgres + n8n + runner → workflows → API
```
Then set `LLM_ENGINE` and its key (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or `GEMINI_API_KEY`; none for `ollama`)
and the Google OAuth client in `.env`, run
`./scripts/run_all.sh --stop && ./scripts/run_all.sh`, and continue at step 5 below. The manual steps follow.

## Setup

### 1. Environment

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

### 2. Database and n8n

```bash
docker compose up -d postgres n8n n8n-runners   # Postgres 17 (DBs: compintel + n8n), n8n on http://localhost:5678
./scripts/n8n-setup.sh                   # credentials from .env → n8n (encrypted), import + publish workflows
```

On first visit, open <http://localhost:5678> and create the n8n owner account to see the workflow and its executions.
The workflow export contains **credential names and IDs only - no secret values**.

**Why PostgreSQL?** Isolation depends on ownership (customer → analysis → report → email connection → delivery),
which foreign keys enforce. Transactions keep status changes consistent, and JSONB stores the structured report.
n8n uses the same server (separate database). Details: implementation note §3.

### 3. API

```bash
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
.venv/bin/uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port 8000
# or fully in Docker: set N8N_CALLBACK_BASE_URL=http://api:8000 in .env, then
# docker compose --profile full up -d --build
```

Swagger UI: <http://localhost:8000/docs>. Demo UI (optional): <http://localhost:8000/ui>. Health check: `GET /healthz`.

### 4. Create the two sample customers

```bash
cd backend && set -a && source ../.env && set +a
../.venv/bin/python -m app.scripts.create_customer --name "Customer A"   # prints api_key once
../.venv/bin/python -m app.scripts.create_customer --name "Customer B"
```

Only a SHA-256 hash of each key is stored.

### 5. Connect each customer's Gmail (sender account)

**Google Cloud (one-time):**
1. Create a project → *APIs & Services* → enable the **Gmail API**.
2. *OAuth consent screen* → External, publishing status **Testing** → add both sender Gmail accounts as **test users**.
3. *Credentials* → *Create OAuth client ID* → **Web application** → authorised redirect URI:
   `http://localhost:8000/v1/email-connections/gmail/callback` → put the client ID/secret in `.env`.

**Per customer:**
```bash
curl -s -X POST localhost:8000/v1/email-connections/gmail/start -H "X-API-Key: $KEY_A"
# open "authorization_url" in a browser, sign in as the sender Gmail for Customer A, approve
curl -s localhost:8000/v1/email-connections -H "X-API-Key: $KEY_A"     # → sender.a@example.com, active
```
Repeat for Customer B with B's key and B's Gmail account. One Gmail account can be connected to only one customer;
connecting it to a second customer is refused (Google grants are per account and client, so sharing one would let
a disconnect on one customer break the other).

**Scopes:** `openid email gmail.send`. The API can only send mail, never read it.

**Google testing-mode limits:**
- Only listed test users can connect.
- Users see an "unverified app" screen; choose *Advanced → continue*.
- Refresh tokens expire after **7 days**. An expired token shows up as delivery `failed / EMAIL_AUTH_FAILED` and the
  connection is marked `needs_reauth`; reconnect to fix it.

**Limitations encountered while testing:**
- On the consent screen, **"Send email on your behalf" is unticked by default**. Without it Google grants no
  `gmail.send` scope, and the connection is refused with a message asking you to tick it and connect again.
- Sign-in links expire after 10 minutes and work only once; request a new one with `/gmail/start`.
- Google grants access per Google account and OAuth client. When one Gmail account was connected to two customers,
  disconnecting it from one also cut off the other, so one Gmail account can now belong to only one customer.

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/me` | Customer resolved from the API key + its email connections |
| `POST` | `/v1/email-connections/gmail/start` | Start Gmail OAuth (returns consent URL bound to this customer) |
| `GET` | `/v1/email-connections/gmail/callback` | OAuth redirect target (browser) |
| `GET` / `DELETE` | `/v1/email-connections[/{id}]` | List / disconnect (`204`) my connections (tokens are never returned) |
| `POST` | `/v1/analyses` | Submit an analysis → `202 queued` |
| `GET` | `/v1/analyses` | List my analyses |
| `GET` | `/v1/analyses/{id}` | Status, timeline, error, latest delivery and report JSON when completed |
| `GET` | `/v1/analyses/{id}/summary` | Short summary: bottom line, where you lead / trail, opportunities, threats, top 3 next steps |
| `GET` | `/v1/analyses/{id}/report.html` · `.md` · `.json` | Full readable / structured report |
| `POST` | `/v1/analyses/{id}/deliveries` | Email the report → `201` (sender = my connection, recipient = analysis recipient); `409` if the report is not ready |
| `GET` | `/v1/analyses/{id}/deliveries` | Delivery history |
| `POST` | `/internal/runs/{id}/events` · `/synthesize` | n8n → API (Bearer run token) |
| `POST` | `/internal/n8n/execution-failed` | n8n Error Workflow → API (shared header secret) |

All errors use `{"error": {"code", "message", "details"}}`. Another customer's resource returns **404**.

### Sample requests

```bash
KEY_A=ca_...   # from create_customer
curl -s -X POST localhost:8000/v1/analyses -H "X-API-Key: $KEY_A" -H 'Content-Type: application/json' -d '{
  "company":     {"name": "Plausible Analytics", "website": "https://plausible.io"},
  "competitors": [{"name": "Fathom Analytics", "website": "https://usefathom.com"},
                  {"name": "Simple Analytics", "website": "https://www.simpleanalytics.com"}],
  "priorities":  ["pricing", "positioning"],
  "recipient_email": "managerA@example.com"
}'
curl -s localhost:8000/v1/analyses/$ID -H "X-API-Key: $KEY_A"              # queued → running → completed
curl -s localhost:8000/v1/analyses/$ID/report.html -H "X-API-Key: $KEY_A" > report.html
curl -s -X POST localhost:8000/v1/analyses/$ID/deliveries -H "X-API-Key: $KEY_A"   # → status "sent" + Gmail id
```

**What the recipient gets:** the email body is the short summary (about one screen), built from the report JSON in
code with no extra LLM call, so it can only repeat what the cited report says. The full HTML report and the JSON are
attached.

`scripts/demo.sh` runs the full two-customer scenario, including the isolation checks.

## Status tracking: callback, with a watchdog as safety net

The API triggers the workflow's production webhook. The **Respond to Webhook** node immediately returns the n8n
execution ID, and the workflow then **calls back**: `running` → evidence for synthesis → `completed`. Each call
carries a per-analysis **run token**; only its hash is stored, and it is useless for any other analysis. After the run
ends, late callbacks are accepted but ignored. If a node fails, the n8n **Error Workflow** reports the node and message. If no callback ever arrives (n8n
crash), a **watchdog** marks the run `failed / TIMEOUT`. Callbacks give immediate status without polling, and the
watchdog covers a lost callback.

States: analysis `queued → running → completed | failed`, and email delivery `pending → sending → sent | failed`,
tracked **separately**. An email is `sent` only after Gmail returns a message ID.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest -q
```

The tests cover:
- the full flow with fake n8n, LLM and Gmail;
- isolation: A cannot read, list or deliver B's analysis; `customer_id` or `sender_email` in a body is rejected; a
  run token is scoped to one analysis;
- each customer's email is sent with their own token;
- failure states: n8n down, LLM down, Gmail auth revoked, Error Workflow callback;
- one Gmail account cannot be connected to two customers;
- LLM providers (GPT, Gemini) against mocked HTTP: success, truncation, refusal, auth and no-credit errors, retry;
- grounding: invented sources and prices are dropped, cells without facts become "Not publicly available", and
  numbers in AI-written text (summary, insights) must appear in verified facts;
- the short summary endpoint and the summary email body;
- websites pointing at internal addresses (localhost, private IPs, Docker service names, metadata IP) are rejected;
- a Gmail alias of the sender's own inbox (dots, `+tag`) is not accepted as the recipient;
- log redaction.

## Research sources and limitations

- **Sources:** each company's official website.
  - `robots.txt` is fetched first; disallowed paths are skipped and listed in the report.
  - `sitemap.xml` is used to find pricing, feature, product, about and customer pages; well-known paths are tried
    when there is no sitemap.
  - Requests use an identifying User-Agent and are limited to 1 page request per second overall, up to 6 pages per company.
- **Only public addresses:** websites pointing at internal names, private or loopback IPs, or non-standard ports
  are rejected (SSRF guard).
- **Not used:** logins, paywalls, scraping review sites or LinkedIn, headless browsers, search engine scraping.
- **Limitations:**
  - Pages rendered only by JavaScript give little text and are recorded as skipped.
  - Many companies hide pricing ("contact sales"), so pricing is shown as *Not publicly available*.
  - The content is self-reported by each company and reflects the moment it was fetched.
  - A search or news API (for example Tavily) would add third-party coverage; it is not required and not included.
- **LLM:**
  - Claude (`claude-opus-5-5`, schema-constrained output) is the quality option.
  - GPT (`gpt-5.4-mini`) and Gemini (`gemini-3.5-flash`) use the same interface over plain HTTP with JSON-schema
    output. The demo runs used Gemini.
  - Ollama `qwen2.5:7b` is free and offline, but slower and less nuanced.
  - Every factual claim must cite fetched sources, and prices must appear in the cited text. This is checked in
    code, and anything unsupported is removed.
