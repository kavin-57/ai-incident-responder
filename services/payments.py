"""Charges orders through a simulated external card processor."""

import asyncio
import random

from fastapi import HTTPException
from pydantic import BaseModel, Field

from common.app import create_app
from common.faults import Faults

SLOW_SECONDS = 3.0
ERROR_PROBABILITY = 0.6

faults = Faults(("slow_processor", "processor_errors"))
app, log = create_app("payments", faults)


class Charge(BaseModel):
    order_id: str
    amount: int = Field(ge=0)


async def _processor(charge: Charge) -> None:
    """Stand-in for the third-party API that actually moves money."""
    delay = random.uniform(0.02, 0.08)
    if faults.active("slow_processor"):
        delay += SLOW_SECONDS
    await asyncio.sleep(delay)
    if faults.active("processor_errors") and random.random() < ERROR_PROBABILITY:
        raise ConnectionResetError("card processor reset the connection")


@app.post("/charge")
async def charge(request: Charge):
    started = asyncio.get_running_loop().time()
    try:
        await _processor(request)
    except ConnectionError as error:
        log.error("charge failed for order %s: %s", request.order_id, error)
        raise HTTPException(502, "card processor error") from error
    took = asyncio.get_running_loop().time() - started
    if took > 1.0:
        log.warning("card processor took %.1fs for order %s", took, request.order_id)
    return {"status": "charged"}
