"""Steady synthetic traffic against the gateway, so faults show up in telemetry."""

import asyncio
import os
import random

import httpx

GATEWAY_URL = os.getenv("GATEWAY_URL", "http://gateway:8000")
REQUESTS_PER_SECOND = float(os.getenv("REQUESTS_PER_SECOND", "5"))
MAX_IN_FLIGHT = 30
SKUS = ("keyboard", "mouse", "monitor", "headset")


async def send(client: httpx.AsyncClient, limit: asyncio.Semaphore) -> None:
    async with limit:
        try:
            if random.random() < 0.3:
                await client.get("/products")
            else:
                order = {"sku": random.choice(SKUS), "quantity": random.randint(1, 3)}
                await client.post("/orders", json=order)
        except httpx.HTTPError:
            pass  # Failures are what the services' own telemetry is for.


async def main() -> None:
    limit = asyncio.Semaphore(MAX_IN_FLIGHT)
    tasks: set[asyncio.Task] = set()
    async with httpx.AsyncClient(base_url=GATEWAY_URL, timeout=8.0) as client:
        while True:
            if not limit.locked():
                task = asyncio.create_task(send(client, limit))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            await asyncio.sleep(1 / REQUESTS_PER_SECOND)


if __name__ == "__main__":
    asyncio.run(main())
