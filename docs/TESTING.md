# Tests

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
