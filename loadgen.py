"""Генератор навантаження: створює трафік для графіків і розподілених трас.
python loadgen.py [--duration 300] [--rps 4]
Запити: публічний /api/schedule/chain (3 сервіси, одна траса), а також /sagas і /inbox із токеном Keycloak."""
import argparse
import os
import threading
import time
from collections import Counter

import requests

GW = os.getenv("GATEWAY", "http://localhost:8000").rstrip("/")
KC = os.getenv("KC_LOCAL_URL", "http://localhost:8180").rstrip("/")
stats, lock = Counter(), threading.Lock()
lat = []


def token():
    r = requests.post(f"{KC}/realms/dutycloud/protocol/openid-connect/token", timeout=5, data={
        "grant_type": "password", "client_id": "dutycloud-test", "username": "admin", "password": "admin123",
        "scope": "openid schedule:read notification:read"})
    r.raise_for_status()
    return r.json()["access_token"]


def worker(path, rps, end, auth, holder):
    while time.time() < end:
        t0 = time.time()
        try:
            h = {"Authorization": f"Bearer {holder['t']}"} if auth else {}
            code = requests.get(GW + path, headers=h, timeout=15).status_code
        except Exception:
            code = "ERR"
        with lock:
            stats[(path, code)] += 1
            lat.append(time.time() - t0)
        time.sleep(max(0, 1 / rps - (time.time() - t0)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--duration", type=int, default=300)
    ap.add_argument("--rps", type=float, default=4, help="запитів/с на кожен ендпоінт")
    a = ap.parse_args()
    holder = {"t": None}
    try:
        holder["t"] = token()
    except Exception as e:
        print("[!] токен Keycloak не отримано, захищені ендпоінти пропущено:", e)
    end = time.time() + a.duration
    plan = [("/api/schedule/chain?text=load", False)]
    if holder["t"]:
        plan += [("/api/schedule/sagas", True), ("/api/notifications/inbox", True)]
    for p, auth in plan:
        threading.Thread(target=worker, args=(p, a.rps, end, auth, holder), daemon=True).start()
    print(f"Навантаження {a.duration} с, ~{a.rps} rps на ендпоінт. Ctrl+C - зупинити.")
    last = time.time()
    try:
        while time.time() < end:
            time.sleep(1)
            if holder["t"] and time.time() - last > 240:
                holder["t"], last = token(), time.time()
            if int(time.time()) % 10 == 0:
                with lock:
                    avg = sum(lat[-100:]) / max(1, len(lat[-100:]))
                    print(time.strftime("%H:%M:%S"), dict(stats), f"сер. латентність {avg * 1000:.0f} мс")
                time.sleep(1)
    except KeyboardInterrupt:
        pass
    print("Готово:", dict(stats))


if __name__ == "__main__":
    main()
