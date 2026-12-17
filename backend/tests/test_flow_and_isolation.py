"""End-to-end (n8n, LLM and Gmail faked) + customer isolation guarantees."""

from __future__ import annotations

import pytest

from app.services.email import gmail

from .conftest import analysis_body, evidence



def H(key: str) -> dict:
    return {"X-API-Key": key}


async def _run_to_completion(client, fake_n8n, key: str, **body_kw) -> str:
    r = await client.post("/v1/analyses", json=analysis_body(**body_kw), headers=H(key))
    assert r.status_code == 202, r.text
    aid = r.json()["id"]
    token = fake_n8n[-1]["run_token"]
    auth = {"Authorization": f"Bearer {token}"}
    assert (await client.post(f"/internal/runs/{aid}/events", json={"status": "running"}, headers=auth)).status_code == 200
    r = await client.post(f"/internal/runs/{aid}/synthesize", json=evidence(), headers=auth)
    assert r.status_code == 200, r.text
    r = await client.post(f"/internal/runs/{aid}/events", json={"status": "completed"}, headers=auth)
    assert r.json()["status"] == "completed"
    return aid


async def test_requires_api_key(client, customers):
    r = await client.get("/v1/analyses")
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"
    assert (await client.get("/v1/analyses", headers=H("ca_wrong"))).status_code == 401


async def test_full_flow_and_status(client, customers, fake_n8n):
    _, key_a = customers["A"]
    aid = await _run_to_completion(client, fake_n8n, key_a)
    r = await client.get(f"/v1/analyses/{aid}", headers=H(key_a))
    body = r.json()
    assert body["status"] == "completed"
    assert [e["to_status"] for e in body["timeline"]] == ["queued", "running", "completed"]
    assert body["report"]["comparison_table"][0]["cells"]["customer"]["status"] == "verified"
    for path in ("report.html", "report.md", "report.json"):
        assert (await client.get(f"/v1/analyses/{aid}/{path}", headers=H(key_a))).status_code == 200


async def test_workflow_payload_contains_no_customer_secrets(client, customers, fake_n8n):
    customer_a, key_a = customers["A"]
    await client.post("/v1/analyses", json=analysis_body(), headers=H(key_a))
    payload = str(fake_n8n[-1])
    for forbidden in (str(customer_a.id), "manager.a@example.com", "sender.a@example.com", key_a, "refresh-"):
        assert forbidden not in payload


async def test_same_workflow_for_both_customers(client, customers, fake_n8n):
    await client.post("/v1/analyses", json=analysis_body("Acme"), headers=H(customers["A"][1]))
    await client.post("/v1/analyses", json=analysis_body("Beta Co", "manager.b@example.com"),
                      headers=H(customers["B"][1]))
    assert len(fake_n8n) == 2 and fake_n8n[0]["company"]["name"] == "Acme" and fake_n8n[1]["company"]["name"] == "Beta Co"


async def test_customer_a_cannot_access_customer_b(client, customers, fake_n8n):
    key_a, key_b = customers["A"][1], customers["B"][1]
    b_id = await _run_to_completion(client, fake_n8n, key_b, company="Beta Co", recipient="manager.b@example.com")
    for path in ("", "/report.html", "/report.md", "/report.json", "/deliveries"):
        r = await client.get(f"/v1/analyses/{b_id}{path}", headers=H(key_a))
        assert r.status_code == 404, path
    r = await client.post(f"/v1/analyses/{b_id}/deliveries", headers=H(key_a))
    assert r.status_code == 404
    listed = (await client.get("/v1/analyses", headers=H(key_a))).json()
    assert all(item["id"] != b_id for item in listed)
    conns = (await client.get("/v1/email-connections", headers=H(key_a))).json()
    assert [c["email_address"] for c in conns] == ["sender.a@example.com"]


async def test_caller_cannot_choose_customer_or_sender(client, customers, fake_n8n):
    key_a = customers["A"][1]
    body = analysis_body() | {"customer_id": str(customers["B"][0].id)}
    assert (await client.post("/v1/analyses", json=body, headers=H(key_a))).status_code == 422
    aid = await _run_to_completion(client, fake_n8n, key_a)
    r = await client.post(f"/v1/analyses/{aid}/deliveries", json={"sender_email": "sender.b@example.com"},
                          headers=H(key_a))
    assert r.status_code == 422


async def test_recipient_must_differ_from_sender(client, customers):
    r = await client.post("/v1/analyses", json=analysis_body(recipient="sender.a@example.com"),
                          headers=H(customers["A"][1]))
    assert r.status_code == 422


async def test_run_token_is_scoped_to_one_analysis(client, customers, fake_n8n):
    await client.post("/v1/analyses", json=analysis_body(), headers=H(customers["A"][1]))
    token_a = fake_n8n[-1]["run_token"]
    r = await client.post("/v1/analyses", json=analysis_body("Beta", "manager.b@example.com"),
                          headers=H(customers["B"][1]))
    b_id = r.json()["id"]
    r = await client.post(f"/internal/runs/{b_id}/events", json={"status": "failed"},
                          headers={"Authorization": f"Bearer {token_a}"})
    assert r.status_code == 401


async def test_email_sent_from_each_customers_own_account(client, customers, fake_n8n, monkeypatch):
    sent: list[dict] = []

    async def fake_refresh(refresh_token):
        return f"access-for-{refresh_token}"

    async def fake_send(access_token, raw):
        sent.append({"access_token": access_token, "raw": raw})
        return f"gmail-{len(sent)}"

    monkeypatch.setattr(gmail, "access_token_from_refresh", fake_refresh)
    monkeypatch.setattr(gmail, "send_raw", fake_send)

    a_id = await _run_to_completion(client, fake_n8n, customers["A"][1])
    b_id = await _run_to_completion(client, fake_n8n, customers["B"][1], company="Beta", recipient="manager.b@example.com")
    da = (await client.post(f"/v1/analyses/{a_id}/deliveries", headers=H(customers["A"][1]))).json()
    db = (await client.post(f"/v1/analyses/{b_id}/deliveries", headers=H(customers["B"][1]))).json()
    assert (da["status"], da["from_email"], da["to_email"]) == ("sent", "sender.a@example.com", "manager.a@example.com")
    assert (db["status"], db["from_email"], db["to_email"]) == ("sent", "sender.b@example.com", "manager.b@example.com")
    assert sent[0]["access_token"] == "access-for-refresh-Customer A"
    assert sent[1]["access_token"] == "access-for-refresh-Customer B"


async def test_email_auth_failure_is_not_reported_as_sent(client, customers, fake_n8n, monkeypatch):
    async def revoked(refresh_token):
        raise gmail.GmailAuthError("Gmail authorisation is no longer valid (invalid_grant)")

    monkeypatch.setattr(gmail, "access_token_from_refresh", revoked)
    key_a = customers["A"][1]
    aid = await _run_to_completion(client, fake_n8n, key_a)
    d = (await client.post(f"/v1/analyses/{aid}/deliveries", headers=H(key_a))).json()
    assert d["status"] == "failed" and d["error"]["code"] == "EMAIL_AUTH_FAILED" and d["sent_at"] is None
    a = (await client.get(f"/v1/analyses/{aid}", headers=H(key_a))).json()
    assert a["status"] == "completed" and a["latest_delivery"]["status"] == "failed"
    conns = (await client.get("/v1/email-connections", headers=H(key_a))).json()
    assert conns[0]["status"] == "needs_reauth"


async def test_delivery_before_report_ready(client, customers):
    key_a = customers["A"][1]
    aid = (await client.post("/v1/analyses", json=analysis_body(), headers=H(key_a))).json()["id"]
    r = await client.post(f"/v1/analyses/{aid}/deliveries", headers=H(key_a))
    assert r.status_code == 409 and r.json()["error"]["code"] == "REPORT_NOT_READY"


async def test_n8n_unreachable_marks_failed(client, customers, monkeypatch):
    from app.services import n8n_client

    async def down(payload):
        raise n8n_client.WorkflowTriggerError("n8n webhook unreachable (ConnectError)")

    monkeypatch.setattr(n8n_client, "trigger_workflow", down)
    r = await client.post("/v1/analyses", json=analysis_body(), headers=H(customers["A"][1]))
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "failed" and body["error"]["code"] == "WORKFLOW_TRIGGER_FAILED"


async def test_llm_failure_marks_failed(client, customers, fake_n8n, fake_llm):
    from app.services.llm.base import LLMError

    async def boom(**kw):
        raise LLMError("Claude API unreachable")

    fake_llm.generate = boom
    key_a = customers["A"][1]
    aid = (await client.post("/v1/analyses", json=analysis_body(), headers=H(key_a))).json()["id"]
    auth = {"Authorization": f"Bearer {fake_n8n[-1]['run_token']}"}
    r = await client.post(f"/internal/runs/{aid}/synthesize", json=evidence(), headers=auth)
    assert r.status_code == 502 and r.json()["error"]["code"] == "LLM_UNAVAILABLE"
    a = (await client.get(f"/v1/analyses/{aid}", headers=H(key_a))).json()
    assert a["status"] == "failed" and a["error"]["code"] == "LLM_UNAVAILABLE" and a["error"]["failed_step"] == "synthesize"
    # a late "completed" callback cannot resurrect a failed run
    r = await client.post(f"/internal/runs/{aid}/events", json={"status": "completed"}, headers=auth)
    assert r.json() == {"applied": False, "status": "failed"}


async def test_error_workflow_callback(client, customers, fake_n8n):
    aid = (await client.post("/v1/analyses", json=analysis_body(), headers=H(customers["A"][1]))).json()["id"]
    bad = await client.post("/internal/n8n/execution-failed", json={"execution_id": "exec-1"},
                            headers={"X-Callback-Secret": "nope"})
    assert bad.status_code == 401
    ok = await client.post("/internal/n8n/execution-failed",
                           json={"execution_id": "exec-1", "last_node": "Fetch page", "message": "timeout"},
                           headers={"X-Callback-Secret": "test-callback-secret-123456"})
    assert ok.json()["status"] == "failed"
    a = (await client.get(f"/v1/analyses/{aid}", headers=H(customers["A"][1]))).json()
    assert a["error"]["code"] == "WORKFLOW_FAILED" and a["error"]["failed_step"] == "Fetch page"


async def test_same_mailbox_cannot_be_connected_to_two_customers(client, customers, monkeypatch):
    from app.services.email import gmail

    async def fake_exchange(code, verifier):
        return {"refresh_token": "r", "access_token": "a", "scope": "openid https://www.googleapis.com/auth/gmail.send"}

    async def fake_email(access_token):
        return "SENDER.A@example.com"  # Customer A's mailbox, different case

    monkeypatch.setattr(gmail, "exchange_code", fake_exchange)
    monkeypatch.setattr(gmail, "fetch_email_address", fake_email)
    _, key_b = customers["B"]
    url = (await client.post("/v1/email-connections/gmail/start", headers={"X-API-Key": key_b})).json()[
        "authorization_url"]
    state = url.split("state=")[1].split("&")[0]
    resp = await client.get("/v1/email-connections/gmail/callback", params={"state": state, "code": "c"})
    assert resp.status_code == 400 and "already connected to another customer" in resp.text
    me = (await client.get("/v1/me", headers={"X-API-Key": key_b})).json()
    assert [c["email_address"] for c in me["email_connections"]] == ["sender.b@example.com"]


async def test_summary_endpoint_and_email_body_is_the_brief(client, customers, fake_n8n, monkeypatch):
    import base64
    import email

    sent: list[str] = []

    async def fake_refresh(refresh_token):
        return "access"

    async def fake_send(access_token, raw):
        sent.append(raw)
        return "gmail-1"

    monkeypatch.setattr(gmail, "access_token_from_refresh", fake_refresh)
    monkeypatch.setattr(gmail, "send_raw", fake_send)
    key_a, key_b = customers["A"][1], customers["B"][1]

    r = await client.post("/v1/analyses", json=analysis_body(), headers=H(key_a))
    assert (await client.get(f"/v1/analyses/{r.json()['id']}/summary", headers=H(key_a))).status_code == 409

    aid = await _run_to_completion(client, fake_n8n, key_a)
    s = (await client.get(f"/v1/analyses/{aid}/summary", headers=H(key_a))).json()
    assert s["headline"].startswith("Acme") and s["do_next"][0]["title"] == "Do X"
    assert "Ungrounded" not in str(s)                      # only grounded report content reaches the brief
    assert (await client.get(f"/v1/analyses/{aid}/summary", headers=H(key_b))).status_code == 404

    assert (await client.post(f"/v1/analyses/{aid}/deliveries", headers=H(key_a))).json()["status"] == "sent"
    msg = email.message_from_bytes(base64.urlsafe_b64decode(sent[0]))
    html = next(p for p in msg.walk() if p.get_content_type() == "text/html" and not p.get_filename())
    assert "Bottom line" in html.get_payload(decode=True).decode()
    assert {p.get_filename() for p in msg.walk() if p.get_filename()} == {
        "competitive-analysis.html", "competitive-analysis.json"}


def test_same_mailbox_follows_gmail_rules():
    from app.services.email.connections import same_mailbox

    assert same_mailbox("jane.doe@gmail.com", "JaneDoe+manager@googlemail.com")
    assert same_mailbox("Sender.A@Example.com", "sender.a@example.com")
    assert not same_mailbox("jane.doe@example.com", "janedoe@example.com")   # dots matter outside Gmail
    assert not same_mailbox("jane@gmail.com", "john@gmail.com")


@pytest.mark.parametrize("site", [
    "http://localhost:8000", "http://127.0.0.1/", "http://0x7f.0.0.1/", "http://[::1]/", "http://169.254.169.254/",
    "http://10.0.0.5/", "http://postgres:5432", "http://n8n:5678/", "http://host.docker.internal:8000/internal",
    "https://example.com:8443/", "https://user:pw@example.com/", "ftp://example.com/",
])
async def test_internal_or_unsafe_websites_are_rejected(client, customers, site):
    body = analysis_body()
    body["competitors"][0]["website"] = site
    r = await client.post("/v1/analyses", json=body, headers=H(customers["A"][1]))
    assert r.status_code == 422, (site, r.text)


async def test_domain_resolving_to_private_ip_is_rejected(client, customers, monkeypatch):
    import socket

    real = socket.getaddrinfo

    def fake(host, *a, **kw):
        if host == "evil.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.10", 0))]
        return real(host, *a, **kw)

    monkeypatch.setattr(socket, "getaddrinfo", fake)
    body = analysis_body()
    body["competitors"][1]["website"] = "https://evil.example/"
    r = await client.post("/v1/analyses", json=body, headers=H(customers["A"][1]))
    assert r.status_code == 422 and "public address" in r.text
