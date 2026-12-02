ЛР №6 DutyCloud: спостережуваність і AIOps (Prometheus, Grafana, Loki, Jaeger, OpenTelemetry, n8n)

Розпакуйте в корінь проєкту (де docker-compose.yml), потім:
1. echo "COMPOSE_FILE=docker-compose.yml:docker-compose.override.yml:docker-compose.observability.yml" >> .env
2. python apply_lr6.py
3. docker compose up -d --build
Порти: Grafana 3001 (admin/admin), Prometheus 9090, Alertmanager 9093, Jaeger 16686, n8n 5678.
n8n: токен GitHub у .env як N8N_GITHUB_TOKEN=..., workflow імпортується сам, лишається увімкнути Active.
Навантаження: python loadgen.py ; деградація: python chaos.py latency 800 ; скидання: python chaos.py reset
Модульні тести без Docker: python test_observability.py
