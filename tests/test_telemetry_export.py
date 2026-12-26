"""The services must start with export switched on, as they do in Docker."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("service", ["gateway", "orders", "inventory", "payments"])
def test_service_starts_with_otlp_export_enabled(service, tmp_path):
    # A separate process, because instrumentation patches libraries globally.
    env = os.environ | {
        "PYTHONPATH": str(ROOT / "services"),
        "FAULT_STATE_FILE": str(tmp_path / "faults.json"),
        "OTLP_TRACES_URL": "http://127.0.0.1:9/v1/traces",
        "OTLP_LOGS_URL": "http://127.0.0.1:9/otlp/v1/logs",
    }
    result = subprocess.run(
        [sys.executable, "-c", f"import {service}"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
