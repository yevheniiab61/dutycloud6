"""Спостережуваність DutyCloud (ЛР №6): метрики Prometheus, структуровані JSON-логи з trace_id, трасування OpenTelemetry -> Jaeger,
chaos-хук для демонстрації деградації.

Підключення до сервісу (після app = Flask(...)):
    from observability import init_observability
    init_observability(app, "schedule-service", prefix="/api/schedule")
"""
import json
import logging
import os
import random
import socket
import sys
import time
from datetime import datetime, timezone

from flask import Response, g, jsonify, request
from opentelemetry import trace
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

HOST = socket.gethostname()  # ім'я контейнера = ідентифікатор репліки
OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://jaeger:4318")
TRACING = os.getenv("OTEL_ENABLED", "true").lower() == "true"
BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)

REQS = Counter("dutycloud_http_requests_total", "HTTP-запити", ["service", "replica", "method", "path", "status"])
LAT = Histogram("dutycloud_http_request_duration_seconds", "Тривалість HTTP-запитів",
                ["service", "replica", "method", "path"], buckets=BUCKETS)

# Керована деградація для демонстрації алертів і авто-відкату (змінюється через POST <prefix>/chaos)
CHAOS = {"delay_ms": int(os.getenv("CHAOS_DELAY_MS", "0")), "error_rate": float(os.getenv("CHAOS_ERROR_RATE", "0"))}


class JsonFormatter(logging.Formatter):
    def __init__(self, service):
        super().__init__()
        self.service = service

    def format(self, record):
        d = {"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
             "level": record.levelname, "service": self.service, "replica": HOST,
             "logger": record.name, "msg": record.getMessage()}
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            d["trace_id"] = format(ctx.trace_id, "032x")
            d["span_id"] = format(ctx.span_id, "016x")
        extra = getattr(record, "http", None)
        if extra:
            d.update(extra)
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d, ensure_ascii=False)


def _trace_id():
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else ""


def _setup_logging(app, service):
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    app.logger.handlers = []        # логи Flask йдуть через кореневий JSON-обробник
    app.logger.propagate = True
    app.logger.setLevel(logging.INFO)


def _setup_tracing(app, service):
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.flask import FlaskInstrumentor
    from opentelemetry.instrumentation.requests import RequestsInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": service, "service.instance.id": HOST}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=OTLP_ENDPOINT.rstrip("/") + "/v1/traces")))
    trace.set_tracer_provider(provider)
    FlaskInstrumentor().instrument_app(app, excluded_urls="metrics,health")  # вхідні запити + W3C traceparent
    RequestsInstrumentor().instrument()                                       # вихідні HTTP-виклики передають traceparent


def init_observability(app, service, prefix=None):
    _setup_logging(app, service)
    if TRACING:
        try:
            _setup_tracing(app, service)
        except Exception:  # трасування не повинно ламати сервіс
            logging.getLogger("observability").exception("не вдалось ініціалізувати трасування")
    access = logging.getLogger("dutycloud.access")
    chaos_path = f"{prefix}/chaos" if prefix else None

    def exempt(path):
        p = path.rstrip("/")
        return p == "/metrics" or p.endswith("/health") or p == chaos_path

    def start():
        g._obs_t0 = time.perf_counter()
        if exempt(request.path):
            return None
        if CHAOS["delay_ms"] > 0:
            time.sleep(CHAOS["delay_ms"] / 1000.0)
        if CHAOS["error_rate"] > 0 and random.random() < CHAOS["error_rate"]:
            return jsonify(error="chaos_injected"), 500
        return None

    def end(resp):
        if request.path.rstrip("/") == "/metrics":
            return resp
        t0 = getattr(g, "_obs_t0", None)
        dur = (time.perf_counter() - t0) if t0 else 0.0
        rule = request.url_rule.rule if request.url_rule else "unmatched"
        REQS.labels(service, HOST, request.method, rule, str(resp.status_code)).inc()
        LAT.labels(service, HOST, request.method, rule).observe(dur)
        tid = _trace_id()
        if tid:
            resp.headers["X-Trace-Id"] = tid
        if not rule.endswith("/health"):
            level = logging.ERROR if resp.status_code >= 500 else logging.INFO
            access.log(level, "request", extra={"http": {"method": request.method, "path": request.path,
                                                         "status": resp.status_code, "duration_ms": round(dur * 1000, 1)}})
        return resp

    # наш before_request має виконуватись першим (до перевірки JWT), щоб вимір часу охоплював усе
    app.before_request_funcs.setdefault(None, []).insert(0, start)
    app.after_request(end)

    @app.get("/metrics", endpoint=f"metrics_{service}")
    def metrics():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    if prefix:
        @app.route(chaos_path, methods=["GET", "POST"], endpoint=f"chaos_{service}")
        def chaos():
            if request.method == "POST":
                body = request.get_json(silent=True) or {}
                CHAOS["delay_ms"] = max(0, min(int(body.get("delay_ms", CHAOS["delay_ms"])), 10000))
                CHAOS["error_rate"] = max(0.0, min(float(body.get("error_rate", CHAOS["error_rate"])), 1.0))
                logging.getLogger("dutycloud.chaos").warning("chaos оновлено: %s", json.dumps(CHAOS))
            return jsonify(service=service, replica=HOST, **CHAOS)
