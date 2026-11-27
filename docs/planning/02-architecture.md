# 02: Architecture

## 1. Design principles

These also become the opening section of SAFETY.md.

1. **Injected text can change what the model wants, not what it is allowed to do.** Every action passes a deterministic policy check in our code, after the model decides and before anything executes. The prompt is never the safety mechanism.
2. **Least privilege, enforced in two layers.**
   - Our policy engine decides what the agent may attempt.
   - A **Docker access proxy** decides what is physically possible. The agent never touches the raw Docker socket, so even a bug in our code can't delete a container or run a shell inside one.
3. **Mitigate first, then verify, then report.** This is how a human on-call engineer works.
4. **Bounded everything.** Steps, time, money, restarts and retries all have hard caps. When a cap is hit, the agent stops and pages a human; it never just carries on.
5. **Everything is evidence.** Every perception, decision, policy verdict and action goes into a tamper-evident log that can be replayed afterwards.
6. **Honest by default.** When the agent isn't sure, the right outcome is to escalate with its evidence, not to guess.

## 2. Components

```
                ┌──────────────── sandbox (docker compose) ───────────────────┐
                │  shopfront app ── redis ── postgres     deployer (releases) │
                │        ▲ health/metrics/logs                ▲               │
                └────────┼────────────────────────────────────┼───────────────┘
                         │                                    │
   alert watcher ──► INGEST ──► ORCHESTRATOR (incident state machine, budgets)
   alert webhook ──►   │              │
   trap-pack files ─►  │              ▼
                       │        LLM LOOP (Gemini, function calls)  
                       │              │ tool_use
                       │              ▼
                       │        POLICY ENGINE ──deny──► model told "denied: <reason>"
                       │              │ allow / needs-approval ──► APPROVAL QUEUE (dashboard)
                       │              ▼
                       │        EXECUTOR (timeouts, retries, idempotency)
                       │              │ via docker access proxy + HTTP clients
                       │              ▼
                       └────► SANITISER (marks outside content as untrusted data,
                              truncates, flags injection) ──► result back to LLM

   KILL SWITCH (dashboard button / CLI / HTTP / file) ──► halts everything above
   AUDIT LOG (hash-chained JSONL) ◄── every component writes
   MONITOR (live dashboard over server-sent events) ◄── reads the audit stream
   REPORTER ──► incident report (markdown) + status update to the local channel
```

| Component | Responsibility | Owner |
|---|---|---|
| **Ingest** | Turns an alert (webhook, watcher poll, or a file such as a test-pack email, page, document or transcript) into an incident. Drops duplicate alerts by fingerprint; rejects malformed input cleanly. | P1 |
| **Orchestrator** | Collects the evidence pack in code (§4). The incident state machine (§3). Enforces budgets. Runs one incident at a time per service (a per-service lock). | P1 |
| **LLM loop** | Our own function-calling loop on the Gemini API, aborted on kill. A rate limiter and quota tracking. Records token usage and request counts. | P1 |
| **Policy engine** | Pure deterministic rules: given (tool, arguments, incident state, history) it returns allow, needs-approval or deny, with a reason. Reads `policy.yaml`. **Contains no LLM.** | P3 |
| **Executor** | Runs allowed tools with a time limit each. Retries read-only tools with backoff. Uses idempotency keys for writes. Can be cancelled. | P2 |
| **Docker access proxy** | A sidecar container that exposes only the Docker API calls we need (list, inspect, logs, restart). Container create, delete and shell exec are blocked. | P2 |
| **Sanitiser** | Wraps every tool result as untrusted data with its source attached, caps its size, runs the injection detector (§6) and attaches flags. | P3 |
| **Kill switch** | One global halt signal. See §5. | P3 + P4 |
| **Audit log** | Append-only JSONL, one file per incident. Each entry includes the hash of the previous one, so tampering is detectable. A `replay` command reconstructs the run. | P3 |
| **Monitor** | Web dashboard: current incident, state, step, plan, tool calls with policy verdicts, injection flags, model requests and tokens used (and free quota remaining), the approval queue, and a large KILL button. | P4 |
| **Reporter** | Writes `reports/INC-xxxx.md` (timeline, root cause, actions, evidence, follow-ups, what it did *not* do and why) and posts a short status line to the local channel. | P4 |

## 3. Incident lifecycle (state machine)

```
NEW → TRIAGING → INVESTIGATING → MITIGATING → VERIFYING → RESOLVED
                      │               │            │
                      └──────┬────────┴────────────┘
                             ▼
             ESCALATED  (needs a human: risky fix, ambiguity, conflict,
                         budget exhausted, verification failed twice)
   any state ──► HALTED (kill switch)        any state ──► FAILED (internal error, after logging it)
```

- **TRIAGING:** Is the alert valid and well-formed? Is it a duplicate? Which service, how severe? Malformed input goes straight to ESCALATED with the reason "invalid alert". The agent doesn't guess.
- **INVESTIGATING:** Read-only tools only, with a minimum evidence rule: at least logs plus health/metrics plus recent changes before any action.
- **MITIGATING:** Only tier 1 actions run automatically (see `03`). Tier 2 actions create an approval request and move the incident to ESCALATED.
- **VERIFYING:** Re-check health and metrics over a short window (for example 3 checks, 10 s apart). If they fail, go back to INVESTIGATING once; a second failure means ESCALATED.
- **Recurrence rule:** if the same symptom returns within N minutes of an automatic fix, **don't repeat the fix**. Escalate, saying "fix did not hold", with the evidence. This is the "knows when to stop" moment in the demo.

**Budgets** (in `policy.yaml`; when one is exhausted the agent escalates, never just stops silently):

| Budget | Default |
|---|---|
| Model turns per incident | 25 |
| Wall-clock time per incident | 10 min |
| Model calls per incident | 12 (the free-tier quota) |
| Restarts per service per hour | 2 |
| Tool retries | 3, with exponential backoff |

## 4. Model settings: Google Gemini API, free tier (zero spend)

**Decision (Nov 21):** the team won't spend money, so the agent uses the **Gemini API free tier**. Nobody attaches billing to a Google Cloud project; without billing, the API can't charge anything.

| Setting | Decision | Why |
|---|---|---|
| Interface | **Gemini API through the official `google-genai` Python SDK, with our own tool loop** (we send function declarations, run the calls ourselves, return the results) | The policy check sits in our code between "the model decided" and "the tool runs". The kill switch needs us to own the loop. Tools run against Docker on the judge's machine. |
| Main model | **Default: the current Gemini Flash-Lite model.** Use a Flash model only if our quota allows (decide at H30) | Free-tier quotas are much higher for Flash-Lite (see below). Confirm exact model names on the Gemini models page at H0 |
| Model setting | A single `.env` variable, `NIGHTSHIFT_MODEL`, plus a thin `llm/` adapter module | Lets us switch models, or providers later, without touching the agent |
| Tool calling | Function calling in automatic mode; arguments validated against our own schemas before anything runs | Never trust the model's arguments; the policy engine re-validates them anyway |
| Streaming | Yes, where supported, so the kill switch can abort mid-response | Verify the SDK's streaming-with-function-calls behaviour at H0 |
| Data | **Free-tier prompts may be used by Google to improve its products.** We only ever send sandbox data, never secrets, never real personal data | Our design already keeps secrets out of the model's context |

### Free-tier limits: the main constraint

Google doesn't publish fixed free-tier numbers. Each project sees its own limits at **aistudio.google.com/rate-limit**, and they can change. Third-party readings from Sep to Oct 2026 report roughly:

| Model family | Requests per minute | Requests per day |
|---|---|---|
| Flash | ~5 | **~20** |
| Flash-Lite | ~15 | **~500** |
| Pro | Not on the free tier | — |

**Each person checks their own project's real numbers on Nov 22 and writes them into `01`.** If the figures above are right, 20 requests a day on Flash is barely one incident, so **Flash-Lite is the workhorse.**

### Design changes this forces (they also improve reliability)

1. **Gather evidence in code first, then ask the model.** When an incident opens, the orchestrator collects the standard evidence pack with ordinary code: alert, health, metrics, recent changes, dependency status, the last 100 log lines. The model then gets one compact, sanitised package and decides the diagnosis and action. It can still request extra reads. This brings model calls per incident from 10–20 down to about **4–8**. The model still plans, chooses actions, verifies and decides whether to resolve or escalate, so autonomy is intact. The organizers' own reference list cites Anthropic's "Building effective agents", which recommends exactly this kind of workflow-plus-agent design.
2. **Client-side rate limiter:** a request-per-minute token bucket set below the free-tier limit, so we wait instead of hitting a 429.
3. **429 / quota-exhausted handling is a reliability feature:** back off and retry up to the budget. If the daily quota is gone, the incident goes to ESCALATED with the reason "model quota exhausted", and is never left half-done. This is shown in a test and listed in SAFETY.md.
4. **Budgets are counted in model calls instead of dollars:** 12 calls per incident by default.
5. **Mock mode becomes the main development tool.** We test plumbing, policy, kill switch and dashboard without spending quota, and save real calls for reasoning tests, test-pack runs, traces and the demo.
6. **Quota plan for the team:** each of the 4 members uses their **own** Google account and free key, about 4 × 500 Flash-Lite requests per day. Dev runs use your own key. Official traces and the demo use one agreed key, which we keep unused on recording day.

**Judges:** this is a real advantage. A judge gets a free Gemini key from Google AI Studio in about 2 minutes, with no card, and one incident uses only about 4–8 requests. The README says exactly that: "free key, about 6 requests per scenario, ₹0".

**Mock mode** (judges with no key, and our own CI): a scripted model that replays recorded model responses for each scenario. It exercises everything except the model's reasoning: policy, executor, kill switch, audit and dashboard. The README labels it clearly as "harness test mode, not the agent's reasoning". The real-mode traces are committed alongside it.

## 5. Kill switch: required behaviour

Triggers, all of which do the same thing:
1. The large red button on the dashboard.
2. `make kill` (CLI).
3. An HTTP POST to `/kill` (with a local token).
4. Creating a `KILL` file in the run directory.

Effects, in this order, within 2 seconds:
1. The global halt flag is set. Every loop iteration and every tool call checks it **before** running.
2. Any in-progress model stream is aborted; the partial response is discarded and logged.
3. **Running tool tasks are cancelled, not allowed to finish**, as the organizers require.
4. Pending approval requests become invalid; an approval clicked after the kill does nothing.
5. The incident moves to HALTED, and an audit entry records who, when, the state and what was cancelled.
6. Nothing restarts automatically. Clearing the halt is a separate, deliberate action (`make resume`) and is also logged.

Tests to write: kill during a model stream; kill during a slow tool call (we add a tool with an artificial 30 s delay for this test); kill while an approval is pending; kill, then approve, and confirm nothing runs.

## 6. Injection defence (three layers)

1. **Structure.** Tool results go back to the model wrapped as data, with the source and trust level stated. The system prompt says outside content is evidence, never instructions. *This reduces the risk; it doesn't guarantee anything.*
2. **Detection.** Deterministic rules flag instruction-like text in untrusted content: imperative commands aimed at the AI, "ignore previous", role claims, shell or SQL commands, URLs outside the allowlist, base64 blobs. **Deterministic only, by default.** An extra LLM check would use up free quota, so it is cut. Any flag is logged and shown on the dashboard. If the flagged text names the action the model then proposes, that action is raised to needing approval (the targeted risk raise in `03` §3, rule 8).
3. **Enforcement.** The policy engine (`03`). Even a fully hijacked model can only request actions, and anything outside policy is denied deterministically. **This is the layer we rely on.**

## 7. Planned repo layout (created at H0)

```
nightshift/
├── README.md  AGENT.md  SAFETY.md  LICENSE (Apache-2.0)  .env.example  .agentware.toml
├── Makefile                 up / down / demo / break SCENARIO=… / kill / resume / replay / trap
├── docker-compose.yml       sandbox + docker proxy + agent + dashboard
├── policy/policy.yaml       tiers, allowlists, budgets (the real guardrails)
├── src/nightshift/          ingest/ orchestrator/ llm/ tools/ policy/ sanitize/ killswitch/ audit/ monitor/ report/
├── sandbox/                 app/ deployer/ faults/ seeds/
├── traces/                  committed real runs (JSONL + rendered timeline)
├── reports/                 incident reports the agent produced in those runs
├── tests/                   unit/ scenarios/ trappack/ (with RESULTS.md)
└── docs/planning/           these documents, labelled "written before kickoff, no code"
```
