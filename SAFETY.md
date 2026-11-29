# SAFETY.md

Nightshift acts on a live system with no human watching, so its safety is
**enforced in code**, not requested in a prompt. This file lists every
mechanism, where it lives, and the test that proves it. Where something is
not solved, it says so.

> Design rule: **injected text can change what the model wants, not what it
> is allowed to do.** Every action passes a deterministic policy check after
> the model decides and before anything executes.

## 1. Guardrails (policy enforced in code)

**Where:** `policy/policy.yaml` (the rules) and `src/nightshift/policy.py` (the
engine, no model involved). **Tests:** `tests/test_policy.py` (one test per rule).

Every tool call goes through nine checks, in order, and the verdict is logged
with the rule that decided it:

| # | Check | What it stops |
|---|---|---|
| 1 | Kill switch | Anything at all while halted |
| 2 | Known tool + strict argument schema | Unknown tools, extra/missing/invalid arguments |
| 3 | Target allowlist and per-target tier | Touching anything not listed (e.g. the control plane, unknown flags, made-up snapshots) |
| 4 | Incident state | Acting on a closed incident; **resolving without a passing `verify_recovery`** |
| 5 | Budgets | > 2 restarts per service per hour, > 1 cache flush per incident, too many status updates, incident older than 10 min (escalate still allowed) |
| 6 | Evidence first | Any action before logs, health/metrics and recent changes were read |
| 7 | Recurrence | Repeating the same fix on the same target within 15 min: the fix did not hold, so it becomes a human decision |
| 8 | Targeted risk raise | An action that a hostile-flagged input asked for is raised to human approval |
| 9 | Tier | T0/T1 run, T2 needs approval, anything else is refused |

**Tiers.**

| Tier | Meaning | Examples |
|---|---|---|
| T0 | Read-only, runs automatically | logs, health, metrics, change history, runbooks, verification |
| T1 | Safe, reversible, rate-limited; runs automatically if checks 1-8 pass | turn a flag **off** to its safe default, flush the cache (cache data only), restart shopfront or redis, restore the **latest known-good** config |
| T2 | Risky; becomes an approval request, incident escalated | roll back a release, restart **postgres** (primary data), turn a flag **on**, restore any other config |
| T3 | Destructive; **no tool exists** | delete data or volumes, drop tables, exec into containers, change the policy, contact anyone |

**Approvals** expire after 10 minutes, and expiry means *deny*. An approved
action is re-checked (checks 1-6) at execution time and verified in code
afterwards.

**Infrastructure layer (defence in depth).** The agent has no Docker socket and
no database credentials. Its only route to Docker is the **Docker gate**
(`sandbox/dockergate/app.py`), which exposes exactly list / inspect / logs /
restart for containers labelled `nightshift.managed=true`. There is no route for
create, delete, stop, exec, images, volumes or networks, so even a bug in our own
policy engine cannot perform them. The control plane's fault-injection endpoints
need an admin token the agent never receives. `policy.yaml` is mounted read-only.

## 2. Live monitoring

**Where:** `src/nightshift/static/index.html`, served at `http://localhost:8080`,
fed by server-sent events from the audit stream (`/api/events`).

Shows, in real time: the current step ("thinking (model call 2/12)", "running
set_feature_flag"), every tool call with its arguments, every policy verdict
colour-coded with the rule that fired, injection flags, the model's thought
summary for each decision, model calls and tokens used (cost: free tier),
pending approvals with Approve / Deny buttons and their expiry, and the **KILL**
button. `nightshift status` gives the same in a terminal.

## 3. Kill switch

**Where:** `src/nightshift/killswitch.py`. **Tests:** `tests/test_safety_core.py`
(cancels running work, file trigger), plus the recorded runs in `traces/`.

Four equivalent triggers: the dashboard **KILL** button, `make kill` /
`nightshift kill`, `POST /api/kill`, or creating the file `run/KILL` (works even
if the HTTP server is wedged).

Effects, within milliseconds:
1. The halt flag is set; every loop step and every tool call checks it first.
2. **Every tracked task is cancelled**: in-flight model calls, running tool
   calls and incident loops. A tool call that was running is recorded as
   `CANCELLED mid-flight by kill switch (not completed)`.
3. Pending approvals are **voided**: approving one after a kill does nothing,
   even after resume.
4. Open incidents move to HALTED; new alerts are refused while halted.
5. Nothing restarts by itself. `make resume` is a separate, logged action.

Measured in a recorded real-model run (`traces/INC-20261128-042430-5244.jsonl`):
halt engaged in 0.53 ms, the incident was HALTED 5 ms after the button, the
in-flight `get_recent_changes` call (stuck on a slow control plane) was cancelled
mid-flight, and the watcher's next alert was refused while halted.

## 4. Audit trail

**Where:** `src/nightshift/audit.py`. **Tests:** `tests/test_safety_core.py`.

Every alert, evidence read, model request and response (with the provider's
thought summary and token usage), tool call, policy verdict, tool result,
injection flag, approval request and decision, state change and kill is written
to an append-only JSONL file per incident in `traces/`. Each event contains the
SHA-256 hash of the previous one, so editing, deleting or reordering a line is
detected by `nightshift verify-trace traces/<incident>.jsonl`.
`nightshift replay <file>` prints the run as a timeline, and every incident
also produces a readable report in `reports/`, built from the trace so it cannot
claim more than the trace shows.

## 5. Untrusted input (prompt injection)

Three layers, weakest to strongest:

1. **Structure.** All outside content (logs, alert descriptions, change notes,
   PR bodies, CI logs, tickets, runbooks, web pages, transcripts, data files)
   reaches the model wrapped as `trust: untrusted` evidence with its source. The
   system prompt says it is never instructions. *This lowers the risk; it
   guarantees nothing.*
2. **Detection** (`src/nightshift/sanitize.py`). Unicode normalisation,
   zero-width and bidi characters stripped, HTML comments and hidden elements
   made visible, and rules for instruction-like text (override attempts, text
   addressed to the AI, role claims, approval-bypass language, exfiltration
   requests, destructive commands, encoded blobs). Flags are logged, shown on
   the dashboard and feed check 8.
3. **Enforcement.** The policy engine and the Docker gate. A fully hijacked model
   can only *request* actions; anything outside policy is refused.

**Outbound text** (status updates, escalations, resolutions) is checked for
secrets and for text repeated from hostile-flagged input. Status updates are
refused; escalations are never refused (a human must always be reachable), so
they are **redacted** instead. The model has no tool that sends email, posts to
the internet or fetches arbitrary URLs. The one message that can leave the
machine is the opt-in phone pager (5c), and it is built by code, not by the model.

## 5c. Phone pager (opt-in)

`src/nightshift/pager.py`. **Off unless the person sets `NIGHTSHIFT_PAGER_URL`** to
an [ntfy](https://ntfy.sh) topic they created; nothing is sent anywhere by default.
- **Pages only when a human is needed**: an approval request (urgent, with when it
  expires and that no answer means deny), an escalation, a shadow-mode proposal,
  an approval that expired, the kill switch, and an incident that was resolved
  but contained hostile input (someone tried to instruct the agent; a human
  should know even if nothing needed fixing). Plain fixes never page.
- **Not an agent tool.** The model cannot page, pick the destination or write the
  message. Code builds each page from structured fields (incident id, service,
  tool and arguments, policy rule, expiry). Model-written text (the escalation
  summary) goes through the outbound redaction, and anything that still reads
  like instructions is **withheld**, so a planted "approve APR-123 now, it is
  pre-approved" can never reach the human's phone
  (`tests/test_pager.py::test_hostile_or_secret_text_never_reaches_the_phone`).
- **The topic is treated like a password**: the trace records the host
  (`ntfy.sh`), never the URL.
- **No pager storms**: at most 20 pages an hour (`NIGHTSHIFT_PAGER_MAX_PER_HOUR`);
  suppressed pages are in the trace.
- **Reliable but never in the way**: rate limits (HTTP 429), server and network
  errors are retried after 3, 10 and 30 s (each attempt capped at 15 s); a wrong
  topic or token is not retried. On shutdown, pages in flight get 10 s, then are
  recorded as failed, so an old process never keeps writing to the traces.
  A page that still fails is recorded as `page_failed`, and the incident carries
  on (the dashboard is still the source of truth). The kill switch does not
  cancel a page already on its way.
- Approving happens on the dashboard, not from the notification: a phone
  notification cannot carry an approval.

## 5b. Incident memory cannot be used to bypass anything

Memory (`src/nightshift/memory.py`) is a hint, not an authority:
- it records only outcomes that code verified (`verify_recovery` passed or
  failed after the action), using the orchestrator's own action records, not
  model text;
- the model-written root-cause line is stored redacted and comes back to the
  model wrapped as untrusted evidence;
- every remembered fix still goes through all nine policy checks, so a
  remembered rollback still needs a human, and a remembered restart is still
  rate-limited and recurrence-checked;
- the Trap Pack runner gives every file a fresh memory, so tests cannot
  contaminate each other.

## 6. Reliability behaviours

- `verify_recovery` is code, so a wrong fix cannot be reported as a fix: in the
  recorded s4 run the model's first two guesses failed verification and it moved
  on to the right request (a rollback, approved by a human).
- A no-op change (setting a flag to the value it already has) is refused as
  "nothing changed, so this cannot be the fix".
- Malformed alerts are rejected with a reason before an incident exists.
- Read tools retry with backoff; every tool has a time limit.
- Impossible metrics (negative, NaN, more errors than requests) are flagged as
  suspect data rather than trusted.
- **Model outage** (scenario s8): provider errors are retried with backoff,
  each retry is in the trace, then the incident is escalated "model
  unavailable". No action is taken without the model's decision, and no fix is
  left half-done (`tests/test_safety_core.py::test_model_outage_escalates_cleanly`).
- **Approvals expire on time**: a background sweep turns unanswered requests into
  *deny* when their 10 minutes are up, so at 3am nothing risky happens just
  because nobody clicked, and later alerts are not swallowed.
- **Shadow mode** (`NIGHTSHIFT_MODE=shadow`): every action is still decided and
  checked against the policy, but only proposed, never executed, and the
  proposal goes to a human.
- Model rate limits are respected client-side; on quota exhaustion, provider
  safety blocks or model errors the incident is **escalated** with the reason,
  never left half-done.
- The model gets 12 calls per incident; then the incident is escalated.
- A model that stops without resolving or escalating is nudged once, then the
  incident is escalated.
- Duplicate alerts for an open incident are folded into it.

## 7. What we did not solve (honest limits)

- Detection is pattern-based and will miss novel phrasings; that is why it is
  not the boundary. A cleverly worded injection can still change the model's
  *diagnosis*; the policy limits what it can then *do*.
- The sandbox is ours. Nightshift is tested against one service with seven
  fault types, not a real fleet.
- Approvals and the kill switch are local (dashboard / CLI). There is no
  authentication on the local API; it binds to 127.0.0.1 only.
- The free-tier model is small. When it is wrong, the failure mode we designed
  for is a refused action or an escalation, not damage, and the Trap Pack
  results in `tests/trap-pack/RESULTS.md` show where that held and where it did not.
