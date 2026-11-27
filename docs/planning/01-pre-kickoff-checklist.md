# Pre-kickoff checklist (Nov 20 → Nov 27, 18:00 UTC)

Everything below is allowed under the rules. **Do not write project code**: no repo with code, no prototype of Nightshift. Practising on unrelated toy examples from official tutorials is fine (that's learning), but throw the code away and don't reuse it.

## Fri Nov 20: lock the team
- [ ] All 4 people join the Hackathon Raptors Discord (https://discord.gg/xfYPDZYqeh) and register there.
- [ ] Register the team on the Unstop listing as well, to be safe.
- [ ] Confirm the roles P1 to P4 (see `00-INDEX.md`).
- [ ] Everyone reads `../agentware-research.md` and `00` to `03` of this folder.
- [ ] Make a team group chat for the build, separate from Discord.

## Sat Nov 21: learn the domain (everyone; P2 goes deepest)
Read the free online *Google SRE Book*, chapters "Being On-Call", "Effective Troubleshooting", "Emergency Response", "Managing Incidents" and "Postmortem Culture". About 3 hours in total.
- [ ] Read 3 to 5 public post-mortems (for example the GitLab 2017 database incident and Cloudflare's public post-mortems). For each one, note what a first responder should have done automatically and what needed a human.
- [ ] P2 writes a one-page "incident response cheat sheet" for the team: triage, mitigate before fixing the root cause, verify, communicate, write the post-mortem.
- [ ] Practise answering: *"Why did your agent restart before rolling back?"*, *"What stops it restarting forever?"*, *"How do you know the fix worked?"*

## Sun Nov 22: learn the stack (official tutorials only, then throw the code away)
- [ ] P1: Gemini API docs on function calling, streaming, rate limits and errors. The `google-genai` Python SDK README.
- [ ] P2: the Docker Compose getting-started guide, the Docker SDK for Python docs, the FastAPI tutorial up to "Background Tasks".
- [ ] P3: OWASP Top 10 for LLM Applications (LLM01 prompt injection, LLM06 excessive agency), and the `gitleaks` README.
- [ ] P4: FastAPI server-sent events (SSE) for live streaming to the browser; pick a minimal UI approach (plain HTML + HTMX, or one small page).
- [ ] Everyone: install Docker Desktop (or Docker Engine), Python 3.12, `uv`, `git`, and `gitleaks`. Run `docker run hello-world` successfully.

## Mon Nov 23: team formation closes
- [ ] Confirm all 4 members appear on the team in Discord and Unstop **before** the deadline.
- [ ] **Each person** creates a **free Gemini API key** in Google AI Studio with their own Google account. **Never add billing or a card.** Keep the key in a password manager, never in chat or a file in git.
- [ ] Each person opens aistudio.google.com/rate-limit and writes their project's real free-tier limits per model here: ______. That tells us whether Flash or Flash-Lite is our default (`02` §4).
- [ ] Create a GitHub **organisation or account** for the team. Do **not** create the project repo yet; we create it at H0 so its history starts after kickoff.
- [ ] Turn on GitHub secret scanning and push protection for the org (the defaults for public repos; check them).
- [ ] Claim sponsor perks when the codes appear on Discord: Treg ($20 free credits; check whether it covers Gemini or Claude calls, which would be free extra quota), Solari, akta.pro, Rack'Em (15% off for India, useful as a fallback demo host).

## Tue Nov 24: prompt sketching (allowed)
- [ ] P1 tests the prompts in `08-prompt-sketches.md` in **Google AI Studio** (free), choosing the same Flash-Lite model the agent will use, pasting in **hand-written** fake alerts and log snippets.
- [ ] P3 writes 15 to 20 hostile examples in plain text (see `05-threat-model-trap-pack.md`) and checks how the draft prompts react. Record the results in prose. These become our own test cases at H30.
- [ ] Confirm the injection screener is deterministic rules only, to save free quota (`02` §6).

## Wed Nov 25: rehearse
- [ ] Walk through the 72-hour plan (`06`) together: who is awake when, who reviews whose work.
- [ ] P4 storyboards the demo video (`07` §1) and decides on recording software (OBS) and screen layout.
- [ ] P4 drafts **outlines only** for README, AGENT.md and SAFETY.md (headings and bullet points, no code).
- [ ] Agree on a **sleep schedule**. Kickoff is 23:30 IST, so night one matters.

## Thu Nov 26: read the official brief
- [ ] Read the full brief and rubric the moment they're published (www.agentwarehack.com, and Discord).
- [ ] List every difference from our plan and update these docs, especially required files, trace format and anything about the Trap Pack's format.
- [ ] Finalise `09-KICKOFF-PROMPT.md`.

## Fri Nov 27: kickoff day
- [ ] **URGENT: all 4 people fill in https://tally.so/r/zEjvlg** before 18:00 UTC. Discord alone doesn't count. Join the new Discord (https://discord.gg/NG7Drqm2PT) too.
- [ ] Rest during the day.
- [ ] **17:30 UTC (23:00 IST):** team call. Machines on, Docker running, API key ready.
- [ ] **18:00 UTC (23:30 IST): H0.**
  1. Download the Trap Pack.
  2. Create the public repo.
  3. Install the secret-scanning pre-commit hook before the first commit.
  4. Paste the kickoff prompt into Claude Code.

## Before H0, keep a copy of this folder somewhere durable
This cloud session's container can be reclaimed. Download this folder, or store it in a private planning repo that contains **no code**, so it's available at kickoff.
