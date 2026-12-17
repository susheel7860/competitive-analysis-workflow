"""Secret handling helpers: API keys, run tokens, token encryption."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings

API_KEY_PREFIX = "ca_"


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_api_key() -> str:
    """256-bit random key. Only its SHA-256 hash is stored."""
    return API_KEY_PREFIX + secrets.token_urlsafe(32)


def new_run_token() -> str:
    """Per-analysis token n8n must present on callbacks. Only its hash is stored."""
    return secrets.token_urlsafe(32)


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


class TokenCipher:
    """Fernet (AES-128-CBC + HMAC-SHA256) encryption for OAuth refresh tokens at rest."""

    def __init__(self, key: str):
        if not key:
            raise RuntimeError("TOKEN_ENCRYPTION_KEY is not configured")
        self._fernet = Fernet(key.encode())

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode("utf-8")
        except InvalidToken as exc:  # wrong key or tampered data
            raise RuntimeError("Stored token could not be decrypted") from exc


def get_cipher() -> TokenCipher:
    return TokenCipher(get_settings().TOKEN_ENCRYPTION_KEY)
