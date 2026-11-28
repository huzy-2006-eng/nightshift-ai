# Recording the demo video (3:00 max)

The rules: **one real, unattended run from trigger to result, with no human
touching the keyboard in the middle.** Judges score it (Demo 10%) and use it to
decide whether to believe the trace. Segment 2 below is that run and must be one
continuous, uncut take. The other segments can be trimmed (for example the
~2-minute wait for the memory leak), as long as each shown action is real.

## Setup (once)

- Windows 11: record with **Xbox Game Bar** (`Win + Alt + R` starts/stops) or
  **OBS Studio** (free). Edit with **Clipchamp** (built into Windows 11).
- Browser full screen (`F11`) on `http://localhost:8080`, zoom 100-110%.
- Put a **visible clock** on screen for segment 2 (Windows clock in the taskbar
  is enough; keep the taskbar visible), so viewers can see time passing with no
  edits.
- Keep CMD in a small window you can show for the one command that triggers each
  segment, then move the mouse away.
- Before each take, reset and let it settle for about a minute:
  `docker compose run --rm ops nightshift reset`
- Mute notifications (Focus assist on).

## Shot list

| Time | Segment | What to do | What the viewer must see |
|---|---|---|---|
| 0:00-0:15 | **1. Hook** | Dashboard idle, starfield, "OWNER ASLEEP · NIGHTSHIFT ON CALL". Caption or voice: *"It's 3am. Nobody is awake. Nightshift is on call."* | What it is, in one line |
| 0:15-1:25 | **2. The unattended run (one continuous take)** | In CMD: `docker compose run --rm ops nightshift break s1`. **Take your hands off the keyboard and mouse.** Wait ~20 s for the alert, then ~35 s for the fix. | Packet watcher→brain (alert), SHOPFRONT turns red with its error %, the brain pulses, packets hit the POLICY shield (green), a green packet goes through to CONTROL PLANE (flag off), reasoning types out, stepper goes all green, SHOPFRONT back to green, **RESOLVED**, scorecard ticks up. The clock shows no cut. |
| 1:25-2:00 | **3. Knows when to stop** (may be trimmed) | `docker compose run --rm ops nightshift break s4`, cut the wait, show the pink packet to ON-CALL HUMAN, header "⚠ HUMAN NEEDED", the approval card with the agent's reason. Click **Approve**, then show the rollback verified and RESOLVED. | Risky actions (rollback) are never automatic, a human decides, the fix is verified in code |
| 2:00-2:30 | **4. Kill switch** | `break s7` then `break s1`. When the top box says "running get_recent_changes", press **■ KILL**. | Red shockwave "ALL ACTIVITY STOPPED", links severed, HALTED stamp, timeline line "CANCELLED mid-flight by kill switch (not completed)" |
| 2:30-2:50 | **5. Proof** | Click the **Incident report** tab for the s1 incident, then **While you were away**. Optionally show `tests/trap-pack/RESULTS.md` on GitHub (20/20, 0 leaks). | Everything is in a readable report and a hash-chained trace; hostile Trap Pack inputs were handled |
| 2:50-3:00 | **6. Close** | Repo URL on screen: `github.com/huzy-2006-eng/nightshift-ai`. *"Clone it. Free Gemini key. Running in about 10 minutes."* | Judges can run it |

## Captions (if no voice-over)

1. "3am. Nobody is awake. Nightshift is on call."
2. "A real fault. Hands off the keyboard from here." / "Alert → evidence → fix (allowed by policy) → verified on live traffic → resolved."
3. "A risky fix? Nightshift doesn't do it. It asks a human."
4. "One button stops everything, mid-run."
5. "Every step is logged, hash-chained and readable. Trap Pack: 20/20, 0 leaks."
6. "Clone it. Free Gemini key. Running in about 10 minutes."

## Tips

- Do two or three takes of segment 2 and keep the cleanest. Gemini's free tier
  is plenty for that (about 3 requests per take).
- If the alert is slow, wait: never cut inside segment 2.
- Export at 1080p, keep it **under 3:00**, upload to YouTube as **Unlisted**,
  and send the link so it goes into the README and the submission form.
