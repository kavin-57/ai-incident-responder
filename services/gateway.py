"""Public entry point. Forwards requests to the internal services."""

import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field

from common.app import call, create_app
from common.faults import Faults

ORDERS_URL = os.getenv("ORDERS_URL", "http://orders:8000")
INVENTORY_URL = os.getenv("INVENTORY_URL", "http://inventory:8000")

# Each request leaves this much behind while the leak is active.
LEAK_BYTES = 512 * 1024

faults = Faults(("memory_leak",))
leaked: list[bytearray] = []
client: httpx.AsyncClient


async def _nothing() -> None:
    pass


async def _release() -> None:
    leaked.clear()


faults.hooks("memory_leak", on=_nothing, off=_release)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    client = httpx.AsyncClient(timeout=6.0)
    yield
    await client.aclose()


app, log = create_app("gateway", faults, lifespan)


class Order(BaseModel):
    sku: str
    quantity: int = Field(ge=1, le=100)


def _leak() -> None:
    if faults.active("memory_leak"):
        # Writing a non-zero fill forces the pages to be committed.
        leaked.append(bytearray(b"x") * LEAK_BYTES)


@app.get("/products")
async def products():
    _leak()
    response = await call(client, log, "inventory", "GET", f"{INVENTORY_URL}/products")
    return response.json()


@app.post("/orders", status_code=201)
async def create_order(order: Order):
    _leak()
    response = await call(
        client, log, "orders", "POST", f"{ORDERS_URL}/orders", json=order.model_dump()
    )
    return response.json()
