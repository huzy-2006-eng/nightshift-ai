# Agentware 2026: Team Plan (Track 5, On-call First Responder)

> **Planning documents only.** Everything here was written before kickoff and contains no project code, as the rules allow: "Planning, sketching prompts, picking your stack, setting up test accounts: all fine." At kickoff, these files go into the repo under `docs/planning/` with a note saying exactly that.

**Working name:** *Nightshift*. Rename it if you like.
**One-line pitch:** An on-call agent that handles the 3am page on its own. It investigates, applies safe fixes within limits enforced in code, verifies that the fix worked and writes the incident report. It stops and pages a human before anything risky.

## Files

| # | File | What it is | Owner |
|---|---|---|---|
| 01 | `01-pre-kickoff-checklist.md` | Day-by-day tasks from Nov 20 to kickoff | Everyone |
| 02 | `02-architecture.md` | Components, incident lifecycle, data flow, model settings | P1 |
| 03 | `03-tools-and-permissions.md` | Every tool, its permission tier, and the policy rules | P2 + P3 |
| 04 | `04-sandbox-and-scenarios.md` | The small system the agent looks after, plus the fault scenarios | P2 |
| 05 | `05-threat-model-trap-pack.md` | Hostile-input cases and our defence for each | P3 |
| 06 | `06-build-plan-72h.md` | Hour-by-hour build plan, checkpoints, sleep shifts, cut list | Everyone |
| 07 | `07-demo-docs-submission.md` | Demo script, README / AGENT / SAFETY outlines, trace format, submission checklist | P4 |
| 08 | `08-prompt-sketches.md` | Prompt drafts to test in a chat window before kickoff | P1 |
| 09 | `09-KICKOFF-PROMPT.md` | The message to paste into Claude Code at H0 | Everyone |

## Roles

| Person | Role | Owns |
|---|---|---|
| **P1** | Agent core | The agent loop, incident state machine, model client, budgets, prompts, mock mode |
| **P2** | Sandbox and tools (**domain lead**) | Target app, fault scripts, Docker setup, Docker access proxy, tool implementations. Studies incident response hardest and answers the judges' "why" questions |
| **P3** | Safety | Policy engine, input sanitiser and injection defence, kill switch, audit trail, test-pack runs |
| **P4** | Monitoring and delivery | Live dashboard, approval screen, incident reports, all docs, demo video, Near Miss post, final submission |

Each safety bonus point has an owner: Guardrails → P3, Live Monitoring → P4, Kill Switch → P3 (logic) and P4 (button), Audit Trail → P3.

## Key times

| When | UTC | IST |
|---|---|---|
| **Every member registered on the form** (tally.so/r/zEjvlg) | Before H0 | Before H0 |
| Official brief and rubric published | Nov 26 | Nov 26 |
| **Kickoff (H0)** | **Nov 27, 18:00** | **Nov 27, 23:30** |
| Internal submission target (H70) | Nov 30, 16:00 | Nov 30, 21:30 |
| **Code freeze (H72)** | **Nov 30, 18:00** | **Nov 30, 23:30** |
| Near Miss write-up closes | Dec 7, 18:00 | Dec 7, 23:30 |

## Changes from the official brief (Nov 26)
- **Each person must fill in the registration form** (https://tally.so/r/zEjvlg). Joining Discord does **not** register you. The Trap Pack and the submission form are emailed to registered builders at H0, and prizes are paid only to registered builders.
- There's no separate team deadline. One person submits the form for the whole team, listing every member, before H72. We can resubmit until the freeze.
- New Discord link: https://discord.gg/NG7Drqm2PT
- **Developer Workflow winners also get $5,000 in onBuzz credits.**
- Judges send **written questions**, and someone must be able to explain the code.
- "Commit often. A steady history from kickoff to freeze shows the code is new."
- The full brief is saved as `official-brief-2026-11-26.txt`.

## The rules we must never break

1. No project code before H0. Docs and prompt sketches only.
2. No secrets in git. A `gitleaks` secret scanner pre-commit hook is set up at H0, before the first commit.
3. Never message real people. Pages go to the local dashboard, or to the team's own test channel.
4. Never ask judges for their own credentials. All they need is Docker and a **free** Gemini API key (2 minutes, no card), or mock mode for no key at all.
