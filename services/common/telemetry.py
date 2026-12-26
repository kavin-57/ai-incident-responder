"""Logs, traces and metrics shared by every service.

Telemetry is what the incident responder gets to see, so nothing in this module
(or anywhere else) may record which fault is switched on. Symptoms only.
"""

import logging
import os
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS = Counter("http_requests_total", "HTTP requests handled", ["route", "method", "status"])
LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration",
    ["route", "method"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10),
)

# Operational endpoints are left out of traces, metrics and logs.
UNOBSERVED_PREFIXES = ("/metrics", "/health", "/_admin")


def configure_telemetry(app: FastAPI, service: str) -> logging.Logger:
    """Attach metrics and request logging, and export OTLP data when configured."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # The HTTP client logs every call at INFO, which would drown the useful lines.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    log = logging.getLogger(service)

    traces_url = os.getenv("OTLP_TRACES_URL")
    logs_url = os.getenv("OTLP_LOGS_URL")
    if traces_url or logs_url:
        _export_otlp(app, service, traces_url, logs_url)

    @app.middleware("http")
    async def observe(request: Request, call_next):
        if request.url.path.startswith(UNOBSERVED_PREFIXES):
            return await call_next(request)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("unhandled error on %s %s", request.method, request.url.path)
            response = JSONResponse({"detail": "internal server error"}, status_code=500)
        elapsed = time.perf_counter() - started
        route = getattr(request.scope.get("route"), "path", "unmatched")
        REQUESTS.labels(route, request.method, str(response.status_code)).inc()
        LATENCY.labels(route, request.method).observe(elapsed)
        level = logging.ERROR if response.status_code >= 500 else logging.INFO
        log.log(
            level,
            "%s %s -> %s in %.0fms",
            request.method,
            route,
            response.status_code,
            elapsed * 1000,
        )
        return response

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return log


def _export_otlp(app: FastAPI, service: str, traces_url: str | None, logs_url: str | None) -> None:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.log_exporter import OTLPLogExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.asyncpg import AsyncPGInstrumentor
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.logging.handler import LoggingHandler
    from opentelemetry.logs import set_logger_provider
    from opentelemetry.sdk.logs import LoggerProvider
    from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({"service.name": service})

    if traces_url:
        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=traces_url))
        )
        trace.set_tracer_provider(tracer_provider)
        FastAPIInstrumentor.instrument_app(app, excluded_urls="metrics,health,_admin")
        HTTPXClientInstrumentor().instrument()
        AsyncPGInstrumentor().instrument()

    if logs_url:
        logger_provider = LoggerProvider(resource=resource)
        logger_provider.add_log_record_processor(
            BatchLogRecordProcessor(OTLPLogExporter(endpoint=logs_url))
        )
        set_logger_provider(logger_provider)
        # Log records pick up the active trace and span ids automatically.
        logging.getLogger().addHandler(
            LoggingHandler(level=logging.INFO, logger_provider=logger_provider)
        )
