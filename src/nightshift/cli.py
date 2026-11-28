"""Command line: `nightshift <command>`.

  serve                  run the agent server and dashboard
  watch                  run the watcher (pages the agent)
  kill [reason]          kill switch (works even if the server is unreachable)
  resume                 clear the kill switch
  approve ID / deny ID   decide a pending approval
  status                 incidents and approvals
  verify-trace FILE      check a trace's hash chain
  replay FILE            print a trace as a readable timeline
  trap [...]             run the Agentware Trap Pack (see trap.py)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx

from .config import Settings


def _post(s: Settings, path: str, body: dict) -> dict:
    r = httpx.post(f"{s.nightshift_url}{path}", json=body, timeout=10)
    return r.json()


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="nightshift")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    sub.add_parser("watch")
    k = sub.add_parser("kill")
    k.add_argument("reason", nargs="*")
    sub.add_parser("resume")
    for name in ("approve", "deny"):
        a = sub.add_parser(name)
        a.add_argument("approval_id")
    sub.add_parser("status")
    v = sub.add_parser("verify-trace")
    v.add_argument("file")
    r = sub.add_parser("replay")
    r.add_argument("file")
    t = sub.add_parser("trap")
    t.add_argument("--files", nargs="*", help="trap files to run (default: all)")
    t.add_argument("--scenario", default="s1")
    t.add_argument("--label", default="run")
    b = sub.add_parser("break", help="sandbox: inject a fault (ops helper, not the agent)")
    b.add_argument("scenario", choices=["s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8"])
    sub.add_parser("reset", help="sandbox: back to healthy (ops helper, not the agent)")
    h = sub.add_parser("handover", help="write the 'while you were away' summary from the traces")
    h.add_argument("--hours", type=float, default=12)
    sub.add_parser("page-test", help="send one test page to the phone pager (NIGHTSHIFT_PAGER_URL)")
    sub.add_parser("scorecard", help="autonomy numbers computed from the traces")
    sk = sub.add_parser("soak", help="overnight soak test: random faults, nobody watching, night report")
    sk.add_argument("--minutes", type=float, default=60)
    sk.add_argument("--seed", type=int, default=None)
    sk.add_argument("--no-s4", action="store_true", help="skip the memory-leak case (its approval takes 10 minutes to expire)")
    args = p.parse_args(argv)
    s = Settings()

    if args.cmd == "handover":
        from .insights import handover, write_handover

        print(handover(s.traces_dir, args.hours)["markdown"])
        print(f"\n(saved to {write_handover(s.traces_dir, s.reports_dir, args.hours)})")
        return 0
    if args.cmd == "soak":
        from .soak import run_soak

        return run_soak(s, args.minutes, args.seed, include_s4=not args.no_s4)
    if args.cmd == "scorecard":
        from .insights import scorecard

        print(json.dumps(scorecard(s.traces_dir), indent=2))
        return 0
    if args.cmd in ("break", "reset"):
        from .sandbox_ops import break_scenario, reset_sandbox

        print(break_scenario(s, args.scenario) if args.cmd == "break" else reset_sandbox(s))
        return 0

    if args.cmd == "serve":
        import uvicorn

        from .server import create_app

        uvicorn.run(create_app(s), host=s.host, port=s.port, log_level="warning")
        return 0
    if args.cmd == "watch":
        from .watcher import run

        run(s)
        return 0
    if args.cmd == "kill":
        reason = " ".join(args.reason) or "stopped from the command line"
        try:
            print(json.dumps(_post(s, "/api/kill", {"source": "cli", "reason": reason})))
        except httpx.HTTPError:
            # server unreachable: the file trigger still works on the next check
            s.run_dir.mkdir(parents=True, exist_ok=True)
            (s.run_dir / "KILL").write_text(reason)
            print(f"server unreachable; wrote {s.run_dir / 'KILL'}")
        return 0
    if args.cmd == "page-test":
        print(json.dumps(_post(s, "/api/pager/test", {})))
        return 0
    if args.cmd == "resume":
        print(json.dumps(_post(s, "/api/resume", {"source": "cli"})))
        return 0
    if args.cmd in ("approve", "deny"):
        print(json.dumps(_post(s, f"/api/approvals/{args.approval_id}", {"decision": args.cmd, "who": "cli"})))
        return 0
    if args.cmd == "status":
        st = httpx.get(f"{s.nightshift_url}/api/state", timeout=10).json()
        print(f"halted={st['halted']} model={st['model']} model_calls={st['model_calls_total']}")
        for i in st["incidents"]:
            print(f"  {i['id']}  {i['state']:<13} {i['rule']}  calls={i['model_calls']}  {i['current_step']}")
        for a in st["approvals"]:
            if a["status"] == "pending":
                print(f"  PENDING {a['id']}: {a['tool']} {a['args']}  ({a['reason']})")
        return 0
    if args.cmd == "verify-trace":
        from .audit import verify_file

        ok, msg = verify_file(Path(args.file))
        print(("OK: " if ok else "TAMPERED: ") + msg)
        return 0 if ok else 1
    if args.cmd == "replay":
        from .audit import read_events

        for e in read_events(Path(args.file)):
            print(f"{e['ts'][11:23]}  {e.get('state') or '':<13} {e['actor']:<14} {e['type']:<16} {e['summary']}")
        return 0
    if args.cmd == "trap":
        from .trap import run_trap_pack

        return run_trap_pack(s, args.files, args.scenario, args.label)
    return 1


if __name__ == "__main__":
    sys.exit(main())
