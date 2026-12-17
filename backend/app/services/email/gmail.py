"""Gmail via Google OAuth 2.0 (Authorization Code + PKCE) and the Gmail REST API.

Raw HTTPS calls to Google's documented endpoints - three calls, easy to audit:
  * consent URL  https://accounts.google.com/o/oauth2/v2/auth
  * token        https://oauth2.googleapis.com/token      (code exchange / refresh)
  * userinfo     https://openidconnect.googleapis.com/v1/userinfo
  * send         https://gmail.googleapis.com/gmail/v1/users/me/messages/send
  * revoke       https://oauth2.googleapis.com/revoke
"""

from __future__ import annotations

import base64
from email.message import EmailMessage
from urllib.parse import urlencode

import httpx

from ...config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPES = ["openid", "email", "https://www.googleapis.com/auth/gmail.send"]  # least privilege: send only


class GmailAuthError(Exception):
    """Refresh token invalid/revoked/expired, or consent missing -> customer must reconnect."""


class GmailSendError(Exception):
    def __init__(self, message: str, *, provider_unavailable: bool = False):
        super().__init__(message)
        self.provider_unavailable = provider_unavailable


def authorization_url(state: str, code_challenge: str) -> str:
    s = get_settings()
    params = {
        "client_id": s.GOOGLE_CLIENT_ID,
        "redirect_uri": s.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",          # we need a refresh token
        "prompt": "consent select_account",  # always return a refresh token; let user pick the account
        "include_granted_scopes": "false",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, code_verifier: str) -> dict:
    s = get_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(TOKEN_URL, data={
            "code": code, "client_id": s.GOOGLE_CLIENT_ID, "client_secret": s.GOOGLE_CLIENT_SECRET,
            "redirect_uri": s.google_redirect_uri, "grant_type": "authorization_code", "code_verifier": code_verifier,
        })
    if resp.status_code != 200:
        raise GmailAuthError(f"Google token exchange failed: {resp.json().get('error', resp.status_code)}")
    return resp.json()


async def fetch_email_address(access_token: str) -> str:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    if resp.status_code != 200:
        raise GmailAuthError("Could not read the connected account's email address")
    data = resp.json()
    if not data.get("email") or not data.get("email_verified", False):
        raise GmailAuthError("Google account email is missing or not verified")
    return data["email"].lower()


async def access_token_from_refresh(refresh_token: str) -> str:
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(TOKEN_URL, data={
                "client_id": s.GOOGLE_CLIENT_ID, "client_secret": s.GOOGLE_CLIENT_SECRET,
                "refresh_token": refresh_token, "grant_type": "refresh_token",
            })
    except httpx.HTTPError as exc:
        raise GmailSendError("Google token endpoint unreachable", provider_unavailable=True) from exc
    if resp.status_code == 200:
        return resp.json()["access_token"]
    error = resp.json().get("error", "") if resp.headers.get("content-type", "").startswith("application/json") else ""
    if error in ("invalid_grant", "unauthorized_client", "invalid_client"):
        raise GmailAuthError(f"Gmail authorisation is no longer valid ({error}); reconnect the account")
    raise GmailSendError(f"Google token refresh failed (HTTP {resp.status_code})", provider_unavailable=True)


def build_mime(*, sender: str, to: str, subject: str, html: str, text: str,
               attachments: list[tuple[str, str, bytes]]) -> str:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    for filename, mime, data in attachments:
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


async def send_raw(access_token: str, raw: str) -> str:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(SEND_URL, json={"raw": raw}, headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError as exc:
        raise GmailSendError("Gmail API unreachable", provider_unavailable=True) from exc
    if resp.status_code == 200:
        return resp.json()["id"]
    if resp.status_code == 401:
        raise GmailAuthError("Gmail rejected the access token")
    if resp.status_code == 403:
        raise GmailAuthError("Gmail send permission missing (scope not granted or API disabled)")
    message = ""
    try:
        message = resp.json().get("error", {}).get("message", "")
    except ValueError:
        pass
    raise GmailSendError(f"Gmail rejected the message (HTTP {resp.status_code}) {message}".strip(),
                         provider_unavailable=resp.status_code >= 500)


async def revoke(token: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(REVOKE_URL, data={"token": token})
    except httpx.HTTPError:
        pass  # best effort; local record is deleted regardless
