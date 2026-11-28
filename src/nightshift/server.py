"""HTTP server: alert webhook, kill switch, approvals, live event stream and
the monitoring dashboard. Binds to 127.0.0.1 by default."""

from __future__ import annotations

import asyncio
import json
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from .audit import Audit
from .config import Settings
from .ingest import AlertError, validate_alert
from .killswitch import KillSwitch
from .orchestrator import Orchestrator
from .policy import Policy

STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    s = settings or Settings()
    s.ensure_dirs()
    audit = Audit(s.traces_dir)
    kill = KillSwitch(s.run_dir, audit)
    policy = Policy(s.policy_file)
    orch = Orchestrator(s, audit, kill, policy)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher = asyncio.create_task(kill.watch_file())

        async def sweep_approvals() -> None:
            while True:
                await asyncio.sleep(5)
                orch.expire_approvals()

        sweeper = asyncio.create_task(sweep_approvals())
        audit.emit(None, "system", "startup", f"Nightshift started (model={s.model if s.llm != 'mock' else 'mock-scripted'}, policy={s.policy_file})", {"llm": s.llm, "model": s.model, "rpm": s.requests_per_minute})
        yield
        watcher.cancel()
        sweeper.cancel()
        await orch.pager.drain(timeout=10)
        await orch.http.aclose()

    app = FastAPI(title="Nightshift", lifespan=lifespan)
    app.state.orch = orch
    app.state.kill = kill
    app.state.audit = audit

    @app.get("/")
    async def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/api/state")
    async def state():
        return {
            "halted": kill.halted,
            "mode": orch.s.mode,
            "pager": orch.pager.describe(),
            "halt_reason": kill.reason,
            "llm": orch.s.llm,
            "model": orch.s.model if orch.s.llm != "mock" else "mock-scripted",
            "rpm": orch.s.requests_per_minute,
            "model_calls_total": orch.total_model_calls,
            "incidents": [i.summary() for i in sorted(orch.incidents.values(), key=lambda x: x.started_at, reverse=True)],
            "approvals": [a.__dict__ for a in orch.approvals.values()],
            "now": time.time(),
        }

    @app.post("/api/alerts", status_code=202)
    async def alerts(request: Request):
        try:
            body = await request.json()
        except ValueError:
            audit.emit(None, "ingest", "alert_rejected", "Rejected alert: body is not valid JSON", None)
            raise HTTPException(400, "body is not valid JSON")
        raw = body.get("alert") if isinstance(body, dict) and "alert" in body else body
        try:
            alert = validate_alert(raw)
        except AlertError as e:
            audit.emit(None, "ingest", "alert_rejected", f"Rejected malformed alert: {e}", {"raw": raw})
            raise HTTPException(422, f"malformed alert: {e}")
        if kill.halted:
            audit.emit(None, "ingest", "alert_rejected", f"Alert received while halted, not started: {alert['summary']}", alert)
            raise HTTPException(503, "Nightshift is halted by the kill switch")
        if (open_inc := orch.open_incident_for(alert["service"], alert.get("fingerprint"))) is not None:
            audit.emit(None, "ingest", "alert_deduplicated", f"Alert for {alert['service']} folded into open {open_inc.id}", alert)
            return {"deduplicated": True, "incident": open_inc.id}
        attachments = body.get("attachments", []) if isinstance(body, dict) else []
        inc = orch.new_incident(alert, attachments)
        orch.start(inc)
        return {"incident": inc.id}

    @app.get("/api/incidents/{iid}")
    async def incident(iid: str):
        inc = orch.incidents.get(iid)
        if inc is None:
            raise HTTPException(404, "unknown incident")
        p = audit.path_for(iid)
        events = [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []
        return {"incident": inc.summary(), "events": events}

    # ---------------------------------------------------- read-only insights
    @app.get("/api/scorecard")
    async def scorecard_view(include_mock: bool = False):
        from .insights import scorecard

        return scorecard(s.traces_dir, include_mock=include_mock or s.llm == "mock")

    @app.get("/api/handover")
    async def handover_view(hours: float = 12):
        from .insights import handover

        return handover(s.traces_dir, since_hours=hours, include_mock=s.llm == "mock")

    @app.get("/api/metrics")
    async def metrics_view():
        """shopfront's live metrics, for the dashboard chart (not an agent tool)."""
        try:
            r = await orch.http.get(f"{s.shopfront_url}/metrics", params={"window_s": 900})
            return r.json()
        except Exception as e:  # the chart degrades gracefully
            return {"series": [], "error": f"{type(e).__name__}"}

    @app.post("/api/pager/test")
    async def pager_test():
        """Send one test page to the configured ntfy topic (recorded in the system trace)."""
        if not orch.pager.enabled:
            return {"status": "disabled", "error": orch.pager.error or "set NIGHTSHIFT_PAGER_URL in .env to an ntfy topic you created, then restart"}
        return await orch.pager.send(None, "Nightshift test page", "If your phone shows this, Nightshift can reach you. Only approvals, escalations and the kill switch will page you.", "default", "white_check_mark")

    @app.get("/api/system")
    async def system_view():
        """Container states and shopfront health for the dashboard's system map
        (read-only, for humans; not an agent tool)."""
        out: dict = {"containers": {}, "shopfront": None}
        try:
            r = await orch.http.get(f"{s.dockergate_url}/containers")
            out["containers"] = {c["name"]: c["state"] for c in r.json().get("containers", [])}
        except Exception:
            pass
        try:
            r = await orch.http.get(f"{s.shopfront_url}/health")
            out["shopfront"] = r.json()
        except Exception:
            out["shopfront"] = {"status": "unreachable"}
        return out

    @app.get("/api/reports/{iid}")
    async def report_view(iid: str):
        import re

        if not re.fullmatch(r"INC-[0-9]{8}-[0-9]{6}-[a-f0-9]{4}", iid):
            raise HTTPException(400, "bad incident id")
        p = s.reports_dir / f"{iid}.md"
        if not p.exists():
            raise HTTPException(404, "no report yet")
        return {"markdown": p.read_text(encoding="utf-8")}

    @app.post("/api/kill")
    async def kill_now(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return kill.trigger(body.get("source", "api"), body.get("reason", "stopped from the API"))

    @app.post("/api/resume")
    async def resume(request: Request):
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return kill.resume(body.get("source", "api"))

    @app.post("/api/approvals/{aid}")
    async def decide(aid: str, request: Request):
        body = await request.json()
        decision = body.get("decision")
        if decision not in ("approve", "deny"):
            raise HTTPException(400, "decision must be approve or deny")
        return await orch.decide(aid, decision == "approve", body.get("who", "on-call human"))

    @app.get("/api/events")
    async def events(request: Request):
        q = audit.subscribe()

        async def gen():
            try:
                for e in list(audit.recent)[-400:]:
                    yield f"data: {json.dumps(e, default=str)}\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        e = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {json.dumps(e, default=str)}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                audit.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
