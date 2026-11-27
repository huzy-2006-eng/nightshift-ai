# 09: Kickoff prompt (paste into Claude Code at H0, Nov 27, 18:00 UTC)

## Before pasting
0. All 4 members are registered on the form, and the kickoff email with the Trap Pack and the submission form has arrived.
1. The Trap Pack is downloaded.
2. The public GitHub repo `nightshift` has been created **empty**, after 18:00 UTC.
3. The repo is attached to the Claude Code session (cloud session: add the repo; local: `git clone` it and open Claude Code in that folder).
4. This `agentware-plan/` folder and `agentware-research.md` are available in the session: paste them, upload them, or copy them into the repo under `docs/planning/`.
5. Nobody has typed an API key into the chat. Keys go only into the local `.env`.

## The prompt

> It is now H0 of the Agentware hackathon (kickoff Nov 27, 18:00 UTC; code freeze Nov 30, 18:00 UTC). We are building **Nightshift**, a Track 5 (Developer Workflow) on-call first-responder agent. The full plan is in `docs/planning/` (files 00 to 08) plus `agentware-research.md`. Read all of it before writing anything. The official brief, the rubric and the Trap Pack are in `<path>`. Point out anything in them that contradicts our plan before you start.
>
> Constraints you must hold throughout:
> - Python 3.12, `uv`, FastAPI, the Docker SDK for Python, the `google-genai` Python SDK (Gemini free tier; model from `NIGHTSHIFT_MODEL`, default Flash-Lite; our own function-calling loop; client-side rate limiter; evidence pack gathered in code before the first model call; never attach billing), Docker Compose v2.
> - Guardrails are enforced in code, never only in prompts. T3 actions have no tool at all. The agent reaches Docker only through the restricted access proxy.
> - No secrets in git: `.env` is gitignored, and the gitleaks pre-commit hook goes in **before the first commit**.
> - Never message real people; never ask judges for credentials.
> - Every component writes to the audit log from day one.
>
> First task (Phase 0, H0 to H2, `06-build-plan-72h.md`):
> 1. Create the repo foundation: Apache-2.0 LICENSE, `.gitignore`, `.env.example`, `.agentware.toml`, gitleaks pre-commit config, the project skeleton from `02` §7, and a Makefile with the targets listed there (stubs are fine).
> 2. Create the Docker Compose file with `shopfront` (minimal health and metrics only), `redis`, `postgres` and the Docker access proxy restricted to list, inspect, logs and restart.
> 3. Copy the planning docs into `docs/planning/`, with a header note saying they were written before kickoff and contain no code.
> 4. Make the first commit, then tell me what's ready and propose the Phase 1 task split for P1 to P4, following `06`.
>
> After that we'll work phase by phase. At each checkpoint (G1 at H12, G2 at H30, G3 at H48), check the result against its gate in `06` before moving on, and tell us plainly if we're behind so we can use the cut list.

## At each later session restart
If the session is reset mid-hackathon, paste this:

> Continue Nightshift. Read `docs/planning/06-build-plan-72h.md` and the latest commit log, tell me which phase and checkpoint we're at, and what's left before the next checkpoint.
