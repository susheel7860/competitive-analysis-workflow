"""Create a customer and print its API key ONCE (only the hash is stored).

    python -m app.scripts.create_customer --name "Customer A"
"""

from __future__ import annotations

import argparse
import asyncio

from ..config import get_settings
from ..db import create_all, init_engine, session_factory
from ..models import Customer
from ..security import new_api_key, sha256_hex


async def main(name: str) -> None:
    init_engine(get_settings().DATABASE_URL)
    await create_all()
    key = new_api_key()
    async with session_factory()() as session:
        customer = Customer(name=name, api_key_hash=sha256_hex(key), api_key_prefix=key[:8])
        session.add(customer)
        await session.commit()
        print(f"customer_id={customer.id}\nname={name}\napi_key={key}\n"
              "Store this key now; it cannot be shown again.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    asyncio.run(main(parser.parse_args().name))
