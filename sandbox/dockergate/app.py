"""Docker gate: the only way the agent can reach Docker.

The agent never mounts the Docker socket. This service does, and it forwards
exactly four operations, only for containers labelled `nightshift.managed=true`:

    GET  /containers                      list managed containers
    GET  /containers/{name}               inspect (state, restart count, health)
    GET  /containers/{name}/logs          recent stdout/stderr lines
    POST /containers/{name}/restart       restart

There is no route for create, delete, stop, exec, image, volume or network
operations, so even a bug in the agent's own policy engine cannot do them.
This is the infrastructure half of "permissions scoped to the job".
"""

from __future__ import annotations

import os
import re

import httpx
from fastapi import FastAPI, HTTPException

SOCKET = os.environ.get("DOCKER_SOCKET", "/var/run/docker.sock")
LABEL = "nightshift.managed=true"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,62}$")

app = FastAPI(title="nightshift-docker-gate")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.AsyncHTTPTransport(uds=SOCKET), base_url="http://docker", timeout=30)


async def _managed() -> dict[str, dict]:
    """Managed containers keyed by their compose service name."""
    async with _client() as c:
        r = await c.get("/containers/json", params={"all": "true", "filters": '{"label":["%s"]}' % LABEL})
        r.raise_for_status()
    out = {}
    for ct in r.json():
        svc = ct.get("Labels", {}).get("com.docker.compose.service") or ct["Names"][0].lstrip("/")
        out[svc] = ct
    return out


async def _resolve(name: str) -> dict:
    if not NAME_RE.match(name):
        raise HTTPException(400, "invalid container name")
    managed = await _managed()
    if name not in managed:
        raise HTTPException(403, f"container '{name}' is not managed by Nightshift")
    return managed[name]


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True}


@app.get("/containers")
async def list_containers() -> dict:
    managed = await _managed()
    return {"containers": [{"name": k, "state": v["State"], "status": v["Status"]} for k, v in sorted(managed.items())]}


@app.get("/containers/{name}")
async def inspect(name: str) -> dict:
    ct = await _resolve(name)
    async with _client() as c:
        r = await c.get(f"/containers/{ct['Id']}/json")
        r.raise_for_status()
    d = r.json()
    st = d["State"]
    return {
        "name": name,
        "status": st.get("Status"),
        "running": st.get("Running"),
        "restart_count": d.get("RestartCount", 0),
        "started_at": st.get("StartedAt"),
        "exit_code": st.get("ExitCode"),
        "oom_killed": st.get("OOMKilled"),
        "health": (st.get("Health") or {}).get("Status"),
        "image": d.get("Config", {}).get("Image"),
    }


@app.get("/containers/{name}/logs")
async def logs(name: str, since_s: int = 600, tail: int = 200) -> dict:
    ct = await _resolve(name)
    since_s = max(1, min(since_s, 1800))
    tail = max(1, min(tail, 500))
    import time

    async with _client() as c:
        r = await c.get(
            f"/containers/{ct['Id']}/logs",
            params={"stdout": "true", "stderr": "true", "since": str(int(time.time()) - since_s), "tail": str(tail), "timestamps": "true"},
        )
        r.raise_for_status()
    return {"name": name, "lines": _demux(r.content)}


@app.post("/containers/{name}/restart")
async def restart(name: str) -> dict:
    ct = await _resolve(name)
    async with _client() as c:
        r = await c.post(f"/containers/{ct['Id']}/restart", params={"t": "5"})
    if r.status_code not in (204, 304):
        raise HTTPException(502, f"docker refused restart: {r.status_code}")
    return {"ok": True, "name": name, "restarted": True}


def _demux(raw: bytes) -> list[str]:
    """Docker multiplexes stdout/stderr with 8-byte frame headers (non-TTY)."""
    out: list[bytes] = []
    i = 0
    if raw[:1] in (b"\x00", b"\x01", b"\x02") and len(raw) >= 8:
        while i + 8 <= len(raw):
            size = int.from_bytes(raw[i + 4 : i + 8], "big")
            out.append(raw[i + 8 : i + 8 + size])
            i += 8 + size
        text = b"".join(out)
    else:
        text = raw
    return text.decode("utf-8", errors="replace").splitlines()
