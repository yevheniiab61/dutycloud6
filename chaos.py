"""Керована деградація координатора (schedule-service) для демонстрації алертів і авто-відкату.
python chaos.py latency 800    # додати 800 мс до кожного запиту
python chaos.py errors 0.4     # 40% відповідей 500
python chaos.py reset          # скинути (ручний відкат)
python chaos.py status
Потрібен токен admin зі scope schedule:write (інакше ЛР5 поверне 403)."""
import json
import os
import sys

import requests

GW = os.getenv("GATEWAY", "http://localhost:8000").rstrip("/")
KC = os.getenv("KC_LOCAL_URL", "http://localhost:8180").rstrip("/")


def token():
    try:
        r = requests.post(f"{KC}/realms/dutycloud/protocol/openid-connect/token", timeout=5, data={
            "grant_type": "password", "client_id": "dutycloud-test", "username": "admin", "password": "admin123",
            "scope": "openid schedule:read schedule:write"})
        r.raise_for_status()
        return r.json()["access_token"]
    except Exception as e:
        print("[!] токен не отримано, пробую без нього:", e)
        return None


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("latency", "errors", "reset", "status"):
        sys.exit(__doc__)
    cmd = sys.argv[1]
    t = token()
    h = {"Authorization": f"Bearer {t}"} if t else {}
    url = f"{GW}/api/schedule/chaos"
    if cmd == "status":
        r = requests.get(url, headers=h, timeout=10)
    else:
        body = {"reset": {"delay_ms": 0, "error_rate": 0}}.get(cmd) or (
            {"delay_ms": int(sys.argv[2])} if cmd == "latency" else {"error_rate": float(sys.argv[2])})
        r = requests.post(url, headers=h, json=body, timeout=10)
    print(r.status_code, json.dumps(r.json(), ensure_ascii=False))


if __name__ == "__main__":
    main()
