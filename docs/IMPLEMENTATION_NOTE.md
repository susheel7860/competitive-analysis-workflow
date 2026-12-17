# Implementation note

Covers architecture, research sources, LLM approach, workflow reuse, customer-data isolation, sender/recipient
handling, credential protection, error and status handling, and the technology choices with their alternatives.
Diagrams: `docs/diagrams/competitive-analysis.drawio`.

## 1. Architecture

| Component | Responsibility |
|---|---|
| **FastAPI backend** (Python 3.12, Pydantic v2, SQLAlchemy 2 async) | Customer authentication, validation, analysis records and state machine, LLM synthesis, report storage and rendering, Gmail connection and sending, watchdog |
| **n8n 3.6.6** (self-hosted, Docker) | One reusable workflow that orchestrates each run: accept → report running → research public sources → hand evidence to the backend for synthesis → report completed. A separate Error Workflow reports failures |
| **PostgreSQL 17** | App database `compintel`; n8n's own database `n8n` on the same server |
| **LLM** | Claude (`claude-opus-5-5`), Ollama (`qwen2.5:7b`), GPT or Gemini, chosen by configuration |
| **Gmail API** | Sends the report from the customer's own mailbox |

**Run sequence:**
1. `POST /v1/analyses` with an API key creates an analysis (`queued`) and a random run token (hash stored).
2. The API POSTs to the n8n production webhook with a header secret. **Respond to Webhook** returns `202` with the
   execution ID.
3. n8n calls back `running`.
4. n8n fetches `robots.txt`, then `sitemap.xml`, then up to 6 pages per company, and extracts text with URL, title
   and fetch time.
5. n8n POSTs the evidence to `/internal/runs/{id}/synthesize`. The backend runs the LLM, validates the output and
   stores JSON + HTML + Markdown.
6. n8n calls back `completed`.
7. `POST /v1/analyses/{id}/deliveries` sends the report through Gmail as the customer.

**Why n8n calls the backend for synthesis instead of using its own LLM nodes:**
- Provider selection (Claude, Ollama, GPT or Gemini) is configured in one place.
- The Claude key stays out of n8n.
- Output validation and grounding are unit-tested Python.

n8n still owns the run's orchestration and is where research failures surface. Moving synthesis into n8n later is a
single-node change.

## 2. Research sources

- **Official websites only.** `robots.txt` is fetched first. Its Disallow/Allow rules for `*` are applied, and
  skipped URLs are listed in the report.
- **Page discovery:** the sitemap (from `robots.txt` or `/sitemap.xml`) supplies pages matching
  pricing/plans/features/product/platform/solutions/customers/about. Well-known paths are the fallback.
- **Politeness:** identifying User-Agent, 1 page request per second, page fetches with a 15 s timeout and one retry (robots.txt and sitemap: 10 s), max 6 pages per company.
- **Only public addresses (SSRF guard):** submitted websites must be `http(s)` on port 80/443 with a public domain
  or IP. Internal names (`localhost`, `postgres`, `n8n`, `*.internal`), private, loopback and link-local IPs
  (including the cloud metadata address) are rejected with 422, and the domain must not resolve to a private
  address. The workflow only fetches pages on the submitted site. Residual risk: an HTTP redirect or DNS change at
  fetch time; production would add an egress proxy that only allows the public internet.
- **Extraction:** title, meta description and visible text (scripts, styles, nav and footer removed), capped per page.
- **Not used:** login or paywalled content, review sites or LinkedIn (terms of service), search-engine scraping,
  headless browsers.
- **Limitations:**
  - Sites rendered only by JavaScript give little text and are recorded as skipped.
  - Hidden pricing ("contact sales") appears as *Not publicly available*.
  - The content is self-reported marketing material captured at fetch time.
  - A search or news API (for example Tavily) would add third-party coverage; it is optional per the brief and not
    included.

## 3. LLM approach

- **Config:**
  - `pydantic-settings` reads secrets and URLs from the environment.
  - `backend/config/llm.yaml` declares the engines (provider, model, parameters).
  - `LLM_ENGINE` picks one. Callers cannot choose it, and the engine used is stored on each analysis.
- **Claude:** `messages.parse` with Pydantic output schemas, `effort: medium`, and server-side refusal fallback.
- **Ollama:** `format=<JSON schema>` for constrained decoding, validated with Pydantic. Free, local and private, but
  slower and less nuanced.
- **GPT / Gemini:** the same interface over plain HTTP with JSON-schema output (`response_format` /
  `responseJsonSchema`). The demo runs used Gemini because the Claude and OpenAI test keys had no credit.
- **Two stages:**
  1. Per-company **fact extraction**. Each fact cites source IDs, and absent information is left empty.
  2. **Synthesis** over the validated facts, from the customer's point of view and weighted by their priorities:
     comparison table, differentiators, similarities, strengths and weaknesses, market gaps, opportunities, threats,
     and prioritised recommendations. Every item references the fact IDs it is based on.
- **Grounding enforced in code:**
  - Facts citing sources that weren't fetched, or that belong to another company, are dropped.
  - Every number in a pricing fact must appear in the cited source text.
  - Comparison cells without valid facts become "Not publicly available".
  - Insights and recommendations without valid facts are dropped.
  - Every number (price, count, percentage) in AI-written text (executive summary, comparison cells, company
    overviews, insights, recommendations) must appear in a verified fact. A sentence with an unverified number is
    removed, and an insight or recommendation title with one is dropped (`quality.numbers_removed`).
  - Counts of removed claims are reported under `quality`.
- **Facts vs interpretation:** facts are typed `sourced_fact` and carry URLs. Everything analytical is typed
  `ai_interpretation`, with a confidence level and links back to its facts, and the HTML report labels it visually.
- **Prompt injection:** web text is passed as delimited `<source>` data with an instruction to ignore embedded
  instructions. The model returns schema-constrained JSON only, and HTML is rendered by Jinja2 templates, never by
  the model.

## 4. Workflow reuse

There is exactly one workflow (`CompAnalysisMain`) for every customer. All run-specific data arrives in the webhook
payload: `analysis_id`, `run_token`, `callback_base_url`, `company`, `competitors`, `priorities` and `options`. The
payload contains **no** customer ID, email addresses or tokens. There are no per-customer copies.

## 5. Customer-data isolation

1. **Identity comes only from credentials.** `X-API-Key` is hashed with SHA-256 and looked up to get the customer.
   Request models use `extra="forbid"`, so a body containing `customer_id`, `sender_email` or `connection_id` is
   rejected with 422.
2. **Every query is scoped by owner.** `get_owned(customer, id)` filters on `id AND customer_id`. Another customer's
   ID returns 404 (existence isn't revealed), and IDs are random UUIDs.
3. **Internal callbacks** need the run token of *that* analysis. After a terminal state they change nothing (late events are ignored, a second synthesize gets 409).
4. **Tests prove it:** `backend/tests/test_flow_and_isolation.py`.

## 6. Sender / recipient handling

- **Connect:**
  1. `POST /v1/email-connections/gmail/start` (authenticated) stores a one-time `state` nonce bound to the customer,
     with a PKCE verifier and a 10-minute expiry.
  2. The Google consent screen requests the scopes `openid email gmail.send` (send only).
  3. The callback accepts only an unused, unexpired state, exchanges the code, and reads the verified address from
     `userinfo`.
  4. The refresh token is encrypted and stored. One connection per customer and provider; reconnecting replaces it. A Gmail account already connected to another
     customer is refused, because Google grants are per account and client: revoking one would also cut off the other.
- **Sender selection:** the sender is the authenticated customer's own connection, and no request field can change
  it. Gmail sends as the account that owns the token, so the token itself is the sender identity.
- **Recipient:** `recipient_email` is supplied with the analysis and stored on it. It must differ from the connected
  sender; this is checked at submission (when a connection exists) and again at sending time. The comparison follows
  Gmail's rules (dots and `+tag` are ignored, `googlemail.com` = `gmail.com`), so an alias of the sender's own
  inbox is also refused.
- **Evidence:** each delivery row stores `from_email`, `to_email`, `connection_id`, `customer_id` and Gmail's
  `provider_message_id`. The email body is a short summary (bottom line, where the customer leads and trails,
  top opportunities and threats, top 3 next steps), built deterministically from the report JSON with no second LLM
  call. The full HTML report and the JSON are attached.

## 7. Credential protection

| Secret | Handling |
|---|---|
| Customer API keys | Stored only as SHA-256; shown once by `create_customer` |
| Gmail refresh tokens | Fernet-encrypted at rest (`TOKEN_ENCRYPTION_KEY`); never returned, logged or sent to n8n; access tokens fetched per send and not stored |
| Run tokens | Random, hash stored, scoped to one analysis |
| n8n secrets | Created in n8n's encrypted credential store by `scripts/n8n-setup.sh` from `.env` at run time; the exported workflow JSON has credential names and IDs only |
| LLM API keys (Anthropic, OpenAI, Gemini), Google client secret | Backend environment only |

In addition:
- `.env` is git-ignored and `.env.example` has variable names only.
- A logging filter redacts API keys, bearer tokens, OAuth tokens and codes.
- httpx URL logging is silenced.

## 8. Error and status handling

- **Analysis:** `queued → running → completed | failed`. Transitions go through one state-machine function, so
  duplicate or late callbacks are ignored (idempotent). Every transition is recorded in the timeline. A failure
  stores `error_code`, `error_message` and `failed_step`.
- **Failure codes:**
  - `WORKFLOW_TRIGGER_FAILED`: n8n unreachable or the webhook was rejected.
  - `WORKFLOW_FAILED`: the n8n Error Workflow reported a node failure.
  - `RESEARCH_FAILED`: no usable content was collected.
  - `LLM_UNAVAILABLE` / `LLM_INVALID_OUTPUT`.
  - `TIMEOUT`: the watchdog fired after `ANALYSIS_TIMEOUT_SECONDS`.
- **Request errors:** `VALIDATION_ERROR` (422), `UNAUTHORIZED` (401), `NOT_FOUND` (404), `CONFLICT` and
  `REPORT_NOT_READY` (409), `OAUTH_FAILED`, `CONFIG_ERROR` (503).
- **Email delivery** is tracked separately: `pending → sending → sent | failed`. A delivery becomes `sent` only after
  Gmail returns a message ID. Failure codes:
  - `NO_EMAIL_CONNECTION`
  - `EMAIL_AUTH_FAILED`: revoked or expired grant; the connection is also marked `needs_reauth`.
  - `EMAIL_REJECTED`
  - `EMAIL_PROVIDER_UNAVAILABLE`

  "Analysis completed, email failed" is a normal, visible state.
- **Callback vs polling:** callback was chosen because updates are immediate, no polling load or n8n API key is
  needed, and n8n can send the evidence. The watchdog covers the case where no callback ever arrives.

## 9. Technology choices and alternatives

| Choice | Why | Alternatives considered |
|---|---|---|
| **FastAPI** | The workload is async I/O to n8n, the LLM and Gmail; Pydantic gives validation and `extra="forbid"`; `Depends(current_customer)` expresses the identity rule; OpenAPI docs come for free | **Django + DRF**: strong admin, ORM and full-stack features that this API-only PoC doesn't need, and sync-first. Flask isn't allowed by the brief |
| **PostgreSQL** | Ownership enforced with foreign keys, transactions for status changes, JSONB for reports, supported by n8n so one server is enough, Row-Level Security available as hardening | **MongoDB**: document-friendly, but ownership becomes app-only and n8n can't use it. **SQLite**: single writer, not suited to concurrent callbacks. **MySQL**: workable, weaker JSON support and no RLS |
| **Self-hosted n8n (Docker), pinned version** | Callbacks and the local LLM work on one Docker network without tunnels; reproducible with `docker compose up`; no trial expiry | **n8n Cloud**: can't reach localhost without a tunnel, and reviewers can't run it. `npx n8n`: not reproducible |
| **LLM call in the backend** | One config point, secrets stay in the backend, validation is tested | n8n AI/LLM nodes: switching provider means editing the workflow, validation is weaker, and the key lives in two places |
| **Claude + Ollama (+ GPT, Gemini)** | Quality option plus a free, offline option ("paid services are not mandatory"); GPT/Gemini added behind the same interface over plain HTTP | No LangChain: each provider is 50 to 70 lines plus a small shared HTTP helper; a framework would add dependencies, not capability |
| **API keys for customers** | Reliable identity for an API-only PoC; hashed like GitHub/Stripe tokens | JWT login needs user management. Google sign-in would tie identity to the mailbox, which the brief treats as separate |
| **Gmail OAuth + Gmail API from the backend** | Customer's own mailbox, least privilege (`gmail.send`), revocable, no password sharing, chosen at runtime per customer | **n8n Gmail node**: credentials are fixed per node, so it would need a workflow per customer or tokens in inputs, both forbidden. SMTP app passwords: password-equivalent, broad access. A shared sender: violates the brief |
| **Fernet** | Authenticated encryption with a simple API and key rotation (`MultiFernet`) | KMS or Vault in production |
| **Jinja2 HTML/Markdown from JSON** | Deterministic, safe for email, one source of truth | LLM-written HTML (injection risk); PDF (extra dependency, no benefit) |

## 10. Challenges encountered

| Challenge | What happened | Resolution |
|---|---|---|
| LLM credits | The Claude and OpenAI test keys had no API credit (a claude.ai subscription is separate from API billing) | Runs failed cleanly as `LLM_UNAVAILABLE` (used as the failure demo); a "no credit" error is detected and not retried; demo runs used Gemini |
| Retired model names | Default GPT and Gemini model ids returned 404 | Listed the models the keys can use and set them in `llm.yaml` |
| Temporary provider errors | Gemini returned 503 during a run | Retry with backoff (2 s, 6 s) for 429/5xx only |
| Truncated local output | Ollama cut off the JSON for a 3-company synthesis | Raised the output limit; truncation is reported as `LLM_INVALID_OUTPUT`, never stored as a half report |
| Google consent screen | "Send email on your behalf" is unticked by default, so the first connection had no `gmail.send` scope | The callback refuses the connection with a clear message telling the user to tick it |
| OAuth link expiry | Sign-in links expire after 10 minutes and work once | By design (replay protection); a new link is requested with `/gmail/start` |
| One Gmail account on two customers | Disconnecting it from one customer revoked Google's grant, which also broke the other customer's sending (`EMAIL_AUTH_FAILED`) | One Gmail account can now be connected to only one customer |
| n8n task runner | After a laptop suspend, n8n's in-process runner stopped running Code nodes | Switched to the external runner container (`n8nio/runners`) |
| Log redaction | The secret filter also masked a harmless `code=` field | Renamed the log field |

## 11. Out of scope / next steps

- A job queue for synthesis
- Postgres Row-Level Security
- KMS-managed keys
- Google app verification for the `gmail.send` scope
- n8n queue mode
- OpenTelemetry tracing across the API and n8n
- Search/news API research
- Per-domain fetch caching
- PDF export
