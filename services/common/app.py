"""The base application every service is built from."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException

from common.faults import Faults
from common.telemetry import configure_telemetry

Lifespan = Callable[[FastAPI], AbstractAsyncContextManager[None]]


def create_app(
    service: str, faults: Faults, lifespan: Lifespan | None = None
) -> tuple[FastAPI, logging.Logger]:
    @asynccontextmanager
    async def run(app: FastAPI) -> AsyncIterator[None]:
        if lifespan is None:
            await faults.restore()
            yield
        else:
            async with lifespan(app):
                await faults.restore()
                yield

    app = FastAPI(title=service, lifespan=run)
    log = configure_telemetry(app, service)
    faults.mount(app)

    @app.get("/health", include_in_schema=False)
    async def health():
        return {"status": "ok"}

    return app, log


async def call(
    client: httpx.AsyncClient,
    log: logging.Logger,
    dependency: str,
    method: str,
    url: str,
    **kwargs,
) -> httpx.Response:
    """Call a downstream service, turning failures into a clear log line and status.

    Timeouts become 504, connection failures and downstream 5xx become 502.
    4xx responses pass through to the caller.
    """
    try:
        response = await client.request(method, url, **kwargs)
    except httpx.TimeoutException as error:
        log.error("%s request timed out: %s %s", dependency, method, url)
        raise HTTPException(504, f"{dependency} timed out") from error
    except httpx.TransportError as error:
        log.error(
            "%s request failed: %s %s: %s: %s",
            dependency,
            method,
            url,
            type(error).__name__,
            error,
        )
        raise HTTPException(502, f"{dependency} unreachable") from error
    if response.status_code >= 500:
        log.error("%s returned %s: %s", dependency, response.status_code, response.text[:200])
        raise HTTPException(502, f"{dependency} failed")
    if response.status_code >= 400:
        raise HTTPException(response.status_code, response.json().get("detail"))
    return response
