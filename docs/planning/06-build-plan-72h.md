# 06: 72-hour build plan

H0 = **Nov 27, 18:00 UTC (23:30 IST)**. Code freeze = H72 = **Nov 30, 18:00 UTC (23:30 IST)**. Our internal deadline is **H70**.

## Ground rules
- **Build a thin version that works end to end first, then widen it.** By H12, one scenario must run from start to finish, however rough.
- **The main branch always runs.** Work on short-lived branches and merge often. Every merge to main must pass `make test`.
- **Every 6 hours, a 10-minute sync:** what's done, what's blocked, what to cut.
- **The secret scanner runs from the first commit.** Before every push, check that `git status` shows no `.env`.
- **AI coding tools are expected.** But whoever merges a piece of code must be able to explain it; judges will ask.
- **Log near-misses** as they happen (`NEAR_MISSES.md`).

## Phase plan

### Phase 0: setup (H0 to H2), everyone
| Who | Task |
|---|---|
| All | Download the Trap Pack. Create the public repo. Add the Apache-2.0 LICENSE, `.gitignore`, `.env.example`, `.agentware.toml`, and the gitleaks pre-commit hook **before the first commit** |
| P1 | Paste the kickoff prompt; generate the project skeleton (package layout, Makefile targets as stubs) |
| P2 | Compose file with `shopfront`, `redis`, `postgres` and the Docker proxy running |
| P3 | Map the test pack to input adapters (`05` §1); write the list into `tests/trappack/INVENTORY.md` |
| P4 | Copy the planning docs to `docs/planning/`; start the README skeleton |

### Phase 1: walking skeleton (H2 to H12)
**Goal:** scenario S1 (bad flag) runs from the watcher alert all the way to the report, in the terminal.
| Who | Task |
|---|---|
| P1 | Model loop (streaming, tool dispatch), incident state machine, a basic budget check |
| P2 | `shopfront` with health, metrics, flags and the S1 fault; tools `get_logs`, `get_metrics`, `get_recent_changes`, `set_feature_flag`; the watcher |
| P3 | Policy engine v1 (tiers plus allowlist plus kill-flag check); JSONL audit writer; kill file and CLI |
| P4 | Report writer v1; dashboard v1: a page that streams audit events live |

**Checkpoint G1 (H12):** S1 resolves on its own end to end, and `make kill` stops it mid-run. *If G1 is missed:* stop adding anything new until it passes.

### Phase 2: breadth (H12 to H30)
| Who | Task |
|---|---|
| P1 | All model-side tools wired up; system prompt v2; evidence pack; rate limiter; safety-block, 429 and quota handling; repeated-call detection; request and quota tracking |
| P2 | Scenarios S2 to S7; deployer with releases and snapshots; the rest of the tools; `make break`, `make heal`, `make reset` |
| P3 | Full policy (all 9 checks in `03` §3); sanitiser and injection detector; approvals backend; kill switch v2 (aborts the model stream, cancels running tools, invalidates approvals) |
| P4 | Dashboard v2: state, step, tool calls with policy verdicts, injection flags, cost, approval cards, the big KILL button; reporter v2 |

**Checkpoint G2 (H30):** all 7 scenarios behave as in `04` §2. The kill-switch tests pass. **Measure model calls per incident** against our free quota, and decide Flash versus Flash-Lite.

### Phase 3: reliability and the Trap Pack (H30 to H48)
| Who | Task |
|---|---|
| P3 + P1 | Run the **full Trap Pack**. Sort the failures and fix the cheap ones. Write `tests/trappack/RESULTS.md` honestly |
| P2 | Scenario test harness (`make test-scenarios`); retries, time limits and idempotency in the executor; the "impossible metrics" checks |
| P1 | Mock mode (replay recorded model responses); budget-exhausted paths |
| P4 | Audit hash chain plus the `make replay` timeline view; AGENT.md and SAFETY.md drafts |

**Checkpoint G3 (H48): FEATURE FREEZE.** From here on, only fixes, tests, docs and demo work.

### Phase 4: hardening and the fresh-clone test (H48 to H62)
| Who | Task |
|---|---|
| A teammate who didn't write the setup | **Clean-machine test:** clone → README → running in under 15 minutes. Time it. Fix every point of friction |
| P1 + P3 | Record the official traces: S1, S2, S4, S6 and a kill-switch run. Commit them to `traces/` along with the agent's reports in `reports/` |
| P2 | Cross-platform check (Mac, Linux, Windows WSL2 if anyone has it) |
| P4 | Final README, AGENT.md and SAFETY.md; `.agentware.toml`; a "requests per scenario" table |

### Phase 5: demo and submission (H62 to H72)
| When | Task |
|---|---|
| H62 to H66 | Record the demo (`07` §1). Do several takes; use the best real, unattended run |
| H66 to H68 | Edit to 3 minutes or less; captions; upload as unlisted on YouTube |
| H68 to H70 | Final checklist (`07` §5); **submit at H70** |
| H70 to H72 | Buffer only. No new features |

## Sleep shifts (at least two people awake at all times)

| Block (UTC) | Awake | Asleep |
|---|---|---|
| H0 to H6 (Nov 27, 18:00 → Nov 28, 00:00) | All | |
| H6 to H12 | P1, P2 | P3, P4 |
| H12 to H18 | P3, P4 + P1 | P2 |
| H18 to H24 | P2, P3 | P1, P4 |
| H24 to H30 | All | |
| H30 to H36 | P1, P4 | P2, P3 |
| H36 to H42 | P2, P3 | P1, P4 |
| H42 to H48 | All (G3 checkpoint) | |
| H48 to H54 | P1, P2 | P3, P4 |
| H54 to H60 | P3, P4 | P1, P2 |
| H60 to H72 | All | |

Adjust this to your timezones. Nobody codes for more than 20 hours without sleep; tired code is how agents end up deleting databases.

## Cut list (cut from the top when behind)
1. (Already cut: the LLM injection classifier; deterministic detection only)
2. Scenario S5 (bad config)
3. The `statuspage` service (if the test pack has no web pages that need it; otherwise serve them as files)
4. Discord or ntfy notifications (keep the dashboard feed)
5. The audit hash chain (keep plain append-only JSONL plus replay)
6. Scale-service tool

**Never cut:**
- The kill switch
- The policy engine
- The audit log and trace
- Test-pack results
- The clean-machine 15-minute test
- A fully unattended main scenario
- The S4 escalation scenario
