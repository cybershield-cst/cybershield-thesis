"""OpenTelemetry instrumentation setup for CyberShield Transfer.

Instruments:
- TracerProvider & Resource (service name, environment)
- OTLP HTTP span exporter (when OTEL_EXPORTER_OTLP_ENDPOINT is configured)
- FastAPI (HTTP requests and routes)
- SQLAlchemy (Database queries and transactions)
- Pika (RabbitMQ publish/consume with W3C traceparent propagation)
- Redis (Keystore and cache operations)
"""
import logging
import os
from typing import Any

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.pika import PikaInstrumentor
from opentelemetry.instrumentation.redis import RedisInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import SERVICE_NAME, SERVICE_VERSION, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from app.config import settings

log = logging.getLogger("cst.telemetry")
_initialized = False


def init_telemetry(service_name: str, app: Any = None, engine: Any = None) -> None:
    """Initialize OpenTelemetry tracer and instrument libraries if endpoint configured."""
    global _initialized
    if _initialized:
        return

    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or settings.otel_exporter_otlp_endpoint
    if not endpoint:
        log.info("OTEL_EXPORTER_OTLP_ENDPOINT not set; OpenTelemetry export disabled")
        return

    traces_url = endpoint if endpoint.endswith("/v1/traces") else f"{endpoint.rstrip('/')}/v1/traces"

    resource = Resource.create({
        SERVICE_NAME: service_name,
        SERVICE_VERSION: "1.0.0",
        "deployment.environment": os.getenv("ENV", "development"),
    })

    provider = TracerProvider(resource=resource)
    try:
        exporter = OTLPSpanExporter(endpoint=traces_url)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
    except Exception as e:
        log.warning("Could not initialize OTLPSpanExporter: %s", e)
        return

    try:
        PikaInstrumentor().instrument()
    except Exception as e:
        log.warning("Pika instrumentation skipped: %s", e)

    try:
        RedisInstrumentor().instrument()
    except Exception as e:
        log.warning("Redis instrumentation skipped: %s", e)

    if engine is not None:
        try:
            SQLAlchemyInstrumentor().instrument(engine=engine)
        except Exception as e:
            log.warning("SQLAlchemy instrumentation skipped: %s", e)

    if app is not None:
        try:
            FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
        except Exception as e:
            log.warning("FastAPI instrumentation skipped: %s", e)

    _initialized = True
    log.info("OpenTelemetry initialized: %s -> %s", service_name, traces_url)
