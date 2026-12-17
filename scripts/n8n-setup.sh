#!/usr/bin/env bash
# Imports the n8n credentials (built from .env at run time - never stored in the repo),
# imports both workflows, and publishes (activates) the main workflow.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a
: "${N8N_WEBHOOK_SECRET:?missing in .env}" "${N8N_CALLBACK_SECRET:?missing in .env}"

TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
python3 - "$TMP" <<'PY'
import json, os, sys
creds = [
  {"id": "CaWebhookSecret1", "name": "Competitive Analysis - inbound webhook secret", "type": "httpHeaderAuth",
   "data": {"name": "X-Webhook-Secret", "value": os.environ["N8N_WEBHOOK_SECRET"]}},
  {"id": "CaCallbackSecrt1", "name": "Competitive Analysis - backend callback secret", "type": "httpHeaderAuth",
   "data": {"name": "X-Callback-Secret", "value": os.environ["N8N_CALLBACK_SECRET"]}},
]
json.dump(creds, open(sys.argv[1], "w"))
PY

docker compose cp "$TMP" n8n:/tmp/creds.json >/dev/null
docker compose exec -T n8n n8n import:credentials --input=/tmp/creds.json
docker compose exec -T -u root n8n rm -f /tmp/creds.json
docker compose exec -T n8n n8n import:workflow --input=/workflows/error-handler.json
docker compose exec -T n8n n8n import:workflow --input=/workflows/competitive-analysis.json
docker compose exec -T n8n n8n publish:workflow --id=CompAnalysisErr1
docker compose exec -T n8n n8n publish:workflow --id=CompAnalysisMain
docker compose restart n8n >/dev/null
echo "n8n ready: workflow 'Competitive Analysis (reusable)' published. Editor: http://localhost:5678"
