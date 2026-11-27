# syntax=docker/dockerfile:1
# The Nightshift agent (server, dashboard, watcher and CLI share this image).
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
# Optional "ca" build secret: only for building behind a TLS-intercepting proxy.
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir .
COPY policy ./policy
COPY runbooks ./runbooks
# Runs as an unprivileged user; it has no Docker socket and no database credentials.
RUN useradd --create-home nightshift && mkdir -p /app/run /app/traces /app/reports && chown -R nightshift /app/run /app/traces /app/reports
USER nightshift
EXPOSE 8080
CMD ["nightshift", "serve"]
