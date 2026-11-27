"""shopfront: the small web service that breaks.

It reads its live release, feature flags and config from the control plane,
caches products in Redis and stores orders in Postgres. It exposes
/health and /metrics for the watcher and the agent. Logs go to stdout, so the
agent reads them through the Docker gate like an engineer would with
`docker logs`.

The scenario faults are real behaviour, not canned responses:
  s1  new_checkout flag on      -> POST /orders raises in the new code path
  s2  corrupt cache entries     -> GET /orders fails to decode cached data
  s3  redis stopped             -> cache connection refused
  s4  release v1.4              -> memory grows per request until requests fail
  s5  bad config snapshot       -> redis_url points at a host that does not exist
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import traceback
from collections import deque

import httpx
import psycopg
import redis
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

CONTROLPLANE = os.environ.get("CONTROLPLANE_URL", "http://controlplane:8000")
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://shop:shop@postgres:5432/shop")
LEAK_LIMIT_MB = float(os.environ.get("LEAK_LIMIT_MB", "120"))
STARTED = time.time()

logging.basicConfig(stream=sys.stdout, level=logging.INFO, format="%(asctime)s %(levelname)s shopfront %(message)s")
log = logging.getLogger("shopfront")

app = FastAPI(title="shopfront")

# ------------------------------------------------------------------ state

_state_cache: dict = {"at": 0.0, "value": None}
_leak: list[bytes] = []
_metrics_lock = threading.Lock()
# one bucket per 10 seconds, last 15 minutes
_buckets: deque = deque(maxlen=90)


def live_state() -> dict:
    """Release/flags/config from the control plane, cached for 2 seconds."""
    if time.time() - _state_cache["at"] < 2 and _state_cache["value"]:
        return _state_cache["value"]
    try:
        v = httpx.get(f"{CONTROLPLANE}/state", timeout=2).json()
        _state_cache.update(at=time.time(), value=v)
    except Exception as e:  # keep serving with the last known state
        log.warning("control plane unreachable, using last known state: %s", e)
        if not _state_cache["value"]:
            return {"release": "unknown", "flags": {}, "config": {"redis_url": "redis://redis:6379/0"}}
    return _state_cache["value"]


def cache() -> redis.Redis:
    url = live_state()["config"].get("redis_url", "redis://redis:6379/0")
    return redis.Redis.from_url(url, socket_timeout=1, socket_connect_timeout=1)


def db() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, connect_timeout=2)


def leak_mb() -> float:
    return sum(len(b) for b in _leak) / 1_048_576


def _bucket() -> dict:
    now = int(time.time() // 10 * 10)
    if not _buckets or _buckets[-1]["t"] != now:
        _buckets.append({"t": now, "requests": 0, "errors": 0, "lat_ms": []})
    return _buckets[-1]


@app.middleware("http")
async def measure(request: Request, call_next):
    if request.url.path in ("/health", "/metrics"):
        return await call_next(request)
    t0 = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        ms = (time.perf_counter() - t0) * 1000
        with _metrics_lock:
            b = _bucket()
            b["requests"] += 1
            b["errors"] += 1 if status >= 500 else 0
            b["lat_ms"].append(ms)
        log.info('%s %s status=%d duration_ms=%.0f release=%s', request.method, request.url.path, status, ms, live_state()["release"])


# ---------------------------------------------------------------- business


def _products_from_db() -> list[dict]:
    with db() as conn:
        rows = conn.execute("SELECT id, name, price_cents FROM products ORDER BY id").fetchall()
    return [{"id": r[0], "name": r[1], "price_cents": r[2]} for r in rows]


@app.get("/orders")
def list_products_for_order():
    st = live_state()
    if st["release"] == "v1.4":
        _leak.append(b"x" * 262_144)  # recommendations cache that is never evicted
        if leak_mb() > LEAK_LIMIT_MB:
            log.error("MemoryError: recommendations cache size %.0f MB exceeds limit, request aborted", leak_mb())
            return JSONResponse({"error": "memory pressure"}, status_code=503)
    try:
        c = cache()
        raw = c.get("products:all")
        if raw is None:
            products = _products_from_db()
            c.set("products:all", json.dumps(products), ex=int(st["config"].get("cache_ttl_s", 300)))
        else:
            products = json.loads(raw)
        return {"products": products, "release": st["release"]}
    except redis.ConnectionError as e:
        log.error("redis.exceptions.ConnectionError: cache unreachable at %s: %s", st["config"].get("redis_url"), e)
        return JSONResponse({"error": "cache unavailable"}, status_code=503)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        log.error("Traceback (most recent call last):\n  File \"shopfront/app.py\", line 120, in list_products_for_order\n    products = json.loads(raw)\njson.decoder.JSONDecodeError: cached value for products:all is not valid JSON: %s", e)
        return JSONResponse({"error": "internal error"}, status_code=500)


@app.post("/orders")
async def create_order(request: Request):
    st = live_state()
    body = await request.json()
    try:
        if st["flags"].get("new_checkout"):
            # the new checkout path reads a field the clients do not send yet
            discount = body["promo"]["discount_pct"]  # KeyError for every current client
            total = int(body["qty"] * 1000 * (100 - discount) / 100)
        else:
            total = int(body.get("qty", 1)) * 1000
        with db() as conn:
            conn.execute("INSERT INTO orders (product_id, qty, total_cents) VALUES (%s, %s, %s)", (body.get("product_id", 1), body.get("qty", 1), total))
        return {"ok": True, "total_cents": total}
    except KeyError as e:
        log.error("Traceback (most recent call last):\n  File \"shopfront/checkout.py\", line 41, in new_checkout_total\n    discount = body['promo']['discount_pct']\nKeyError: %s", e)
        return JSONResponse({"error": "internal error"}, status_code=500)
    except psycopg.Error as e:
        log.error("database error: %s", e)
        return JSONResponse({"error": "database unavailable"}, status_code=503)


# ------------------------------------------------------------ observability


@app.get("/health")
def health():
    st = live_state()
    checks = {}
    try:
        cache().ping()
        checks["cache"] = "ok"
    except Exception as e:
        checks["cache"] = f"error: {type(e).__name__}"
    try:
        with db() as conn:
            conn.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = f"error: {type(e).__name__}"
    ok = all(v == "ok" for v in checks.values())
    return JSONResponse(
        {"status": "ok" if ok else "degraded", "checks": checks, "release": st["release"], "uptime_s": int(time.time() - STARTED)},
        status_code=200 if ok else 503,
    )


@app.get("/metrics")
def metrics(window_s: int = 300):
    now = time.time()
    with _metrics_lock:
        series = []
        for b in _buckets:
            if b["t"] < now - min(window_s, 900):
                continue
            lat = sorted(b["lat_ms"])
            p95 = lat[int(len(lat) * 0.95) - 1] if lat else 0.0
            series.append({
                "t": time.strftime("%H:%M:%S", time.gmtime(b["t"])),
                "ts": b["t"],
                "requests": b["requests"],
                "errors": b["errors"],
                "error_rate": round(b["errors"] / b["requests"], 3) if b["requests"] else 0.0,
                "p95_ms": round(p95, 1),
            })
    return {
        "service": "shopfront",
        "release": live_state()["release"],
        "uptime_s": int(now - STARTED),
        "memory_extra_mb": round(leak_mb(), 1),
        "memory_limit_mb": LEAK_LIMIT_MB,
        "series": series,
    }


@app.on_event("startup")
def startup() -> None:
    for attempt in range(30):
        try:
            with db() as conn:
                conn.execute("CREATE TABLE IF NOT EXISTS products (id int primary key, name text, price_cents int)")
                conn.execute("CREATE TABLE IF NOT EXISTS orders (id serial primary key, product_id int, qty int, total_cents int, created_at timestamptz default now())")
                conn.execute("INSERT INTO products VALUES (1,'Lamp',2500),(2,'Kettle',3900),(3,'Mug',900),(4,'Rug',8900),(5,'Clock',4200) ON CONFLICT DO NOTHING")
            log.info("startup complete, release=%s", live_state()["release"])
            return
        except Exception as e:
            log.warning("waiting for database (%d): %s", attempt, e)
            time.sleep(1)
    log.error("database never became ready: %s", traceback.format_exc(limit=1))
