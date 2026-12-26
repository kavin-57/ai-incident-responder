"""Stock levels, backed by Postgres through a small connection pool."""

import os
import random
from contextlib import asynccontextmanager

import asyncpg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from common.app import create_app
from common.faults import Faults

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://shop:shop@postgres:5432/shop")
POOL_SIZE = 5
ACQUIRE_TIMEOUT = 1.0
STATEMENT_TIMEOUT_MS = 1500
LEAK_PROBABILITY = 0.2

faults = Faults(("db_pool_leak", "db_lock"))
pool: asyncpg.Pool
leaked: list[asyncpg.Connection] = []
lock_holder: asyncpg.Connection | None = None


async def _release_leaked() -> None:
    while leaked:
        await pool.release(leaked.pop())


async def _nothing() -> None:
    pass


async def _take_lock() -> None:
    """Hold an exclusive table lock from a session outside the pool."""
    global lock_holder
    lock_holder = await asyncpg.connect(DATABASE_URL, server_settings={"application_name": "batch"})
    await lock_holder.execute("BEGIN; LOCK TABLE stock IN ACCESS EXCLUSIVE MODE")


async def _drop_lock() -> None:
    global lock_holder
    if lock_holder is not None:
        # Closing the session rolls the transaction back and frees the lock.
        await lock_holder.close()
        lock_holder = None


faults.hooks("db_pool_leak", on=_nothing, off=_release_leaked)
faults.hooks("db_lock", on=_take_lock, off=_drop_lock)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global pool
    pool = await asyncpg.create_pool(
        DATABASE_URL,
        min_size=1,
        max_size=POOL_SIZE,
        server_settings={"statement_timeout": str(STATEMENT_TIMEOUT_MS)},
    )
    yield
    await _drop_lock()
    await _release_leaked()
    await pool.close()


app, log = create_app("inventory", faults, lifespan)


class Reservation(BaseModel):
    sku: str
    quantity: int = Field(ge=1, le=100)


@asynccontextmanager
async def database():
    """Borrow a pooled connection and turn database trouble into a logged 503."""
    try:
        connection = await pool.acquire(timeout=ACQUIRE_TIMEOUT)
    except TimeoutError as error:
        log.error(
            "timed out waiting for a database connection (pool size %d, idle %d)",
            pool.get_size(),
            pool.get_idle_size(),
        )
        raise HTTPException(503, "database unavailable") from error
    try:
        yield connection
    except asyncpg.PostgresError as error:
        log.error("database query failed: %s", error)
        raise HTTPException(503, "database query failed") from error
    finally:
        # The bug: some requests never hand their connection back.
        if faults.active("db_pool_leak") and random.random() < LEAK_PROBABILITY:
            leaked.append(connection)
        else:
            await pool.release(connection)


@app.get("/products")
async def products():
    async with database() as db:
        rows = await db.fetch("SELECT sku, name, unit_price, quantity FROM stock ORDER BY sku")
    return [dict(row) for row in rows]


@app.post("/reserve")
async def reserve(reservation: Reservation):
    async with database() as db:
        unit_price = await db.fetchval(
            "UPDATE stock SET quantity = quantity - $2 "
            "WHERE sku = $1 AND quantity >= $2 RETURNING unit_price",
            reservation.sku,
            reservation.quantity,
        )
    if unit_price is None:
        raise HTTPException(409, "not enough stock")
    return {"unit_price": unit_price}


@app.post("/release")
async def release(reservation: Reservation):
    async with database() as db:
        await db.execute(
            "UPDATE stock SET quantity = quantity + $2 WHERE sku = $1",
            reservation.sku,
            reservation.quantity,
        )
    return {"released": reservation.quantity}
