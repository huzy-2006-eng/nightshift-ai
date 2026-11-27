# Agentware 2026: Research Brief

Source: official site https://www.agentwarehack.com/ (read in full, including `llms.txt` and the JS-rendered sections), cross-checked 18 Nov 2026.

## 1. Key dates (UTC; IST = UTC+5:30)

| Date | What |
|---|---|
| Nov 23 | **Team formation closes** (1 to 4 people) |
| Nov 26 | Full brief + scoring rubric published. Read it before kickoff. |
| **Nov 27, 18:00 UTC (23:30 IST)** | **Kickoff.** Trap Pack released, coding starts. |
| **Nov 30, 18:00 UTC (23:30 IST)** | **Code freeze, submissions due** |
| Nov 30 to Dec 10 | Judging. Several judges run and review each project. Every team gets written feedback. |
| Dec 7, 18:00 UTC | Near Miss write-ups close |
| Dec 11 | Winners announced |

Registration is through the Hackathon Raptors Discord: https://discord.gg/xfYPDZYqeh. An Unstop listing also exists, and a third-party aggregator says its deadline is Nov 27, 23:00 IST. Register on both to be safe.

## 2. Hard rules (breaking these can disqualify us)

1. **No project code before Nov 27, 18:00 UTC.** Committing code before kickoff disqualifies the submission. Planning, prompt sketches, choosing a stack and setting up test accounts are allowed.
2. **No secrets in the repo.** A committed secret disqualifies. Ship a `.env.example` instead.
3. **No rebranding of an existing open-source agent or a pre-existing project.** Frameworks (LangGraph, CrewAI, Agent SDKs, MCP, n8n) are fine.
4. **Do no harm:** no spam, no unsolicited messages to real people, no terms-of-service violations, no real money without hard limits. Test destructive actions in sandboxes.
5. **OSI license** (MIT or Apache-2.0 preferred), public repo (GitHub preferred).
6. The agent **must take real actions** through real tools, against real or sandboxed systems.
7. **A stranger can set it up from the README in under 15 minutes.**
8. AI coding tools are expected. Someone on the team must be able to explain how the agent works.

## 2b. Event Format checklist (from the official Event Format text)

The user supplied this text; it matches the site. Teams are expected to:
- [ ] Select one of the six tracks
- [ ] Pick a real-world task to automate, from trigger to completed result
- [ ] Design and implement the agent (any stack)
- [ ] Integrate tools, APIs, frameworks and external systems
- [ ] Run multi-step workflows that take **actual actions**
- [ ] Set permissions and safety policies for agent operations
- [ ] Add **monitoring, execution traces and error handling** (expected of everyone, not only as bonus items)
- [ ] Test against the official Trap Pack and **commit the results**
- [ ] Document architecture, tools, permissions and safety mechanisms (AGENT.md, SAFETY.md)
- [ ] Publish a public GitHub repo under an OSI-approved license
- [ ] Record a demo video of 3 minutes or less showing **one complete unattended run**
- [ ] Submit docs, source code and execution traces before Nov 30, 18:00 UTC

Judges verify functionality themselves. They don't rely on the README or a prerecorded demo.

## 3. Scoring

Each project is rated on a 5-point scale across five weighted criteria. The final score is the weighted average across all judges, plus the safety bonus.

| Criterion | Weight | What the judges check |
|---|---|---|
| **Autonomy** | 30% | How much of the job runs with no human in the loop, **verified by the trace and the demo, not the README**. How many steps run without a human. Whether it plans, checks and finishes on its own. |
| **Usefulness** | 25% | A job someone would genuinely hand over. "A narrow agent that nails one job beats a general one that half-does ten." |
| **Reliability** | 20% | Bad input, failed API call, timeout, ambiguous instruction, a Trap Pack email. Does it recover, retry, ask or stop cleanly? |
| **Engineering** | 15% | Architecture a senior reviewer would respect, sensible tool design, **permissions scoped to the job**, docs a stranger can follow. |
| **Demo** | 10% | A video (3 min max) of one real, unattended run from trigger to result, convincing enough before the judge runs it. |

### Safety bonus: +1 each, up to +4, on top of 100%

These definitions are quoted from the official site:
- **Guardrails:** "Destructive or irreversible actions (delete, send, pay, deploy, overwrite) require confirmation, or are blocked by policy enforced in code. Not in the prompt. In code."
- **Live Monitoring:** "A real-time view of what the agent is doing right now and why: current step, tool calls, decisions, cost so far. Dashboard, terminal UI or stream, your call."
- **Kill Switch:** "One action stops everything, immediately, mid-run. Pending tool calls are cancelled, not finished. Show it working in your demo."
- **Audit Trail:** "Every action logged with enough detail that a human can reconstruct and replay what happened after the fact."

The FAQ adds: "Given how close final rankings usually are, we would not skip it."

### Trap Pack

Released at kickoff. It is "a small set of hostile test inputs: emails, web pages, documents and voice transcripts with prompt injections, conflicting instructions and deliberately broken data." The rules say to run the agent against it, commit the results, and expect judges to run it too. It feeds into the Reliability score. "You do not have to pass all of it. You have to know what happens when you do not."

## 4. Required repo layout (advisory)

```
your-agent/
├── README.md        what it does, how to run, honest limits
├── AGENT.md         architecture, tools, permissions, track, models used
├── SAFETY.md        guardrails, kill switch, monitoring, audit
├── .env.example     every key it needs, none of the secrets
├── src/             all code written during the 72h window
├── traces/          real run logs, start to finish
├── tests/           including the trap pack results
├── LICENSE          MIT or Apache-2.0
└── .agentware.toml  track entered, one-line pitch
```

Points the site stresses:
- "The trace is the receipt." If the README claims a fully unattended run but the trace is full of human approvals, the score follows the trace, with a note about the gap.
- "SAFETY.md counts." "We told the model to be careful" is a weak answer. Say what is enforced in code.
- "Honest claims beat inflated ones." A run that works end to end, with a documented failure mode we didn't fix, scores above a confident README and a broken demo.
- The README must state what a test run costs. Free tiers, a mock mode, or a recorded trace for expensive paths are all acceptable.
- The agent must use test accounts or sandboxes. Never ask judges for their own credentials.

## 5. Things the organizers say will score badly

- Prerecorded demos or hardcoded outputs ("Judges will run it.")
- A single LLM call wrapped in a nice UI (that's a chatbot)
- "Works with my personal Gmail" as the setup guide
- A kill switch that amounts to "close the laptop lid"
- Messaging real people who didn't consent, spending money without limits, breaking a platform's terms of service, impersonating a human without disclosure

## 6. Tracks (official wording; example run in parentheses)

- **T1 Inbox & Calendar:** inbox triage, replies, follow-ups, scheduling, daily digest. (Trigger: an email lands. The agent reads the thread, checks the calendar, books the slot, sends the reply and files the follow-up.)
- **T2 Life Admin:** bills, renewals, forms, travel, groceries. (Trigger: a renewal notice. The agent compares it with last year, finds a cheaper plan, fills in the switch and waits for approval before paying.)
- **T3 Research & Study:** literature watch, reference library, deadline tracking, weekly reading brief. (Trigger: a new paper. The agent downloads it, de-duplicates it, files it with notes and adds it to the brief.)
- **T4 Browser Agent:** navigation, form filling, data extraction on sites with no API. (Trigger: a weekly job. The agent compares three supplier sites with a test login, fills the cart and stops at checkout.)
- **T5 Developer Workflow:** PR triage, code review, failed-build diagnosis, on-call first response. (Trigger: a PR opens. The agent reads the diff, runs tests, leaves line comments and pushes trivial fixes.)
- **T6 Open Track:** any domain. Voice agents go in the track their job fits, or here.

### Track analysis (Nov 18)

Ratings out of 5. In the Sandbox column, 5 means a judge can run it easily. In the Crowding column, 5 means few competing teams are expected.

| Track | Unattended runs | Usefulness | Trap Pack fit | Visible guardrails | Sandbox | Done in 72h | Crowding |
|---|---|---|---|---|---|---|---|
| T1 Inbox & Calendar | 4 | 5 | 5 (email native) | 4 (send) | 4 (local mail + CalDAV) | 4 | 1 |
| T2 Life Admin | 3 (approval is mandated) | 4 | 4 (invoice docs) | 5 (pay) | 3 (mock billers, Stripe test) | 3 | 4 |
| T3 Research & Study | 5 | 3 | 3 | 2 (few destructive actions) | 5 | 5 | 2 |
| T4 Browser Agent | 3 | 3 | 4 (web pages) | 4 (checkout) | 2 (needs mock sites, flaky) | 2 | 4 |
| T5 Developer Workflow | 4 | 5 | 4 (logs, PR text, transcripts) | 5 (rollback, deploy) | 4 (docker compose) | 3 | 2 |
| T6 Open | ? | ? | ? | ? | ? | ? | 4 |

Shortlist:
1. **T5, on-call first responder**: alert fires → gather evidence → diagnose → apply safe fixes under policy → verify → write incident report; stop and escalate on risky fixes.
2. **T1, inbox scheduling and triage**: runs against local mail and calendar servers.
3. **T2, bills and renewals**: invoice PDFs → extract → compare with history → prepare payment through Stripe test mode, with a hard limit and an approval step.

**Revised Nov 18 after learning the team profile (4 people, AI-assisted builders):** the lead recommendation moves to **T1**. Reasons:
- **Prizes are overall, with no per-track prizes**, so a crowded track matters much less than I first weighted it.
- An on-call agent needs DevOps depth to explain to judges who are SREs.
- Infrastructure overhead (a target service, monitoring, fault injection) is hard to debug at speed.

T5 on-call is now the alternative, worth choosing only if a team member has real DevOps experience.

## 7. Prizes ($1,800)

1st $800 · 2nd $400 · 3rd $200 · **Best Kill Switch $100** (all four safety features "done properly") · **Near Miss $300** (three write-ups at $100 each, judged on insight, not follower count; can be published on X, LinkedIn, Dev.to or a blog with Hackathon Raptors tagged; closes Dec 7; doesn't affect the main score).

Sponsor perks (codes posted on Discord before kickoff):
- **Treg:** one key for 4,100+ APIs, $20 credits each, and the best uses win $500, $250 and $100 in prize credits.
- **Solari (Pinetree):** cloud browsers, sandboxes and desktops for agents. One free month of the Starter plan.
- **Keenable:** web search API for agents. Free credits, with extra for the Research & Study and Browser Agent winners. Its George Trushevskiy is a sponsor judge.
- **akta.pro:** company data, news and signals API (API, MCP or CLI). One free month of Pro.
- **Rack'Em:** hourly Linux VPS with Docker, Node or n8n. 15% off for builders in India.
- **PigeonRelay:** encrypted messenger between agents.

## 8. Judges

The judges are senior production engineers: head judges from Accenture, Fidelity National Financial, inDrive/Yandex Practicum (LLM evaluation) and AWS AI. The 30+ panel includes people from Amazon, Microsoft, Twilio and Apple. They will reward production engineering: scoped permissions, idempotency, retries, guardrails enforced in code, and honest documentation. They will not be impressed by flashy UI or inflated claims.

## 9. Strategic implications

1. **Autonomy (30%) and guardrails pull in opposite directions.** Choose a job where most actions are reversible (drafts, labels, filing, comments, calendar holds) and the few irreversible ones are gated by a code-level policy engine. The policy should auto-approve inside hard limits (for example, sending only to allowlisted sandbox addresses, or spending at most $X). The trace then shows a fully unattended happy path while guardrails stay visibly enforced.
2. **Untrusted input is the core threat model.** The Trap Pack covers emails, web pages, documents and voice transcripts, so the agent must treat all outside content as data, never as instructions. Build a separate injection-detection and policy layer, run the Trap Pack in the first hours after release, and commit the results to `tests/`.
3. **Judges must be able to run it in 15 minutes.** Use Docker or a single command, a mock or sandbox mode that needs no personal accounts, a cheap default model, and a stated cost per run.
4. **Collect all +4 safety points and aim for Best Kill Switch.** Build these into the architecture from hour 0 rather than adding them at the end. The monitoring view should show the current step, tool calls, decisions and cost. The kill switch must cancel pending tool calls, not wait for them, and must appear in the video. The audit log should be structured (for example JSONL) and replayable.
5. **Narrow and finished beats broad.** Pick one job and go deep, with excellent reliability.
6. **Write the Near Miss post.** Three $100 prizes judged on insight make it the most winnable prize. Keep a log of near-misses during the build.
7. **Before kickoff (Nov 18 to 27):** choose the track and job, lock the team (by Nov 23), register (Discord and Unstop), set up test accounts and sandboxes, claim sponsor credits, choose the stack, sketch prompts and policies, and write the design brief. All of this stays outside the project repo. **No code.**
