"""End-to-end check: every scenario must be visible in telemetry, and recover.

An incident the telemetry cannot show is one no responder could diagnose, so this
is the test that the lab itself works.
"""

import time
import urllib.parse
from dataclasses import dataclass

from faultlab import control

PROMETHEUS = "http://127.0.0.1:9090"
LOKI = "http://127.0.0.1:3100"
JAEGER = "http://127.0.0.1:16686"
SYMPTOM_TIMEOUT = 120
RECOVERY_TIMEOUT = 150

ERRORS = 'sum(rate(http_requests_total{status=~"5.."}[20s])) or vector(0)'


@dataclass(frozen=True)
class Symptom:
    metric: str  # PromQL returning a single number
    at_least: float
    log_service: str | None = None
    log_text: str | None = None


def latency(service: str) -> str:
    return (
        "histogram_quantile(0.95, sum by (le) "
        f'(rate(http_request_duration_seconds_bucket{{service="{service}"}}[20s])))'
    )


def error_ratio(service: str) -> str:
    return (
        f'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[20s]))'
        f' / sum(rate(http_requests_total{{service="{service}"}}[20s]))'
    )


SYMPTOMS = {
    "slow-payment-processor": Symptom(
        latency("payments"), 2.0, "orders", "payments request timed out"
    ),
    "payment-processor-errors": Symptom(
        error_ratio("payments"), 0.3, "payments", "card processor reset the connection"
    ),
    "db-connection-leak": Symptom(
        error_ratio("inventory"), 0.3, "inventory", "timed out waiting for a database connection"
    ),
    "db-table-lock": Symptom(error_ratio("inventory"), 0.3, "inventory", "statement timeout"),
    "cpu-saturation": Symptom('rate(process_cpu_seconds_total{service="orders"}[20s])', 0.6),
    # A slow DNS lookup logs a timeout and a fast one a failure; both name the host.
    "bad-dependency-config": Symptom(error_ratio("orders"), 0.3, "orders", "payments-v2"),
    "gateway-memory-leak": Symptom('process_resident_memory_bytes{service="gateway"}', 180e6),
    "payments-down": Symptom(
        '1 - up{service="payments"}', 1.0, "orders", "payments request failed"
    ),
}


def query(expression: str) -> float:
    url = f"{PROMETHEUS}/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    result = control.request("GET", url)["data"]["result"]
    if not result:
        return 0.0
    value = float(result[0]["value"][1])
    return 0.0 if value != value else value  # NaN when there was no traffic


def logged(service: str, text: str, since_ns: int) -> bool:
    params = {
        "query": f'{{service_name="{service}"}} |= "{text}"',
        "start": str(since_ns),
        "limit": "1",
    }
    url = f"{LOKI}/loki/api/v1/query_range?" + urllib.parse.urlencode(params)
    return bool(control.request("GET", url)["data"]["result"])


def healthy() -> bool:
    return (
        query(ERRORS) == 0
        and query('min(up{job="shop"})') == 1
        and query(f"max({latency('gateway')})") < 0.5
        and query('max(process_resident_memory_bytes{job="shop"})') < 150e6
        and query('sum(rate(http_requests_total{service="gateway"}[20s]))') > 1
    )


def wait_for(check, timeout: float) -> float | None:
    """Seconds until `check` passes, or None if it never does."""
    started = time.monotonic()
    while time.monotonic() - started < timeout:
        try:
            if check():
                return time.monotonic() - started
        except OSError:
            pass
        time.sleep(3)
    return None


def traced() -> bool:
    services = control.request("GET", f"{JAEGER}/api/services")["data"] or []
    return set(control.PORTS) <= set(services)


def verify(name: str) -> str | None:
    """Run one scenario. Returns a reason for failure, or None on success."""
    symptom = SYMPTOMS[name]
    if wait_for(healthy, RECOVERY_TIMEOUT) is None:
        return "system was not healthy before injecting"

    since = time.time_ns()
    control.inject(name)
    try:
        seen = wait_for(lambda: query(symptom.metric) >= symptom.at_least, SYMPTOM_TIMEOUT)
        if seen is None:
            return f"metric never reached {symptom.at_least:g}"
        if symptom.log_text:
            found = wait_for(lambda: logged(symptom.log_service, symptom.log_text, since), 30)
            if found is None:
                return f"no '{symptom.log_text}' log from {symptom.log_service}"
        print(f"  symptom visible after {seen:.0f}s")
    finally:
        control.clear()

    recovered = wait_for(healthy, RECOVERY_TIMEOUT)
    if recovered is None:
        return "system did not recover after clearing"
    print(f"  recovered after {recovered:.0f}s")
    return None


def run(names: list[str]) -> int:
    control.clear()
    if wait_for(healthy, RECOVERY_TIMEOUT) is None:
        print("FAIL: the system is not healthy. Is 'docker compose up -d' running?")
        return 1
    if wait_for(traced, 30) is None:
        print("FAIL: traces from all four services have not reached Jaeger")
        return 1
    print("Baseline healthy; traces present from all services.")

    failures = 0
    for name in names:
        print(name, flush=True)
        reason = verify(name)
        print(f"  {'PASS' if reason is None else 'FAIL: ' + reason}", flush=True)
        failures += reason is not None
    print(f"\n{len(names) - failures}/{len(names)} scenarios verified")
    return 1 if failures else 0
