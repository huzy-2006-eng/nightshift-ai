# Runbook: shopfront

Owner: shop team. Pages: high error rate, health failing, high latency.

1. Check what changed in the last 2 hours (releases, flags, config). Most incidents follow a change.
2. A feature flag turned on shortly before errors started: turn it back off. The flag owner investigates in working hours.
3. Errors decoding cached data: the cache can be flushed safely; shopfront rebuilds it from the database.
4. Cache connection refused: check the redis container. If it is stopped, restarting it is safe.
5. Memory climbing after a release: a restart buys time but does not fix a leak. Ask the release owner about a rollback.
6. Never touch the orders database without a human. Never delete data.
