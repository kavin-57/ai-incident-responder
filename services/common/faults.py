"""Switchable faults.

Each service declares the faults it supports. The fault lab turns them on and off
through `/_admin/faults`. State is written to disk so a fault survives a process
restart, the same way a real bug would survive a crash loop.

Deliberately silent: nothing here logs, traces or counts anything.
"""

import json
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from fastapi import FastAPI, HTTPException

Hook = Callable[[], Awaitable[None]]


class Faults:
    def __init__(self, supported: tuple[str, ...], state_file: str | None = None):
        self.supported = supported
        self._file = Path(state_file or os.getenv("FAULT_STATE_FILE", "/tmp/faults.json"))
        self._active: set[str] = self._load()
        self._on: dict[str, Hook] = {}
        self._off: dict[str, Hook] = {}

    def active(self, name: str) -> bool:
        return name in self._active

    def names(self) -> list[str]:
        return sorted(self._active)

    def hooks(self, name: str, on: Hook, off: Hook) -> None:
        """Register work to run when a fault is switched on and off."""
        self._on[name] = on
        self._off[name] = off

    async def enable(self, name: str) -> None:
        if name not in self.supported:
            raise KeyError(name)
        if name in self._active:
            return
        if name in self._on:
            await self._on[name]()
        self._active.add(name)
        self._save()

    async def clear(self) -> None:
        for name in self.names():
            if name in self._off:
                await self._off[name]()
            self._active.discard(name)
        self._save()

    async def restore(self) -> None:
        """Re-run the hooks for faults that were active before a restart."""
        for name in self.names():
            if name in self._on:
                await self._on[name]()

    def mount(self, app: FastAPI) -> None:
        @app.get("/_admin/faults", include_in_schema=False)
        async def show():
            return {"active": self.names(), "supported": list(self.supported)}

        @app.put("/_admin/faults/{name}", include_in_schema=False)
        async def enable(name: str):
            try:
                await self.enable(name)
            except KeyError:
                raise HTTPException(404, f"unknown fault {name!r}") from None
            return {"active": self.names()}

        @app.delete("/_admin/faults", include_in_schema=False)
        async def clear():
            await self.clear()
            return {"active": []}

    def _load(self) -> set[str]:
        try:
            saved = json.loads(self._file.read_text())
        except (OSError, ValueError):
            return set()
        return {name for name in saved if name in self.supported}

    def _save(self) -> None:
        self._file.write_text(json.dumps(self.names()))
