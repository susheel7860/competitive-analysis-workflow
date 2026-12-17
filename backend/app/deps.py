"""FastAPI dependencies. The authenticated customer is the ONLY source of customer identity."""

from __future__ import annotations

from fastapi import Depends
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db import get_session
from .errors import ApiError, ErrorCode
from .models import Customer
from .security import sha256_hex


# Declared as a security scheme so Swagger UI shows an "Authorize" button for the customer API key.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Customer API key (ca_...)")


async def current_customer(
    x_api_key: str | None = Depends(api_key_header),
    session: AsyncSession = Depends(get_session),
) -> Customer:
    if not x_api_key:
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Missing X-API-Key header")
    customer = await session.scalar(select(Customer).where(Customer.api_key_hash == sha256_hex(x_api_key)))
    if customer is None:
        raise ApiError(401, ErrorCode.UNAUTHORIZED, "Invalid API key")
    return customer
