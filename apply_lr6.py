"""Підключає observability.py до сервісів DutyCloud (ЛР №6). Запуск з кореня проєкту: python apply_lr6.py
Копіює модуль, додає залежності, виправляє COPY у Dockerfile, вставляє init_observability в app.py (резервна копія app.py.bak6)."""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path.cwd()
SRC = Path(__file__).resolve().parent / "observability.py"
SERVICES = {
    "schedule-service": 'init_observability(app, "schedule-service", prefix="/api/schedule")',
    "notification-service": 'init_observability(app, "notification-service", prefix="/api/notifications")',
    "identity-service": 'init_observability(app, "identity-service", prefix="/api/identity")',
}
REQS = ["prometheus-client==0.21.0", "opentelemetry-sdk==1.27.0", "opentelemetry-exporter-otlp-proto-http==1.27.0",
        "opentelemetry-instrumentation-flask==0.48b0", "opentelemetry-instrumentation-requests==0.48b0"]

done = 0
for name, call in SERVICES.items():
    d = ROOT / name
    if not d.is_dir():
        print(f"[!] немає каталогу {name} - запустіть скрипт із кореня проєкту (де docker-compose.yml)"); continue
    shutil.copy(SRC, d / "observability.py")
    print(f"[{name}] observability.py скопійовано")

    req = d / "requirements.txt"
    text = req.read_text(encoding="utf-8") if req.exists() else ""
    add = [r for r in REQS if r.split("==")[0].lower() not in text.lower()]
    if add:
        req.write_text(text.rstrip("\n") + "\n" + "\n".join(add) + "\n", encoding="utf-8")
    print(f"[{name}] requirements.txt: додано {len(add)} пакетів")

    df = d / "Dockerfile"
    dt = df.read_text(encoding="utf-8")
    if "observability.py" in dt:
        print(f"[{name}] Dockerfile вже містить observability.py")
    elif re.search(r"^COPY app\.py security\.py \./?\s*$", dt, re.M):
        df.write_text(re.sub(r"^COPY app\.py security\.py \./?\s*$", "COPY app.py security.py observability.py ./", dt, flags=re.M), encoding="utf-8")
        print(f"[{name}] Dockerfile: COPY app.py security.py observability.py ./")
    elif re.search(r"^COPY app\.py \.\s*$", dt, re.M):
        df.write_text(re.sub(r"^COPY app\.py \.\s*$", "COPY app.py observability.py ./", dt, flags=re.M), encoding="utf-8")
        print(f"[{name}] Dockerfile: COPY app.py observability.py ./")
    else:
        print(f"[!] [{name}] у Dockerfile не знайдено рядок COPY app.py ... - додайте 'COPY observability.py .' вручну")

    app = d / "app.py"
    at = app.read_text(encoding="utf-8")
    if "init_observability" in at:
        print(f"[{name}] app.py вже підключено"); done += 1; continue
    m = re.search(r"^[ \t]*init_security\(.*\)[ \t]*$", at, re.M) or re.search(r"^app\s*=\s*Flask\(.*\)[ \t]*$", at, re.M)
    if not m:
        print(f"[!] [{name}] не знайдено місце вставки. Додайте в app.py після app = Flask(...):\n"
              f"    from observability import init_observability\n    {call}"); continue
    shutil.copy(app, d / "app.py.bak6")
    ins = f"{m.group(0)}\nfrom observability import init_observability  # ЛР6: метрики, JSON-логи, трасування\n{call}"
    app.write_text(at[:m.start()] + ins + at[m.end():], encoding="utf-8")
    print(f"[{name}] app.py: додано init_observability (резервна копія app.py.bak6)")
    done += 1

print(f"\nПідключено сервісів: {done} з {len(SERVICES)}")
print("Далі: docker compose up -d --build")
sys.exit(0 if done else 1)
