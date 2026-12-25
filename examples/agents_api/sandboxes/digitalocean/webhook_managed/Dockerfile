FROM python:3.14-slim

WORKDIR /app
COPY examples/agents_api/sandboxes/digitalocean/environment.yaml ./examples/agents_api/sandboxes/digitalocean/environment.yaml
COPY examples/agents_api/sandboxes/digitalocean/webhook_managed/handler.py ./examples/agents_api/sandboxes/digitalocean/webhook_managed/handler.py
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /usr/local/bin/uv
RUN uv pip install --system --no-cache -r examples/agents_api/sandboxes/digitalocean/webhook_managed/handler.py

EXPOSE 8080
CMD ["python", "examples/agents_api/sandboxes/digitalocean/webhook_managed/handler.py"]
