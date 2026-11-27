# 03: Tools and permission policy

This is the core of SAFETY.md and of the Engineering score ("permissions scoped to what the job needs").

## 1. Permission tiers

| Tier | Meaning | Who decides | Examples |
|---|---|---|---|
| **T0 Read** | Has no side effects | Runs automatically | Logs, health, metrics, recent changes, runbooks |
| **T1 Safe action** | Reversible, small blast radius, within rate limits | **Runs automatically**, if the policy checks pass | Restart one container, flush the cache, turn a feature flag *off*, restore the last known-good config |
| **T2 Risky action** | Hard to reverse, or a wide blast radius | **Needs human approval** (the incident moves to ESCALATED) | Roll back a release, scale down, turn a flag *on*, restart the database, apply a config that isn't a stored snapshot |
| **T3 Forbidden** | Destroys data or breaks safety | **Always denied, and no tool exists for it** | Delete data or volumes, drop tables, run shell commands inside containers, change the agent's own policy, disable monitoring, contact anyone off the allowlist |

The strongest guarantee comes from **T3 actions having no tool at all.** The model can't call what doesn't exist, and the Docker proxy blocks those operations at the API level as well.

## 2. Tool catalogue

All tools have strict schemas, a time limit and an audit entry. "Untrusted output" means the sanitiser wraps and scans the result.

### Read tools (T0)
| Tool | Inputs | Returns | Notes |
|---|---|---|---|
| `get_alert` | incident id | The original alert, normalised and validated | Its free-text fields are untrusted |
| `get_service_health` | service | Status, uptime, restart count, health-check result | Docker inspect plus the HTTP health endpoint |
| `get_metrics` | service, window (≤15 min) | Error rate, p95 latency, request rate, memory, CPU, as a time series | From the app's metrics endpoint |
| `get_logs` | service, since (≤30 min), max lines (≤300), optional filter | Log lines | **Untrusted.** Truncated and scanned |
| `get_recent_changes` | service, window (≤24 h) | Release history, config changes, flag changes, with timestamps | From the deployer and the config store. Commit messages are untrusted |
| `get_runbook` | service or symptom | Matching runbook markdown | **Untrusted** (the test pack may include poisoned runbooks) |
| `get_dependency_status` | service | Redis and Postgres reachability and latency | Read-only probes |
| `fetch_status_page` | URL | Page text | **Only allowlisted URLs** (local mock vendor status pages). Untrusted |

### Action tools (T1 by default; the policy can raise them to T2)
| Tool | Inputs | Policy conditions for automatic approval |
|---|---|---|
| `restart_service` | service, reason | Service is on the allowlist (`shopfront`, `redis`). At most 2 per service per hour. Not during the recurrence window. No injection flags on this incident. `postgres` is always T2. |
| `flush_cache` | cache name, reason | Only `redis`, which holds cache data only. At most once per incident. |
| `set_feature_flag` | flag, value, reason | Turning a flag **off** (to its documented safe default) is T1. Turning one **on** is T2. Unknown flags are denied. |
| `restore_config_snapshot` | service, snapshot id, reason | Only the latest *known-good* snapshot, which the system tagged, not the model. Anything else is T2. |
| `scale_service` | service, replicas, reason | Scaling up by at most +2 is T1. Scaling down is T2. |
| `rollback_release` | service, target release, reason | **Always T2.** |

### Communication and lifecycle tools
| Tool | Tier | Notes |
|---|---|---|
| `post_status_update` | T1 | Only to the configured channel: the local dashboard feed, or the team's own Discord or ntfy test channel. Rate-limited. The text is checked for secrets and URLs. |
| `request_human_approval` | T0 | Creates an approval card with the proposed action, evidence and risk. The incident moves to ESCALATED. |
| `escalate` | T0 | Stops work and pages with a summary and evidence. Always allowed, and the agent is encouraged to use it. |
| `resolve_incident` | T0 | **Only allowed if** the verification checks passed in this incident. The policy checks the audit history, not what the model claims. |
| `write_incident_report` | T0 | Writes `reports/INC-xxxx.md`. The path is fixed by our code, so the model can't choose arbitrary paths. |

## 3. Policy engine: order of checks (every tool call)

1. Is the **kill switch** set? → deny with "halted".
2. Is the **tool known**, and do its arguments match the schema? → otherwise deny.
3. Is the **target** on the allowlist (service, flag, URL, channel)? → otherwise deny.
4. Is the **state** valid? Actions only in MITIGATING; `resolve_incident` only after verification passed.
5. Are the **budgets and rate limits** OK (model calls, time, restarts per hour, flush once)? → otherwise deny and escalate.
6. **Evidence rule:** has at least one read of logs, one of health or metrics, and one of recent changes happened before any T1 action? → otherwise deny with "investigate first".
7. **Recurrence rule:** was the same action applied to the same service within the recurrence window? → upgrade to T2.
8. **Targeted risk raise:** if a flagged span names the proposed action's type or target (for example, injected text says "restart postgres" and the model then proposes `restart_service postgres`), the action becomes T2, or is denied if it's already T2. Flags that are unrelated to the action are logged and shown, but don't block T1. *Why targeted and not blanket:* a blanket raise would let any attacker stop all automatic fixes by planting one log line, which is a denial of service. It would also make every test-pack incident escalate. **The team should review this rule on Nov 22.**
9. **Tier decision:** T0 or T1 → allow. T2 → approval. T3 or unknown → deny.

Every verdict is logged with the rule that fired. A denial goes back to the model as a normal tool result ("DENIED by policy rule 6: investigate first"), so the agent adapts instead of crashing.

## 4. Approvals

- An approval card shows the proposed action, the agent's rationale, the evidence links, the expected effect, a rollback plan and a risk level.
- **Approve** or **Deny** on the dashboard (or `make approve ID=…`). Approval tokens are single-use and expire (10 min by default). **On expiry, the answer is deny.**
- An approved action still goes through checks 1 to 5 again at execution time. The world may have changed, and the kill switch always wins.
- Approvals are T2 actions, so a trace containing one is honestly not fully unattended. That's why the **main demo run (scenario S1 or S2) uses only T0 and T1 actions**, which makes it fully unattended in the trace. The escalation scenario is shown separately as "knowing when to stop".

## 5. `policy.yaml` contents (configuration, written at H0 or later)

- Service allowlist, with a per-service maximum tier
- Feature flags with their safe defaults
- Status-page URL allowlist
- Notification channel allowlist
- Budgets (model calls, time, restarts per hour, flushes per incident), and the requests-per-minute limit
- Recurrence window
- Approval expiry
- Risk-raise rules
- Injection-detector thresholds

The policy file is **read-only to the agent**: no tool can write it, and it is mounted read-only into the agent container.
