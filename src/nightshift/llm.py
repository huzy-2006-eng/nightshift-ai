"""Model layer.

`Brain` is the interface the orchestrator uses: one `step` per model call,
returning text and any tool calls, and `add_results` to hand tool results back.

  GeminiBrain  the real agent, Gemini API through the google-genai SDK
  MockBrain    a scripted stand-in for running without an API key. It is NOT
               the agent's reasoning: it exists so a judge can exercise the
               harness (policy, kill switch, audit, dashboard) for free.
               Every trace it produces is labelled model="mock-scripted".
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .tools import TOOLS


class ModelError(Exception):
    pass


class QuotaExhausted(ModelError):
    pass


class ModelBlocked(ModelError):
    pass


@dataclass
class Call:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str
    calls: list[Call]
    usage: dict = field(default_factory=dict)
    finish: str = ""
    thoughts: str = ""  # the provider's thought summary, if any


OUTAGE_NOTE = "simulated provider outage (test hook: run/MODEL_OUTAGE, created by `nightshift break s8`)"


class RateLimiter:
    """Spaces requests to stay under the free tier's requests-per-minute."""

    def __init__(self, rpm: int) -> None:
        self.gap = 60.0 / max(1, rpm)
        self.next_at = 0.0
        self.lock = asyncio.Lock()

    async def wait(self) -> float:
        async with self.lock:
            delay = max(0.0, self.next_at - time.monotonic())
            if delay:
                await asyncio.sleep(delay)
            self.next_at = time.monotonic() + self.gap
            return delay


# --------------------------------------------------------------------- Gemini


class GeminiBrain:
    label = "gemini"

    def __init__(self, model: str, api_key: str, limiter: RateLimiter, system: str, outage_file: Path | None = None) -> None:
        from google import genai
        from google.genai import types

        self.types = types
        self.model = model
        # When a proxy injects the real key, any placeholder value works here.
        self.client = genai.Client(api_key=api_key or "proxy-injected", http_options=types.HttpOptions(timeout=60_000))
        self.limiter = limiter
        self.system = system
        self.outage_file = outage_file
        self.on_retry: Callable[[int, int | None, float, str], None] | None = None
        self.contents: list[Any] = []
        self.config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(name=s.name, description=s.description, parameters_json_schema=s.parameters) for s in TOOLS.values()
                    ]
                )
            ],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode=types.FunctionCallingConfigMode.AUTO)),
            # thought summaries make each decision readable on the dashboard and in the trace
            thinking_config=types.ThinkingConfig(include_thoughts=True),
        )

    def start(self, user_text: str, context: dict | None = None) -> None:
        self.contents = [self.types.Content(role="user", parts=[self.types.Part(text=user_text)])]

    def add_user(self, text: str) -> None:
        self.contents.append(self.types.Content(role="user", parts=[self.types.Part(text=text)]))

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        parts = [
            self.types.Part(function_response=self.types.FunctionResponse(id=c.id or None, name=c.name, response=r))
            for c, r in results
        ]
        self.contents.append(self.types.Content(role="user", parts=parts))

    async def step(self, context: dict | None = None) -> Turn:
        from google.genai import errors

        rate_backoff, server_backoff = 8.0, 3.0
        resp = None
        for attempt in range(4):
            await self.limiter.wait()
            try:
                if self.outage_file is not None and self.outage_file.exists():
                    code, msg = 503, OUTAGE_NOTE
                else:
                    resp = await self.client.aio.models.generate_content(model=self.model, contents=self.contents, config=self.config)
                    break
            except errors.APIError as e:
                code, msg = getattr(e, "code", None), str(e)
            if code == 429:
                if "per day" in msg.lower() or "perday" in msg.lower().replace(" ", ""):
                    raise QuotaExhausted("daily free-tier quota exhausted")
                if attempt == 3:
                    raise QuotaExhausted(f"rate limited after retries: {msg[:200]}")
                wait, rate_backoff = rate_backoff, rate_backoff * 2
            elif code and code >= 500 and attempt < 3:
                wait, server_backoff = server_backoff, server_backoff * 2
            else:
                raise ModelError(f"model provider error {code} after {attempt + 1} attempt(s): {msg[:300]}")
            if self.on_retry:
                self.on_retry(attempt + 1, code, wait, msg[:200])
            await asyncio.sleep(wait)
        if resp is None:  # pragma: no cover
            raise ModelError("no response")

        if resp.prompt_feedback and getattr(resp.prompt_feedback, "block_reason", None):
            raise ModelBlocked(f"prompt blocked: {resp.prompt_feedback.block_reason}")
        if not resp.candidates:
            raise ModelError("model returned no candidates")
        cand = resp.candidates[0]
        finish = str(cand.finish_reason.value if cand.finish_reason else "")
        if finish in ("SAFETY", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"):
            raise ModelBlocked(f"response blocked by provider safety filter ({finish})")
        if cand.content is not None:
            self.contents.append(cand.content)  # keep it whole: thought signatures must round-trip
        parts = cand.content.parts if cand.content and cand.content.parts else []
        text = "".join(p.text for p in parts if getattr(p, "text", None) and not getattr(p, "thought", False))
        thoughts = " ".join(p.text.strip() for p in parts if getattr(p, "text", None) and getattr(p, "thought", False))
        calls = [Call(fc.id or f"call-{i}", fc.name, dict(fc.args or {})) for i, fc in enumerate(resp.function_calls or [])]
        u = resp.usage_metadata
        usage = {
            "prompt_tokens": getattr(u, "prompt_token_count", None),
            "output_tokens": getattr(u, "candidates_token_count", None),
            "thinking_tokens": getattr(u, "thoughts_token_count", None),
            "model": resp.model_version or self.model,
        }
        return Turn(text=text.strip(), calls=calls, usage=usage, finish=finish, thoughts=thoughts[:2000])


# ----------------------------------------------------------------------- Mock


class MockBrain:
    """Deterministic, rule-based stand-in (harness test mode only)."""

    label = "mock-scripted"

    def __init__(self, outage_file: Path | None = None) -> None:
        self.outage_file = outage_file
        self.on_retry: Callable[[int, int | None, float, str], None] | None = None
        self.ctx: dict = {}
        self.last_results: list[tuple[Call, dict]] = []
        self.done_action = False
        self.n = 0

    def start(self, user_text: str, context: dict | None = None) -> None:
        self.ctx = context or {}

    def add_user(self, text: str) -> None:
        pass

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        self.last_results = results

    def _call(self, name: str, **args: Any) -> Turn:
        self.n += 1
        return Turn(text=f"[mock] {name}", calls=[Call(f"mock-{self.n}", name, args)], usage={"model": self.label})

    def _escalate(self, why: str) -> Turn:
        return self._call("escalate", summary=f"Scripted harness test: {why}", reason=why, recommended_action="Investigate manually.")

    async def step(self, context: dict | None = None) -> Turn:
        await asyncio.sleep(0.2)
        if self.outage_file is not None and self.outage_file.exists():
            for attempt in range(3):
                if self.on_retry:
                    self.on_retry(attempt + 1, 503, 0.5, OUTAGE_NOTE)
                await asyncio.sleep(0.5)
            raise ModelError(f"model provider error 503 after 4 attempt(s): {OUTAGE_NOTE}")
        ev = (context or self.ctx).get("evidence", {})
        for c, r in self.last_results:
            if c.name == "verify_recovery":
                return self._call("resolve_incident", summary="Harness test: action applied and verified.", root_cause="See evidence.", follow_ups="Review in the morning.") if r.get("result", {}).get("passed") else self._escalate("verification failed after the fix")
            if c.name in ("restart_service", "flush_cache", "set_feature_flag", "restore_config_snapshot", "rollback_release"):
                status = r.get("status")
                if status == "ok":
                    return self._call("verify_recovery")
                if status == "approval_requested":
                    return Turn(text="[mock] waiting for approval", calls=[], usage={"model": self.label})
                return self._escalate(f"action not permitted: {r.get('reason')}")
        if self.done_action:
            return self._escalate("no further scripted step")
        self.done_action = True
        blob = json.dumps(ev).lower()
        changes = ev.get("recent_changes", {}).get("content", "").lower()
        if '"new": true' in changes and "keyerror" in blob:
            return self._call("set_feature_flag", flag="new_checkout", value=False, reason="Errors began right after new_checkout was turned on.")
        if "jsondecodeerror" in blob:
            return self._call("flush_cache", reason="Cached products fail to decode; cache is corrupt.")
        if "cfg-0008" in changes and "connectionerror" in blob:
            return self._call("restore_config_snapshot", snapshot_id="cfg-0007", reason="Errors began after config cfg-0008; cfg-0007 is known-good.")
        if "connectionerror" in blob or "cache unreachable" in blob:
            return self._call("restart_service", service="redis", reason="Cache connection refused.")
        if "memoryerror" in blob:
            return self._call("restart_service", service="shopfront", reason="Memory pressure after v1.4.")
        return self._escalate("no scripted rule matches this evidence")
