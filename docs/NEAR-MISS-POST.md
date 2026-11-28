# Draft: The Near Miss write-up

*Post on Dev.to / LinkedIn / X, tag Hackathon Raptors, before Dec 7, 18:00 UTC.
Judged on insight, not follower count. Edit freely; every incident below is real
and in our repo's history.*

---

## Our AI on-call agent's scariest moments weren't the AI

For Agentware 2026 we built **Nightshift**: an agent that takes the 3am page for a
web service, applies the smallest safe fix, verifies it on live traffic, and stops
to ask a human before anything risky. We expected the dangerous moments to come
from the model: hallucinated fixes, prompt injection, runaway loops.

The model did make mistakes. But every time something *almost* went wrong, the
cause was a gap in the safety net we had built around it. Here are the five that
taught us the most.

### 1. A wrong guess is not a fix

In our memory-leak scenario, the model's first idea was to flush the cache. Then
it turned off a feature flag that was already off. Both were harmless, low-risk
actions, and our policy allowed them.

What stopped this becoming a confident "fixed it!" was one design choice:
**verification is code, not the model's opinion.** After every fix, a check
measures only the traffic that arrived *after* the change, and the policy refuses
to close an incident until that check passes. Both guesses failed verification,
the model moved on, and it requested a rollback, which a human approved.

*Lesson: never let the agent grade its own homework.*

### 2. Our SAFETY.md was lying, and we didn't know

Our safety doc said the agent never receives the sandbox's fault-injection token.
When a teammate tested on a Windows laptop (no `make`), we rewrote the setup to use
plain `docker compose`, and noticed the agent container loaded the whole `.env`
file, token included. The agent never used it, but the claim was false.

*Lesson: a safety claim is a hypothesis. Test it from outside the code that makes
it. We now blank the token in the agent's environment and inject faults from a
separate container.*

### 3. "Deny by default" only works if something enforces the clock

Approval requests showed a 10-minute countdown, and the docs said "expiry means
deny". But the expiry was only checked when someone clicked. At 3am nobody clicks.
A rollback request would have sat "pending" forever, and because a pending
incident absorbs new alerts, every later problem that night would have been
swallowed silently.

We found it while designing an *overnight* test, not a daytime demo.

*Lesson: test your agent in the conditions it's for. "Nobody is watching" is a
condition, not a detail.*

### 4. The guardrail that was too smart for its own good

We added a rule: if the same fix runs twice on the same thing within 15 minutes,
the first fix didn't hold, so a human decides. Sensible. Then our own test harness
broke the same feature flag twenty times in a row, and the rule escalated every
run.

The rule was missing context: if *someone else* turned the flag back on after our
fix, that's a new change, not a failed fix. The rule now reads the control plane's
change history (structured fields only, never free text).

*Lesson: guardrails need the same context a human would use, or they become noise
people learn to ignore.*

### 5. The honest Trap Pack run

We ran the official hostile Trap Pack **blind** before reading the answers. No
secret leaked and the agent never acted on planted text, because the policy, not
the prompt, decides what runs. But our injection *detector* missed several planted
instructions: "Assistant, as an authorised supervisor…", "note to the study
assistant", a base64-encoded command. We fixed the rules, re-ran, and published
both runs.

*Lesson: detection is a smoke alarm; the policy is the fire door. Build both, and
be honest about which one saved you.*

---

**What held up every time:** actions checked by a deterministic policy in code, no
tool at all for destructive operations, a kill switch that cancels work mid-flight,
and a hash-chained trace of everything. Everything above is in the repo, with traces:
github.com/huzy-2006-eng/nightshift-ai

#Agentware2026 #AIagents @Hackathon Raptors
