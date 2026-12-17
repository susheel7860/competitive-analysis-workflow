#!/usr/bin/env bash
# Two-customer demo through the SAME backend and the SAME n8n workflow.
# Usage: KEY_A=ca_... KEY_B=ca_... RCPT_A=managerA@example.com RCPT_B=managerB@example.com ./scripts/demo.sh
# Requires: curl, python3. Keys come from `python -m app.scripts.create_customer`.
set -euo pipefail
API=${API:-http://localhost:8000}
: "${KEY_A:?set KEY_A}" "${KEY_B:?set KEY_B}" "${RCPT_A:?set RCPT_A}" "${RCPT_B:?set RCPT_B}"

j() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }
hdr() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

hdr "Who am I (identity comes only from the API key)"
curl -s "$API/v1/me" -H "X-API-Key: $KEY_A" | j "d['name'], [c['email_address'] for c in d['email_connections']]"
curl -s "$API/v1/me" -H "X-API-Key: $KEY_B" | j "d['name'], [c['email_address'] for c in d['email_connections']]"

submit() {  # key, json
  curl -s -X POST "$API/v1/analyses" -H "X-API-Key: $1" -H 'Content-Type: application/json' -d "$2" | j "d['id']"
}

hdr "Customer A submits"
A_ID=$(submit "$KEY_A" "{\"company\":{\"name\":\"Plausible Analytics\",\"website\":\"https://plausible.io\"},
  \"competitors\":[{\"name\":\"Fathom Analytics\",\"website\":\"https://usefathom.com\"},
                   {\"name\":\"Simple Analytics\",\"website\":\"https://www.simpleanalytics.com\"}],
  \"priorities\":[\"pricing\",\"positioning\"],\"recipient_email\":\"$RCPT_A\"}")
echo "A analysis: $A_ID"

hdr "Customer B submits (different company, same workflow)"
B_ID=$(submit "$KEY_B" "{\"company\":{\"name\":\"Zulip\",\"website\":\"https://zulip.com\"},
  \"competitors\":[{\"name\":\"Mattermost\",\"website\":\"https://mattermost.com\"},
                   {\"name\":\"Rocket.Chat\",\"website\":\"https://www.rocket.chat\"}],
  \"priorities\":[\"features\",\"target_customers\"],\"recipient_email\":\"$RCPT_B\"}")
echo "B analysis: $B_ID"

wait_done() {  # key, id
  while true; do
    st=$(curl -s "$API/v1/analyses/$2?include_report=false" -H "X-API-Key: $1" | j "d['status']")
    printf '  %s %s\n' "$2" "$st"
    [[ $st == completed || $st == failed ]] && break
    sleep 10
  done
}
hdr "Waiting for both runs (status: queued → running → completed)"
wait_done "$KEY_A" "$A_ID"; wait_done "$KEY_B" "$B_ID"

hdr "Isolation: Customer A tries to use Customer B's analysis / sender"
for path in "" "/report.html" "/deliveries"; do
  printf '  GET %-14s as A → HTTP %s\n' "$path" "$(curl -s -o /dev/null -w '%{http_code}' "$API/v1/analyses/$B_ID$path" -H "X-API-Key: $KEY_A")"
done
printf '  POST deliveries on B as A → HTTP %s\n' "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/analyses/$B_ID/deliveries" -H "X-API-Key: $KEY_A")"
printf '  POST deliveries with sender_email → HTTP %s\n' "$(curl -s -o /dev/null -w '%{http_code}' -X POST "$API/v1/analyses/$A_ID/deliveries" \
  -H "X-API-Key: $KEY_A" -H 'Content-Type: application/json' -d '{"sender_email":"someone-else@example.com"}')"

hdr "Deliver: each report FROM its customer's own Gmail TO its recipient"
curl -s -X POST "$API/v1/analyses/$A_ID/deliveries" -H "X-API-Key: $KEY_A" | j "(d['status'], d.get('from_email'), '->', d.get('to_email'), d.get('provider_message_id') or d.get('error')) if 'status' in d else ('rejected:', d.get('error', d))"
curl -s -X POST "$API/v1/analyses/$B_ID/deliveries" -H "X-API-Key: $KEY_B" | j "(d['status'], d.get('from_email'), '->', d.get('to_email'), d.get('provider_message_id') or d.get('error')) if 'status' in d else ('rejected:', d.get('error', d))"

echo; echo "Reports: $API/v1/analyses/$A_ID/report.html (key A), $API/v1/analyses/$B_ID/report.html (key B)"
