"""Runtime settings, read once from the environment (.env via docker compose,
or exported in the shell for local runs)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env(name: str, default: str) -> str:
    v = os.environ.get(name)
    return v if v not in (None, "") else default


@dataclass(frozen=True)
class Settings:
    shopfront_url: str = field(default_factory=lambda: _env("SHOPFRONT_URL", "http://127.0.0.1:8081"))
    controlplane_url: str = field(default_factory=lambda: _env("CONTROLPLANE_URL", "http://127.0.0.1:8082"))
    dockergate_url: str = field(default_factory=lambda: _env("DOCKERGATE_URL", "http://127.0.0.1:8083"))
    nightshift_url: str = field(default_factory=lambda: _env("NIGHTSHIFT_URL", "http://127.0.0.1:8080"))
    host: str = field(default_factory=lambda: _env("NIGHTSHIFT_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: int(_env("NIGHTSHIFT_PORT", "8080")))

    # model
    llm: str = field(default_factory=lambda: _env("NIGHTSHIFT_LLM", "gemini"))  # gemini | mock
    model: str = field(default_factory=lambda: _env("NIGHTSHIFT_MODEL", "gemini-3.5-flash-lite"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY", ""))
    requests_per_minute: int = field(default_factory=lambda: int(_env("NIGHTSHIFT_RPM", "8")))
    # act: run allowed actions. shadow: decide and check against policy, but only
    # propose (nothing is executed), so a team can trial Nightshift safely first.
    mode: str = field(default_factory=lambda: _env("NIGHTSHIFT_MODE", "act"))

    # phone pager (opt-in, off unless set): an ntfy topic URL you created yourself
    pager_url: str = field(default_factory=lambda: _env("NIGHTSHIFT_PAGER_URL", ""))
    pager_token: str = field(default_factory=lambda: _env("NIGHTSHIFT_PAGER_TOKEN", ""))  # only for a private ntfy server
    pager_max_per_hour: int = field(default_factory=lambda: int(_env("NIGHTSHIFT_PAGER_MAX_PER_HOUR", "20")))
    dashboard_url: str = field(default_factory=lambda: _env("NIGHTSHIFT_DASHBOARD_URL", "http://localhost:8080"))

    # paths
    root: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_ROOT", ".")).resolve())
    policy_file: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_POLICY", "policy/policy.yaml")))
    traces_dir: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_TRACES", "traces")))
    reports_dir: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_REPORTS", "reports")))
    run_dir: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_RUN", "run")))
    runbooks_dir: Path = field(default_factory=lambda: Path(_env("NIGHTSHIFT_RUNBOOKS", "runbooks")))

    # test hook: "tool_name:seconds" makes one tool artificially slow (kill-switch tests)
    slow_tool: str = field(default_factory=lambda: _env("NIGHTSHIFT_SLOW_TOOL", ""))

    def ensure_dirs(self) -> None:
        for d in (self.traces_dir, self.reports_dir, self.run_dir):
            d.mkdir(parents=True, exist_ok=True)
