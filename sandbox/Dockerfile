# syntax=docker/dockerfile:1
# One small image for every sandbox service (control plane, shopfront,
# docker gate, traffic). The compose file picks the command.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# The optional "ca" build secret is only for building behind a TLS-intercepting
# proxy (see scripts/build-behind-proxy.sh). Normal builds ignore it.
RUN --mount=type=secret,id=ca,required=false \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir "fastapi==0.115.*" "uvicorn==0.32.*" "httpx==0.28.*" "redis==5.2.*" "psycopg[binary]==3.2.*"
WORKDIR /app
COPY . /app
