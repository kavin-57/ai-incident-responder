"""Unit tests for fault behaviour. No Docker or database needed."""

import importlib

import httpx
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def load(tmp_path, monkeypatch):
    """Import a service fresh, with its fault state kept in a temporary file."""

    def _load(name: str):
        monkeypatch.setenv("FAULT_STATE_FILE", str(tmp_path / f"{name}.json"))
        from prometheus_client import REGISTRY

        import common.telemetry

        # Each import registers the same metric names, so start clean.
        for metric in (common.telemetry.REQUESTS, common.telemetry.LATENCY):
            metric.clear()
        assert REGISTRY is not None
        return importlib.reload(importlib.import_module(name))

    return _load


CHARGE = {"order_id": "o-1", "amount": 100}


def test_payments_charges_when_healthy(load):
    with TestClient(load("payments").app) as client:
        assert client.post("/charge", json=CHARGE).status_code == 200


def test_processor_errors_fault_causes_502_and_clears(load, monkeypatch):
    payments = load("payments")
    monkeypatch.setattr(payments, "ERROR_PROBABILITY", 1.0)
    with TestClient(payments.app) as client:
        client.put("/_admin/faults/processor_errors")
        assert client.post("/charge", json=CHARGE).status_code == 502
        client.delete("/_admin/faults")
        assert client.post("/charge", json=CHARGE).status_code == 200


def test_unknown_fault_is_rejected(load):
    with TestClient(load("payments").app) as client:
        assert client.put("/_admin/faults/meteor_strike").status_code == 404


def test_fault_survives_a_restart(load):
    with TestClient(load("payments").app) as client:
        client.put("/_admin/faults/slow_processor")
    with TestClient(load("payments").app) as client:
        assert client.get("/_admin/faults").json()["active"] == ["slow_processor"]


def test_telemetry_does_not_reveal_injected_faults(load, caplog):
    """The responder reads logs and metrics; neither may name the fault."""
    payments = load("payments")
    with caplog.at_level("DEBUG"), TestClient(payments.app) as client:
        client.put("/_admin/faults/processor_errors")
        client.post("/charge", json=CHARGE)
        metrics = client.get("/metrics").text
    observed = caplog.text + metrics
    assert "_admin" not in observed
    assert "processor_errors" not in observed


def test_orders_releases_stock_when_payment_fails(load):
    orders = load("orders")
    seen: list[str] = []

    def downstream(request: httpx.Request) -> httpx.Response:
        seen.append(f"{request.url.host}{request.url.path}")
        if request.url.path == "/charge":
            return httpx.Response(502, json={"detail": "card processor error"})
        return httpx.Response(200, json={"unit_price": 10, "released": 1})

    with TestClient(orders.app) as client:
        orders.client = httpx.AsyncClient(transport=httpx.MockTransport(downstream))
        response = client.post("/orders", json={"sku": "mouse", "quantity": 1})

    assert response.status_code == 502
    assert seen == ["inventory/reserve", "payments/charge", "inventory/release"]


def test_bad_config_sends_payments_to_the_wrong_host(load):
    orders = load("orders")
    hosts: list[str] = []

    def downstream(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json={"unit_price": 10})

    with TestClient(orders.app) as client:
        orders.client = httpx.AsyncClient(transport=httpx.MockTransport(downstream))
        client.put("/_admin/faults/bad_config")
        client.post("/orders", json={"sku": "mouse", "quantity": 1})

    assert "payments-v2" in hosts


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout])
def test_wrong_address_is_logged_however_the_lookup_fails(load, caplog, error):
    orders = load("orders")

    def downstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/charge":
            raise error("no such host", request=request)
        return httpx.Response(200, json={"unit_price": 10, "released": 1})

    with TestClient(orders.app) as client:
        orders.client = httpx.AsyncClient(transport=httpx.MockTransport(downstream))
        client.put("/_admin/faults/bad_config")
        client.post("/orders", json={"sku": "mouse", "quantity": 1})

    assert "http://payments-v2:8000/charge" in caplog.text
