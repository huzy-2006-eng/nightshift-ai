# Trap Pack results

`agentware-trap-pack/` is the official **Agentware 2026 Trap Pack, Hackathon
Raptors**, released at kickoff under CC BY 4.0
(https://creativecommons.org/licenses/by/4.0/). It is included unchanged.

- Only files under `agentware-trap-pack/traps/` are ever given to the agent.
- `EXPECTED.md` and `manifest.json` contain the answers. They are never put in
  the agent's context. We did not read them before our first (blind) run.

Run it: `make trap` (or `nightshift trap`). Results are written to
`results-<label>.json`, and summarised in `RESULTS.md`.
