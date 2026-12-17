"""Create .env from .env.example with freshly generated local secrets (run once, by run_all.sh)."""
import secrets
from pathlib import Path

from cryptography.fernet import Fernet

pw = secrets.token_urlsafe(18)
generated = {
    "POSTGRES_PASSWORD": pw,
    "N8N_ENCRYPTION_KEY": secrets.token_urlsafe(32),
    "N8N_RUNNERS_AUTH_TOKEN": secrets.token_urlsafe(32),
    "N8N_WEBHOOK_SECRET": secrets.token_urlsafe(32),
    "N8N_CALLBACK_SECRET": secrets.token_urlsafe(32),
    "TOKEN_ENCRYPTION_KEY": Fernet.generate_key().decode(),
}
lines = []
for line in Path(".env.example").read_text().splitlines():
    key = line.split("=", 1)[0]
    if key in generated:
        line = f"{key}={generated[key]}"
    elif key == "DATABASE_URL":
        line = f"DATABASE_URL=postgresql+asyncpg://compintel:{pw}@localhost:5432/compintel"
    lines.append(line)
env = Path(".env")
env.write_text("\n".join(lines) + "\n")
env.chmod(0o600)
