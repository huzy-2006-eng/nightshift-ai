"""Watcher: the monitoring that pages Nightshift, so no human starts a run.

Polls shopfront every few seconds and fires an alert to the agent's webhook
when a rule trips. It is deliberately simple and independent of the agent.
"""

from __future__ import annotations

import time

import httpx

from .config import Settings

POLL_S = 3
COOLDOWN_S = 45


def _alert(rule: str, severity: str, summary: str, description: str, observed: dict) -> dict:
    return {
        "source": "watcher",
        "service": "shopfront",
        "rule": rule,
        "severity": severity,
        "summary": summary,
        "description": description,
        "observed": observed,
        "fired_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }


def evaluate(metrics: dict | None, health: dict | None, health_failures: int) -> dict | None:
    if health_failures >= 3:
        checks = (health or {}).get("checks", {})
        return _alert("health_failing", "critical", "shopfront health check failing", f"/health has failed {health_failures} times in a row. Checks: {checks}", {"consecutive_failures": health_failures, "checks": checks})
    if not metrics:
        return None
    series = metrics.get("series", [])[-3:-1]  # the last two complete 10s buckets
    req = sum(b["requests"] for b in series)
    err = sum(b["errors"] for b in series)
    if req >= 8 and err / req >= 0.10:
        rate = round(err / req, 3)
        return _alert("high_error_rate", "critical", f"shopfront error rate {rate:.0%} over the last 20s", f"{err} of {req} requests failed in the last 20 seconds (threshold 10%). Release {metrics.get('release')}.", {"error_rate": rate, "requests": req, "errors": err, "release": metrics.get("release")})
    p95 = [b["p95_ms"] for b in series]
    if p95 and min(p95) > 1500:
        return _alert("high_latency", "warning", f"shopfront p95 latency {max(p95):.0f} ms", "p95 latency above 1500 ms for 20 seconds.", {"p95_ms": max(p95)})
    return None


def run(settings: Settings) -> None:
    last_fired: dict[str, float] = {}
    health_failures = 0
    print(f"watcher: polling {settings.shopfront_url} every {POLL_S}s, paging {settings.nightshift_url}", flush=True)
    with httpx.Client(timeout=4) as c:
        while True:
            metrics = health = None
            try:
                metrics = c.get(f"{settings.shopfront_url}/metrics", params={"window_s": 60}).json()
            except (httpx.HTTPError, ValueError):
                pass
            try:
                r = c.get(f"{settings.shopfront_url}/health")
                health = r.json()
                health_failures = 0 if health.get("status") == "ok" else health_failures + 1
            except (httpx.HTTPError, ValueError):
                health_failures += 1
            alert = evaluate(metrics, health, health_failures)
            if alert and time.time() - last_fired.get(alert["rule"], 0) > COOLDOWN_S:
                try:
                    r = c.post(f"{settings.nightshift_url}/api/alerts", json={"alert": alert})
                    print(f"watcher: fired {alert['rule']} -> {r.status_code} {r.text[:120]}", flush=True)
                    last_fired[alert["rule"]] = time.time()
                except httpx.HTTPError as e:
                    print(f"watcher: could not reach Nightshift: {e}", flush=True)
            time.sleep(POLL_S)
