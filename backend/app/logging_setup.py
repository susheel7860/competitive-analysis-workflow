"""Logging with secret redaction: tokens, API keys and auth headers never reach the logs."""

from __future__ import annotations

import logging
import re

_PATTERNS = [
    re.compile(r"(ca_)[A-Za-z0-9_\-]{20,}"),                                   # customer API keys
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE),                 # bearer tokens
    re.compile(r"(\b(?:refresh_token|access_token|id_token|code|client_secret|api_key|x-api-key|x-goog-api-key)"
               r"[\"']?\s*[:=]\s*[\"']?)[^\s\"'&,}]+", re.IGNORECASE),
    re.compile(r"(sk-ant-)[A-Za-z0-9_\-]+"),                                   # Anthropic keys
    re.compile(r"(sk-(?:proj-)?)[A-Za-z0-9_\-]{20,}"),                         # OpenAI keys
    re.compile(r"(AIza)[A-Za-z0-9_\-]{30,}"),                                  # Google API keys (Gemini)
    re.compile(r"(1//)[A-Za-z0-9_\-]{20,}"),                                   # Google refresh tokens
    re.compile(r"(ya29\.)[A-Za-z0-9_\-]+"),                                    # Google access tokens
]


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub(lambda m: m.group(1) + "***REDACTED***", text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = redact(message)
        if redacted != message:
            record.msg, record.args = redacted, ()
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # httpx logs full URLs (which may include OAuth codes) at INFO - keep it quieter.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        lg = logging.getLogger(name)
        lg.handlers[:] = []
        lg.propagate = True
