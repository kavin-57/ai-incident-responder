# AI Incident Responder

Agents that investigate failures in running microservices using logs, metrics and
traces, then propose a fix for a human to approve.

**Status:** stage 1 of 4. The test environment is built; the agents are not yet.

| Stage | What it adds | State |
|---|---|---|
| 1 | Microservices, monitoring and switchable faults | Done |
| 2 | A single investigating agent and a scoring harness | Next |
| 3 | Specialist agents, compared against the single agent | Planned |
| 4 | Dashboard, human approval for fixes, published results | Planned |

## The lab

```
loadgen ─> gateway ─┬─> orders ─┬─> inventory ─> postgres
                    │           └─> payments ─> (simulated card processor)
                    └─> inventory

metrics: Prometheus    logs: Loki    traces: Jaeger
```

## Run it

Needs Docker (with about 2 GB of memory free) and Python 3.11 or newer.

```sh
docker compose up -d --build
python -m faultlab list
python -m faultlab inject db-connection-leak
python -m faultlab status
python -m faultlab clear
```

| Where | Address |
|---|---|
| Shop API | http://localhost:8000/products |
| Alerts and metrics | http://localhost:9090/alerts |
| Traces | http://localhost:16686 |
| Logs (API) | http://localhost:3100 |

Stop everything with `docker compose down`.

## Incidents

| Scenario | Root cause is in | What happens |
|---|---|---|
| `slow-payment-processor` | payments | Processor latency causes timeouts upstream |
| `payment-processor-errors` | payments | Processor resets connections |
| `db-connection-leak` | inventory | Connection pool is exhausted |
| `db-table-lock` | inventory | Another session locks the stock table |
| `cpu-saturation` | orders | CPU work stalls the event loop |
| `bad-dependency-config` | orders | Wrong address for payments |
| `gateway-memory-leak` | gateway | Memory grows until the container is killed |
| `payments-down` | payments | The service is stopped |

Several are chosen to look alike. A stopped service and a wrong address produce
similar log lines in `orders`, and a table lock also exhausts the connection pool.
Telling them apart takes evidence from more than one source.

## Keeping the evaluation honest

- Logs, metrics and traces show symptoms only. Turning a fault on or off is never
  logged, traced or counted, and a test enforces this.
- The answer key is [`faultlab/scenarios.py`](faultlab/scenarios.py). The agent
  is given telemetry access only, never this repository or the admin endpoints.

## Test it

```sh
pip install -r requirements-dev.txt
pytest                      # fault behaviour, no Docker needed
python -m faultlab verify   # every incident appears in telemetry and recovers
```

`verify` needs the lab running and takes several minutes.

## Limits

This is a local lab. The faults are deliberately injected, traffic is synthetic,
and the admin endpoints have no authentication, so ports are bound to localhost.
Do not expose it to a network.
