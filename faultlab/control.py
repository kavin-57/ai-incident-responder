"""Turns scenarios on and off. Runs on the host, using only the standard library."""

import json
import subprocess
import time
import urllib.error
import urllib.request
from functools import partial
from pathlib import Path

from faultlab.scenarios import SCENARIOS, Scenario

ROOT = Path(__file__).resolve().parent.parent
PORTS = {"gateway": 8000, "orders": 8001, "inventory": 8002, "payments": 8003}


def request(method: str, url: str, timeout: float = 15.0):
    with urllib.request.urlopen(
        urllib.request.Request(url, method=method), timeout=timeout
    ) as reply:
        return json.load(reply)


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=True)


def admin_url(service: str, path: str = "") -> str:
    return f"http://127.0.0.1:{PORTS[service]}/_admin/faults{path}"


def inject(name: str) -> Scenario:
    scenario = SCENARIOS[name]
    if scenario.fault is None:
        compose("stop", scenario.service)
    else:
        request("PUT", admin_url(scenario.service, f"/{scenario.fault}"))
    return scenario


def clear() -> None:
    """Return the system to health, whatever is currently wrong with it."""
    compose("start", *PORTS)
    for service in PORTS:
        _retry(partial(request, "DELETE", admin_url(service)))


def status() -> dict[str, list[str] | str]:
    result: dict[str, list[str] | str] = {}
    for service in PORTS:
        try:
            result[service] = request("GET", admin_url(service), timeout=3)["active"]
        except (urllib.error.URLError, OSError):
            result[service] = "unreachable"
    return result


def _retry(action, attempts: int = 30, delay: float = 1.0) -> None:
    for attempt in range(attempts):
        try:
            action()
            return
        except (urllib.error.URLError, OSError):
            if attempt == attempts - 1:
                raise
            time.sleep(delay)
