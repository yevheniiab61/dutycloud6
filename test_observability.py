"""Модульний тест observability.py без Docker: python test_observability.py"""
import io
import json
import logging
import os
import time

os.environ["OTEL_ENABLED"] = "false"
from flask import Flask, jsonify

import observability as ob

app = Flask(__name__)
buf = io.StringIO()
ob.init_observability(app, "schedule-service", prefix="/api/schedule")
logging.getLogger().handlers[0].stream = buf


@app.get("/api/schedule/health")
def health(): return jsonify(ok=1)


@app.get("/api/schedule/sagas")
def sagas(): return jsonify(items=[])


c = app.test_client()
fail = 0


def check(name, cond):
    global fail
    print("PASS" if cond else "FAIL", name)
    fail += not cond


for _ in range(5):
    c.get("/api/schedule/sagas")
c.get("/api/schedule/health")
m = c.get("/metrics").data.decode()
check("лічильник запитів із мітками service/replica/path/status",
      'dutycloud_http_requests_total{method="GET",path="/api/schedule/sagas",replica=' in m and 'status="200"' in m)
check("гістограма латентності (_bucket)", "dutycloud_http_request_duration_seconds_bucket" in m)
check("CPU/пам'ять процесу (process_*)", "process_resident_memory_bytes" in m)
check("/metrics не рахується у власних метриках", 'path="/metrics"' not in m)
lines = [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]
check("структурований JSON-лог запиту", any(l.get("msg") == "request" and l.get("status") == 200 and l.get("service") == "schedule-service" for l in lines))
check("/health не засмічує логи", not any(l.get("path", "").endswith("/health") for l in lines))
r = c.post("/api/schedule/chaos", json={"delay_ms": 300, "error_rate": 0})
t = time.perf_counter(); c.get("/api/schedule/sagas"); d = time.perf_counter() - t
check("chaos: затримка 300 мс застосована", d >= 0.29)
check("chaos: /health без затримки", (lambda t0: (c.get("/api/schedule/health"), time.perf_counter() - t0)[1] < 0.1)(time.perf_counter()))
c.post("/api/schedule/chaos", json={"delay_ms": 0, "error_rate": 1})
check("chaos: error_rate=1 -> 500", c.get("/api/schedule/sagas").status_code == 500)
c.post("/api/schedule/chaos", json={"delay_ms": 0, "error_rate": 0})
check("chaos скинуто (відкат)", c.get("/api/schedule/sagas").status_code == 200)
print("помилок:", fail)
raise SystemExit(1 if fail else 0)
