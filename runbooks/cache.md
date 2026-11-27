# Runbook: cache (redis)

Redis holds cache data only (product listings). Losing it costs a few slow requests, nothing more.
- Corrupt entries: flush the cache.
- Container stopped or unresponsive: restart it.
- Config points at a wrong cache host: restore the last known-good config snapshot.
