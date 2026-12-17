# API

Interactive docs (Swagger UI): <http://localhost:8000/docs>.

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

## Sample requests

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
