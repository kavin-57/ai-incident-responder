"""The answer key, the services and the verifier must stay in step."""

import importlib

from faultlab.scenarios import SCENARIOS
from faultlab.verify import SYMPTOMS


def test_every_scenario_has_an_expected_symptom():
    assert set(SYMPTOMS) == set(SCENARIOS)


def test_every_fault_is_supported_by_its_service(tmp_path, monkeypatch):
    from common.faults import Faults

    monkeypatch.setenv("FAULT_STATE_FILE", str(tmp_path / "faults.json"))
    declared: dict[str, set[str]] = {}
    original = Faults.__init__

    def record(self, supported, state_file=None):
        declared[current] = set(supported)
        original(self, supported, state_file)

    monkeypatch.setattr(Faults, "__init__", record)
    for current in ("gateway", "orders", "inventory", "payments"):
        from common.telemetry import LATENCY, REQUESTS

        REQUESTS.clear()
        LATENCY.clear()
        importlib.reload(importlib.import_module(current))

    for scenario in SCENARIOS.values():
        if scenario.fault:
            assert scenario.fault in declared[scenario.service], scenario.name
