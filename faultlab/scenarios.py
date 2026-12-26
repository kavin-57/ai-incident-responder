"""The incidents that can be staged, and the correct answer for each.

This file is the answer key. The incident responder must never be given access to
it: the agent works from telemetry, and the scoring harness compares its
conclusion with `service` and `root_cause` afterwards.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Scenario:
    name: str
    service: str  # where the root cause is
    root_cause: str
    fault: str | None = None  # None means the container itself is stopped


SCENARIOS = {
    scenario.name: scenario
    for scenario in (
        Scenario(
            "slow-payment-processor",
            "payments",
            "The external card processor is responding slowly, so orders time out waiting.",
            "slow_processor",
        ),
        Scenario(
            "payment-processor-errors",
            "payments",
            "The external card processor is resetting connections.",
            "processor_errors",
        ),
        Scenario(
            "db-connection-leak",
            "inventory",
            "Inventory leaks database connections until its pool is exhausted.",
            "db_pool_leak",
        ),
        Scenario(
            "db-table-lock",
            "inventory",
            "Another database session holds an exclusive lock on the stock table.",
            "db_lock",
        ),
        Scenario(
            "cpu-saturation",
            "orders",
            "CPU-heavy work on the event loop stalls every request to orders.",
            "cpu_hog",
        ),
        Scenario(
            "bad-dependency-config",
            "orders",
            "Orders is configured with the wrong address for the payments service.",
            "bad_config",
        ),
        Scenario(
            "gateway-memory-leak",
            "gateway",
            "The gateway retains memory on every request and is eventually killed.",
            "memory_leak",
        ),
        Scenario(
            "payments-down",
            "payments",
            "The payments service is not running.",
        ),
    )
}
