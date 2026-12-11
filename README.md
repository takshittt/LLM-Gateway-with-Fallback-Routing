# LLM Gateway

One proxy that every LLM request goes through, with per-team API keys, budgets, rate limits and fallback routing.

Stack: FastAPI · httpx · Redis · OpenTelemetry + Prometheus · Grafana

## Run locally

```bash
cp .env.example .env          # then put your real OpenAI key in .env
uv sync                       # install dependencies
docker compose up -d          # start Redis
uv run llm-gateway            # start the server on http://127.0.0.1:8000
```

Check it: open http://127.0.0.1:8000/docs, or `curl http://127.0.0.1:8000/health`.

## Tests

```bash
uv run pytest
```
