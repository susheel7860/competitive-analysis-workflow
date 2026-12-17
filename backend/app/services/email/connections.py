"""Per-customer email connections: start/finish OAuth, store encrypted refresh token."""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import get_settings
from ...errors import ApiError, ErrorCode, not_found
from ...models import ConnectionStatus, Customer, EmailConnection, OAuthState
from ...security import get_cipher, pkce_pair
from . import gmail

STATE_TTL = timedelta(minutes=10)


def _require_google_config() -> None:
    s = get_settings()
    if not (s.GOOGLE_CLIENT_ID and s.GOOGLE_CLIENT_SECRET and s.TOKEN_ENCRYPTION_KEY):
        raise ApiError(503, ErrorCode.CONFIG_ERROR,
                       "Gmail connection is not configured (GOOGLE_CLIENT_ID/SECRET, TOKEN_ENCRYPTION_KEY)")


async def start_gmail_connect(session: AsyncSession, customer: Customer) -> str:
    """Create a one-time state bound to THIS authenticated customer, return Google's consent URL."""
    _require_google_config()
    verifier, challenge = pkce_pair()
    nonce = secrets.token_urlsafe(32)
    session.add(OAuthState(nonce=nonce, customer_id=customer.id, code_verifier=verifier,
                           expires_at=datetime.now(timezone.utc) + STATE_TTL))
    await session.commit()
    return gmail.authorization_url(state=nonce, code_challenge=challenge)


async def finish_gmail_connect(session: AsyncSession, *, state: str, code: str) -> EmailConnection:
    """OAuth callback. The customer is identified ONLY via the server-side state record."""
    _require_google_config()
    st = await session.get(OAuthState, state)
    now = datetime.now(timezone.utc)
    if st is None or st.used_at is not None or _aware(st.expires_at) < now:
        raise ApiError(400, ErrorCode.OAUTH_FAILED, "Invalid or expired OAuth state; start the connection again")
    st.used_at = now  # single use (replay protection)
    await session.commit()

    try:
        tokens = await gmail.exchange_code(code, st.code_verifier)
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise gmail.GmailAuthError("Google did not return a refresh token")
        granted = set((tokens.get("scope") or "").split())
        if "https://www.googleapis.com/auth/gmail.send" not in granted:
            raise gmail.GmailAuthError(
                "The gmail.send permission was not granted: on the Google consent screen, tick "
                "\"Send email on your behalf\" and start the connection again")
        email = await gmail.fetch_email_address(tokens["access_token"])
    except gmail.GmailAuthError as exc:
        raise ApiError(400, ErrorCode.OAUTH_FAILED, str(exc)) from exc

    # One mailbox belongs to one customer. Google grants (and revokes) per account+app, so sharing a mailbox
    # would let one customer's disconnect silently break another customer's sender.
    other = await session.scalar(select(EmailConnection).where(
        func.lower(EmailConnection.email_address) == email.lower(), EmailConnection.customer_id != st.customer_id,
        EmailConnection.status != ConnectionStatus.revoked.value))
    if other is not None:
        raise ApiError(409, ErrorCode.CONFLICT,
                       f"{email} is already connected to another customer; sign in with a different Google account")

    cipher = get_cipher()
    conn = await session.scalar(select(EmailConnection).where(
        EmailConnection.customer_id == st.customer_id, EmailConnection.provider == "gmail"))
    if conn is None:
        conn = EmailConnection(customer_id=st.customer_id, provider="gmail", email_address=email,
                               refresh_token_enc=cipher.encrypt(refresh_token))
        session.add(conn)
    else:  # reconnect / switch account
        conn.email_address = email
        conn.refresh_token_enc = cipher.encrypt(refresh_token)
    conn.scopes = " ".join(sorted(granted))
    conn.status = ConnectionStatus.active.value
    await session.commit()
    return conn


async def list_for(session: AsyncSession, customer: Customer) -> list[EmailConnection]:
    return list(await session.scalars(
        select(EmailConnection).where(EmailConnection.customer_id == customer.id)))


async def active_for(session: AsyncSession, customer_id: uuid.UUID) -> EmailConnection | None:
    """Sender selection: the authenticated customer's own active connection - nothing else."""
    return await session.scalar(select(EmailConnection).where(
        EmailConnection.customer_id == customer_id, EmailConnection.provider == "gmail",
        EmailConnection.status != ConnectionStatus.revoked.value))


async def disconnect(session: AsyncSession, customer: Customer, connection_id: uuid.UUID) -> None:
    conn = await session.scalar(select(EmailConnection).where(
        EmailConnection.id == connection_id, EmailConnection.customer_id == customer.id))
    if conn is None:
        raise not_found("Email connection")
    try:
        await gmail.revoke(get_cipher().decrypt(conn.refresh_token_enc))
    except RuntimeError:
        pass
    await session.delete(conn)
    await session.commit()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def same_mailbox(a: str, b: str) -> bool:
    """True if two addresses deliver to the same inbox. Gmail ignores dots and anything after "+" in the local
    part, and googlemail.com is gmail.com, so "j.doe+x@gmail.com" is the same mailbox as "jdoe@gmail.com"."""
    def canonical(address: str) -> str:
        local, _, domain = address.strip().lower().rpartition("@")
        if domain in ("gmail.com", "googlemail.com"):
            local, domain = local.split("+", 1)[0].replace(".", ""), "gmail.com"
        return f"{local}@{domain}"
    return canonical(a) == canonical(b)
