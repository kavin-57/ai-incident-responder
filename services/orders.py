"""Reserves stock, takes payment, and confirms the order."""

import os
import time
import uuid
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from common.app import call, create_app
from common.faults import Faults

INVENTORY_URL = os.getenv("INVENTORY_URL", "http://inventory:8000")
PAYMENTS_URL = os.getenv("PAYMENTS_URL", "http://payments:8000")
# Stands in for a release that shipped the wrong address for a dependency.
BAD_PAYMENTS_URL = "http://payments-v2:8000"
CPU_BURN_SECONDS = 0.35

faults = Faults(("cpu_hog", "bad_config"))
client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(app: FastAPI):
    global client
    client = httpx.AsyncClient(timeout=3.0)
    yield
    await client.aclose()


app, log = create_app("orders", faults, lifespan)


class Order(BaseModel):
    sku: str
    quantity: int = Field(ge=1, le=100)


def _burn_cpu(seconds: float) -> None:
    deadline = time.process_time() + seconds
    while time.process_time() < deadline:
        pass


@app.post("/orders", status_code=201)
async def create_order(order: Order):
    if faults.active("cpu_hog"):
        # Runs on the event loop on purpose: it stalls every other request too.
        _burn_cpu(CPU_BURN_SECONDS)

    order_id = str(uuid.uuid4())
    reservation = {"sku": order.sku, "quantity": order.quantity}
    reserved = await call(
        client, log, "inventory", "POST", f"{INVENTORY_URL}/reserve", json=reservation
    )
    amount = reserved.json()["unit_price"] * order.quantity

    payments_url = BAD_PAYMENTS_URL if faults.active("bad_config") else PAYMENTS_URL
    try:
        await call(
            client,
            log,
            "payments",
            "POST",
            f"{payments_url}/charge",
            json={"order_id": order_id, "amount": amount},
            timeout=2.0,
        )
    except HTTPException:
        await _release(reservation)
        raise

    return {"order_id": order_id, "amount": amount, "status": "confirmed"}


async def _release(reservation: dict) -> None:
    try:
        await call(client, log, "inventory", "POST", f"{INVENTORY_URL}/release", json=reservation)
    except HTTPException:
        log.error("could not release reservation for sku %s", reservation["sku"])
