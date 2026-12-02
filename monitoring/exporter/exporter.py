"""Exporter бізнес-метрик DutyCloud: читає журнал саг, outbox і inbox через REST API сервісів і публікує метрики Prometheus."""
import os
import time
from datetime import datetime, timezone

import requests
from prometheus_client import REGISTRY, start_http_server
from prometheus_client.core import GaugeMetricFamily

TOKEN_URL = os.getenv("TOKEN_URL", "http://keycloak:8080/realms/dutycloud/protocol/openid-connect/token")
SCHEDULE = os.getenv("SCHEDULE_URL", "http://schedule-service:5000/api/schedule")
NOTIFY = os.getenv("NOTIFY_URL", "http://notification-service:5002/api/notifications")
USER, PASSWORD = os.getenv("KC_USER", "admin"), os.getenv("KC_PASSWORD", "admin123")
_tok = {"value": None, "exp": 0}


def token():
    if _tok["value"] and time.time() < _tok["exp"]:
        return _tok["value"]
    r = requests.post(TOKEN_URL, data={"grant_type": "password", "client_id": "dutycloud-test", "username": USER,
                                       "password": PASSWORD, "scope": "openid schedule:read notification:read"}, timeout=3)
    r.raise_for_status()
    j = r.json()
    _tok.update(value=j["access_token"], exp=time.time() + j.get("expires_in", 300) - 30)
    return _tok["value"]


def parse_ts(s):
    try:
        d = datetime.fromisoformat(str(s))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except Exception:
        return None


class Collector:
    def collect(self):
        up = 1
        headers = {}
        try:
            headers = {"Authorization": f"Bearer {token()}"}
        except Exception:
            pass  # якщо Keycloak недоступний або захист вимкнено, пробуємо без токена

        def items(url):
            r = requests.get(url, headers=headers, timeout=3)
            r.raise_for_status()
            return r.json().get("items", [])

        try:
            sagas, outbox = items(f"{SCHEDULE}/sagas"), items(f"{SCHEDULE}/outbox")
        except Exception:
            sagas, outbox, up = [], [], 0
        try:
            inbox = items(f"{NOTIFY}/inbox")
        except Exception:
            inbox, up = [], 0

        g = GaugeMetricFamily("dutycloud_sagas", "Саги за станом", labels=["state"])
        for st in ("STARTED", "COMPLETED", "COMPENSATED"):
            g.add_metric([st], sum(1 for s in sagas if s.get("state") == st))
        yield g
        g = GaugeMetricFamily("dutycloud_saga_compensations", "Відкочені саги за причиною", labels=["reason"])
        for reason in {s.get("reason") for s in sagas if s.get("state") == "COMPENSATED"} | {"DLQ", "TIMEOUT"}:
            g.add_metric([str(reason)], sum(1 for s in sagas if s.get("state") == "COMPENSATED" and s.get("reason") == reason))
        yield g
        done = sum(1 for s in sagas if s.get("state") == "COMPLETED")
        comp = sum(1 for s in sagas if s.get("state") == "COMPENSATED")
        yield GaugeMetricFamily("dutycloud_saga_success_ratio", "Частка успішних саг (конверсія)", value=(done / (done + comp)) if done + comp else 1.0)

        g = GaugeMetricFamily("dutycloud_outbox_rows", "Рядки outbox за статусом", labels=["status"])
        for st in ("NEW", "SENDING", "SENT"):
            g.add_metric([st], sum(1 for o in outbox if o.get("status") == st))
        yield g
        now = time.time()
        ages = [now - t for o in outbox if o.get("status") != "SENT" and (t := parse_ts(o.get("created_at"))) is not None]
        yield GaugeMetricFamily("dutycloud_outbox_lag_seconds", "Вік найстарішого недоставленого повідомлення outbox (replication lag)", value=max(ages) if ages else 0.0)

        g = GaugeMetricFamily("dutycloud_inbox_rows", "Записи inbox за статусом", labels=["status"])
        for st in ("done", "failed"):
            g.add_metric([st], sum(1 for i in inbox if i.get("status") == st))
        yield g
        yield GaugeMetricFamily("dutycloud_exporter_up", "1, якщо API сервісів доступні", value=up)


if __name__ == "__main__":
    REGISTRY.register(Collector())
    start_http_server(9100)
    print("exporter слухає :9100", flush=True)
    while True:
        time.sleep(3600)
