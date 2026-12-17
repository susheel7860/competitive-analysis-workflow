# Walkthrough: goal, objectives, and what was built step by step (and why)

## 1. Goal

Build a working proof of concept in which a customer submits their company and two competitors. The system:
- researches public information;
- compares the three companies with an LLM;
- produces an evidence-backed report;
- emails it **from the customer's own connected email account** to a **separate recipient**.

The use case exists to show two capabilities:
1. **Backend ↔ n8n integration**: a Python backend triggers one reusable n8n workflow and tracks its status and result.
2. **Customer-specific third-party account integration**: each customer's own mailbox is used as the sender, with
   strict separation between customers.

## 2. Objectives (from the brief) → where each is met

| # | Objective from the brief | Where it is met |
|---|---|---|
| 1 | FastAPI/Django endpoints: submit, status/result, request email delivery, connect email account | `backend/app/routers/analyses.py`, `email_connections.py` |
| 1 | Request fields: company name, website/description, 2 competitors with websites, optional priorities, recipient email | `AnalysisCreate` in `backend/app/schemas.py` |
| 1 | Reliably identify the customer; never trust a caller-supplied customer ID | API key → hash lookup (`deps.py`); `extra="forbid"` on request bodies |
| 1 | Validate, create the record, trigger the same n8n workflow | `services/analyses.py` → `services/n8n_client.py` |
| 1 | Track queued / running / completed / failed; explain callback vs polling | State machine in `services/analyses.py`; callbacks in `routers/internal.py`; watchdog in `services/watchdog.py` |
| 2 | n8n gathers public information, keeps source URLs, respects robots.txt and access rules | `n8n/workflows/competitive-analysis.json` (robots.txt → sitemap → pages → text + URL) |
| 3 | Compare across the required dimensions; mark unverifiable data "unavailable" | `report_schema.py` (6 dimensions + strengths/weaknesses), `services/synthesis.py` |
| 4 | LLM synthesis beyond summaries; facts kept separate from interpretation; URLs for claims | Two-stage prompts + code-level grounding in `services/synthesis.py` |
| 5 | Report: executive summary, comparison table, profiles, differentiators, strengths/weaknesses, opportunities/threats, prioritised recommendations; JSON + readable format | `templates/report.html.j2`, `report.md.j2`; `/report.json`, `/report.html`, `/report.md` |
| 6 | Customers A and B through the same backend and workflow; each sees only their own report | One workflow ID; owner-scoped queries; tests in `tests/test_flow_and_isolation.py` |
| 7 | Each customer connects their own Gmail; FROM own account TO a separate recipient; protect credentials | `services/email/*` (OAuth + PKCE + state, Fernet-encrypted refresh token, sender chosen from the authenticated customer) |
| 8 | A demonstrated failure with a useful status; analysis status separate from email status | Error codes and failure tests; separate `email_deliveries` table and status |
| - | README, exported workflow JSON, implementation note | `README.md` + `docs/SETUP.md`, `GMAIL.md`, `API.md`, `TESTING.md`, `RESEARCH.md`; `n8n/workflows/*.json`; `docs/IMPLEMENTATION_NOTE.md` |

Kept out of scope, as the brief says: billing, roles, continuous monitoring, production deployment, a full frontend
(only a small optional page at `/ui`), and paid research APIs.

## 3. What was done, step by step, and why

**Step 1: Read the brief and fix the scope.**
Two capabilities carry most of the score: n8n integration (25%) and per-customer email with isolation (30%).
*Why:* everything else is built to serve those two.

**Step 2: Choose the stack.**
- FastAPI, because the work is async I/O and Pydantic validation is built in.
- PostgreSQL, because foreign keys enforce ownership and n8n can share the server.
- n8n 3.6.6 self-hosted in Docker, so callbacks need no tunnel and the stack is reproducible.
- Claude, GPT, Gemini or Ollama, chosen by config.
- Gmail OAuth for sending.

*Why:* each choice maps to a requirement. Alternatives are compared in `IMPLEMENTATION_NOTE.md` §9.

**Step 3: Design the trust boundaries first.**
The backend holds identity, secrets and data. n8n gets only run data: analysis ID, a one-time run token, and the
company inputs.
*Why:* the brief forbids secrets in workflow inputs, and isolation depends on n8n never knowing which customer or
mailbox is involved.

**Step 4: Data model.**
Tables: customers, email_connections (encrypted token), oauth_states, analyses, analysis_events, reports,
email_deliveries. Every customer-owned row has `customer_id`.
*Why:* ownership is checked in every query, and analysis status and email status live in separate tables.

**Step 5: Customer authentication.**
Each customer has an API key, stored only as SHA-256. One dependency resolves the customer, and request bodies reject
unknown fields.
*Why:* "do not rely on an unverified customer ID".

**Step 6: Analysis lifecycle.**
1. `POST /v1/analyses` validates the request.
2. It stores the analysis as `queued` with a hashed run token.
3. It triggers the n8n webhook with a header secret.
4. It stores the n8n execution ID.

Status changes go through one state-machine function.
*Why:* a single place for transitions makes duplicate or late callbacks harmless.

**Step 7: The n8n workflow (one, reusable).**
Webhook (header auth) → respond `202` → callback `running` → robots.txt → sitemap → choose pages → fetch at 1
request/second → extract text with URL and time → send evidence to the backend → callback `completed`. A separate
Error Workflow reports any failed node.
*Why:* the research happens in n8n as the brief asks, and failures are reported instead of silently hanging.

**Step 8: Status tracking.**
n8n pushes callbacks using the per-analysis run token, and a watchdog fails runs that stop reporting.
*Why:* immediate updates without polling, plus a safety net for lost callbacks.

**Step 9: LLM layer.**
`config/llm.yaml` declares the engines and `LLM_ENGINE` selects one. Claude uses schema-constrained `messages.parse`;
Ollama uses JSON-schema `format`; GPT and Gemini (added later) use their JSON-schema response options over plain HTTP.
*Why:* switching providers is a config change, and the second engine is free and local.

**Step 10: Grounded analysis.**
Stage 1 extracts facts that cite source IDs. Stage 2 compares and interprets, citing fact IDs. Code then removes
unsupported facts, prices not found in the source text, and insights without support. Empty cells become "Not
publicly available".
*Why:* "do not invent prices, features…" is enforced by code, not left to the model.

**Step 11: Report rendering.**
The JSON is the source of truth. HTML and Markdown come from Jinja2 templates, with facts and AI interpretation
visibly separated.
*Why:* deterministic, safe for email, and every claim links to its source.

**Step 12: Email connection.**
1. An authenticated call to `/gmail/start` creates a one-time state bound to the customer, with PKCE.
2. Google consent requests the `gmail.send` scope.
3. The callback accepts only a valid state, encrypts the refresh token and stores the verified address.

*Why:* the browser callback carries no API key, so the state record is the only safe link to the customer.

**Step 13: Delivery.**
`POST /deliveries` takes no body. The sender is the caller's own connection and the recipient is the one stored on
the analysis; they must differ. The delivery is marked `sent` only once Gmail returns a message ID. Otherwise it is
`failed` with a code such as `EMAIL_AUTH_FAILED`.
*Why:* this is the brief's FROM/TO rule, and email failures never hide a completed analysis.

**Step 14: Credential protection.**
- Hashed keys and tokens; Fernet encryption at rest.
- A log-redaction filter.
- n8n credentials created from `.env` at setup time, so the exported workflows contain names only.
- `.env` is git-ignored.

**Step 15: Tests.**
50 pytest tests cover the full flow (with fakes), isolation, the FROM/TO rule, failure states and grounding.
*Why:* they make the isolation claims provable during the walkthrough.

**Step 16: Real stack verification.**
Postgres, n8n and the API were run together against real websites. Issues found and fixed:
- n8n 3.x Code nodes have no `URL` global → added small parsing helpers.
- The Error Workflow must be *published* to run → the setup script publishes it.
- n8n 3.6 prefers Postgres 17 → upgraded.
- Late results after a timeout must not be stored → the synthesis endpoint now re-checks status.
- After the laptop suspended, n8n's in-process task runner stopped accepting Code-node tasks → switched to the
  officially recommended **external task-runner container** (`n8nio/runners`), kept warm.
- Ollama on the GPU also hung after the suspend → restarting the service fixes it.
- The Claude and OpenAI keys had no API credit → the failure is reported as `LLM_UNAVAILABLE` and not retried;
  GPT and Gemini providers were added and the demo ran on Gemini.
- Google's consent screen leaves "Send email on your behalf" unticked → a clear error asks the user to tick it.
- One Gmail account connected to two customers: disconnecting one revoked both → one account per customer.

**Step 17: Review against the brief.**
A final pass compared the build with every line of the brief and fixed what could be wrong:
- The email body is now a short summary (bottom line, where you lead and trail, threats, next steps) with the full
  report attached; `GET /v1/analyses/{id}/summary` returns the same summary.
- Numbers in AI-written text must appear in verified facts, not only numbers in pricing facts.
- Websites pointing at internal addresses are rejected (SSRF guard), because n8n fetches them from inside the network.
- A Gmail alias of the sender's own inbox is no longer accepted as the recipient.

**Step 18: Documentation and run scripts.**
- `README.md`: quick start (one script), Swagger and a documentation index. Topic docs in `docs/`: `SETUP.md` (environment variable names, database and n8n), `GMAIL.md` (connection steps), `API.md` (endpoints, sample requests, status tracking), `TESTING.md`, `RESEARCH.md`.
- `IMPLEMENTATION_NOTE.md`: design and alternatives.
- draw.io diagrams.
- `scripts/run_all.sh`: one-command start.
- `scripts/demo.sh`: two-customer demo.

## 4. How to run

```bash
# 1) Start everything (creates .env with generated secrets on first run)
./scripts/run_all.sh --create-customers        # prints Customer A / B API keys once - save them

# 2) Configure the LLM and Google in .env:
#    LLM_ENGINE=gemini + GEMINI_API_KEY=...  (or claude/gpt with their key, or ollama with `ollama pull qwen2.5:7b`)
#    GOOGLE_CLIENT_ID=... GOOGLE_CLIENT_SECRET=...   (docs/GMAIL.md)
./scripts/run_all.sh --stop && ./scripts/run_all.sh

# 3) Connect each customer's Gmail (open the returned URL in a browser, sign in as that customer's sender account)
curl -s -X POST localhost:8000/v1/email-connections/gmail/start -H "X-API-Key: $KEY_A"
curl -s -X POST localhost:8000/v1/email-connections/gmail/start -H "X-API-Key: $KEY_B"

# 4) Two-customer demo: submit, wait, isolation checks, deliveries
KEY_A=... KEY_B=... RCPT_A=managerA@example.com RCPT_B=managerB@example.com ./scripts/demo.sh

# 5) Tests
cd backend && ../.venv/bin/python -m pytest -q
```

**Timing:**
- Research: about 20–30 s per analysis.
- Synthesis with Claude: about 1–2 min.
- Synthesis with local Ollama (7B): about 3–5 min per analysis, and runs queue on one GPU.
