"""Application configuration.

Two layers, kept deliberately separate:

* ``Settings`` (pydantic-settings) - environment variables / ``.env``: secrets, URLs, timeouts.
* ``config/llm.yaml`` - declarative LLM *engines* (provider, model, parameters). No secrets.
  ``LLM_ENGINE`` selects which engine is active.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DEV_PLACEHOLDER = "change-me"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://compintel:compintel@localhost:5432/compintel"

    # Public base URL of this API (used to build the OAuth redirect URI shown to Google)
    API_PUBLIC_URL: str = "http://localhost:8000"

    # n8n integration
    N8N_WEBHOOK_URL: str = "http://localhost:5678/webhook/competitive-analysis"
    N8N_WEBHOOK_SECRET: str = DEV_PLACEHOLDER        # sent to n8n webhook (Header Auth)
    N8N_CALLBACK_SECRET: str = DEV_PLACEHOLDER       # n8n Error Workflow -> backend
    N8N_CALLBACK_BASE_URL: str = "http://host.docker.internal:8000"  # how n8n reaches this API
    N8N_TRIGGER_TIMEOUT_SECONDS: float = 15.0

    # Analysis lifecycle
    ANALYSIS_TIMEOUT_SECONDS: int = 900
    WATCHDOG_INTERVAL_SECONDS: int = 30
    MAX_PAGES_PER_COMPANY: int = 6

    # LLM
    LLM_ENGINE: str = ""                 # empty -> default_engine from config/llm.yaml
    LLM_CONFIG_PATH: str = str(BACKEND_DIR / "config" / "llm.yaml")
    ANTHROPIC_API_KEY: str = ""          # read by the Anthropic SDK; never logged
    OPENAI_API_KEY: str = ""             # only needed when the active engine uses provider "openai"
    GEMINI_API_KEY: str = ""             # only needed when the active engine uses provider "gemini"

    # Google OAuth (Gmail sender connection)
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_OAUTH_REDIRECT_PATH: str = "/v1/email-connections/gmail/callback"

    # Fernet key for encrypting refresh tokens at rest
    TOKEN_ENCRYPTION_KEY: str = ""

    @property
    def google_redirect_uri(self) -> str:
        return self.API_PUBLIC_URL.rstrip("/") + self.GOOGLE_OAUTH_REDIRECT_PATH

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"

    def validate_runtime(self) -> list[str]:
        """Return configuration problems; in production, refuse to boot with insecure defaults."""
        problems: list[str] = []
        if not self.TOKEN_ENCRYPTION_KEY:
            problems.append("TOKEN_ENCRYPTION_KEY is not set (email connections will not work)")
        for name in ("N8N_WEBHOOK_SECRET", "N8N_CALLBACK_SECRET"):
            value = getattr(self, name)
            if value == DEV_PLACEHOLDER or len(value) < 16:
                problems.append(f"{name} is a placeholder or shorter than 16 characters")
        if self.is_production and problems:
            raise RuntimeError("Refusing to start in production:\n- " + "\n- ".join(problems))
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()


# ----------------------------------------------------------------------------------------------
# LLM engines (declarative YAML)
# ----------------------------------------------------------------------------------------------


class EngineConfig(BaseModel):
    name: str
    provider: str                       # "anthropic" | "ollama" | "openai" | "gemini"
    model: str
    params: dict[str, Any] = Field(default_factory=dict)


class LLMConfig(BaseModel):
    default_engine: str
    engines: dict[str, EngineConfig]

    def active(self, override: str = "") -> EngineConfig:
        name = override or self.default_engine
        if name not in self.engines:
            raise ValueError(f"Unknown LLM engine '{name}'. Known: {sorted(self.engines)}")
        return self.engines[name]


@lru_cache
def get_llm_config() -> LLMConfig:
    path = Path(get_settings().LLM_CONFIG_PATH)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    engines = {}
    for name, spec in (raw.get("engines") or {}).items():
        spec = dict(spec)
        engines[name] = EngineConfig(name=name, provider=spec.pop("provider"), model=spec.pop("model"), params=spec)
    return LLMConfig(default_engine=raw.get("default_engine", "claude"), engines=engines)
