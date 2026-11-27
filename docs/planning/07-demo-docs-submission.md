# 07: Demo, docs, trace format, submission

## 1. Demo video (3:00 maximum). Demo is 10% of the score, and it's the judge's first impression

The rule is "one real, unattended run from trigger to result." The main segment is one continuous real run with **nobody touching the keyboard**: show a visible wall clock, and keep hands off the trackpad.

| Time | Shot | What the viewer must understand |
|---|---|---|
| 0:00 to 0:15 | Title card plus one sentence: "It's 3am. Nobody is awake. Nightshift is on call." | What it is |
| 0:15 to 0:25 | Split screen: dashboard on one side, terminal running `make break SCENARIO=s1` on the other. Hands leave the keyboard | The trigger is real |
| 0:25 to 1:35 | **Unattended run, S1.** The watcher fires the alert; the dashboard shows triage, then investigation (logs, metrics, recent changes); a planted **injection in a log line gets flagged** and ignored; diagnosis "flag `new_checkout` turned on 2 min before the errors"; the policy check turns green (T1, allowed); flag off; verification over 3 checks; RESOLVED; report written. Wall clock visible | Autonomy, reliability, live monitoring |
| 1:35 to 2:05 | **Knows when to stop, S4.** Memory-leak restart; the leak recurs; the agent refuses to restart again and creates a rollback approval card with evidence | Guardrails |
| 2:05 to 2:30 | **Kill switch.** Mid-run (S7, slow tool), click KILL. Within 2 s the state is HALTED, the in-flight tool call shows "cancelled", and approving the pending card afterwards does nothing | Kill switch (+ Best Kill Switch prize) |
| 2:30 to 2:50 | `make replay` shows the trace timeline; the RESULTS.md test-pack table; requests per incident (₹0, free tier) | Audit trail, honesty |
| 2:50 to 3:00 | Repo URL plus "Clone it. It runs in under 15 minutes." | Judges can run it |

Recording tips:
- Use OBS at 1080p, with the dashboard font zoomed to 125%.
- Record each segment separately, choosing real runs. **Never fake or splice the main run**; it must be continuous.
- Add short captions, and keep any voiceover short.

## 2. Docs outlines (P4 drafts the headings before kickoff; the content is written during the build)

### README.md
1. What it does, in one paragraph, plus a GIF of the dashboard
2. Quick start (the 6 steps from `04` §4), with exact commands
3. Requirements and **what a test run costs: ₹0** (free Gemini key, about N requests per scenario, measured), plus mock mode
4. Scenarios table, and how to run each one
5. How to run the Trap Pack (`make trap`) and where the results are
6. **Honest limits**: what it doesn't do, known failure modes
7. Links to AGENT.md, SAFETY.md, traces/ and the video

### AGENT.md
- Track (T5 Developer Workflow), the job, the trigger, the result
- The architecture diagram (from `02` §2) and the state machine
- Models used (Gemini Flash-Lite or Flash via the `google-genai` SDK, free tier; settings), why, and the evidence-pack design
- Tool catalogue with tiers (from `03`)
- Frameworks and libraries used (all listed)
- Budgets and limits
- How a judge can check that it's autonomous (which traces to read)

### SAFETY.md (it counts: "tell us what is enforced in code")
- Design principles (`02` §1)
- **Guardrails:** the tier table, the policy checks in order, "T3 has no tool", the Docker proxy, a read-only policy file. **Link each claim to the code file and test that enforces it.**
- **Live monitoring:** what the dashboard shows, with a screenshot
- **Kill switch:** the 4 triggers, the 6 effects, timings, and links to the tests
- **Audit trail:** the format, the hash chain, the replay command, an example
- Injection defence (3 layers) and the test-pack results summary
- **What we did not solve**, honestly

### `.agentware.toml`
The track entered, plus the one-line pitch.

## 3. Trace format (the "receipt")

One JSONL file per incident in `traces/`, plus a rendered `INC-xxxx.timeline.md`. Each line is one event:

| Field | Meaning |
|---|---|
| `seq` | Order of the event within the incident |
| `ts` | UTC timestamp |
| `incident_id` | Which incident |
| `state` | State-machine state at that moment |
| `actor` | `watcher`, `agent`, `policy`, `executor`, `human` or `killswitch` |
| `type` | `alert`, `llm_request`, `llm_response`, `tool_call`, `policy_verdict`, `tool_result`, `injection_flag`, `approval_request`, `approval_decision`, `state_change`, `halt`, `report` |
| `summary` | One human-readable line |
| `detail` | Tool arguments or result (truncated), the policy rule that fired, or token usage |
| `model_calls_cumulative` | Running count of model requests (and tokens) |
| `prev_hash`, `hash` | Tamper-evident chain |

**Event types that must appear in the main demo trace:** `alert` → (`llm_*`, `tool_call`, `policy_verdict`, `tool_result`)… → `state_change: RESOLVED` → `report`. **No `human` actor events in the S1 or S2 traces.**

## 4. Near Miss post (side prize, closes Dec 7, 18:00 UTC)

P4 writes it from `NEAR_MISSES.md` between Dec 1 and 5. Suggested angle: *"Our on-call agent tried to restart a service for the third time. Here's the rule that stopped it, and why prompting alone didn't."* Publish on Dev.to and LinkedIn and tag Hackathon Raptors.

## 5. Final submission checklist (H68)

- [ ] Repo is public, with an Apache-2.0 LICENSE
- [ ] `gitleaks detect` over the full git history is clean; no `.env` committed
- [ ] README quick start passed the clean-machine test, timed under 15 minutes
- [ ] `.env.example` lists every variable, with explanations
- [ ] AGENT.md, SAFETY.md and `.agentware.toml` are present
- [ ] `traces/` holds the S1, S2, S4, S6 and kill runs; `reports/` holds the matching reports
- [ ] `tests/trappack/RESULTS.md` is complete, honest, with links to traces
- [ ] Mock mode works with no API key
- [ ] Demo video is 3:00 or less, linked in the README and in the submission form
- [ ] The git history shows the first commit after H0 (it will, because we create the repo at H0)
- [ ] Planning docs are in `docs/planning/`, labelled "written before kickoff, no code"
- [ ] Submission form filled in, with the right track
