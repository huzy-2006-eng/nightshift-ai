# Runbook: releases

- Releases are deployed by deploy-bot. Each has a PR and a CI build.
- Rollbacks change what customers run: a human approves every rollback.
- If a release is suspected, collect the evidence (when errors started vs. deploy time, error messages) and request the rollback with that evidence.
