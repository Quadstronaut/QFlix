---
spec: QFLX-138-cold-start-heal
phase: tasks
status: approved
variant: quick
approved: 2026-12-30
body_sha: 9ade8d1d36c7cd378b350dfa4d69d5b879672149e5bdd1a2c0444a1e07f19e6e
---
# Cold start: self-heal must not slow it down: tasks

Each task is one agent run: under 10 files, one check command. Tasks with no `needs` between them run in parallel.

- [x] **T1** Start grace in recovery, and the Listmonk heartbeat guard
  - covers: FR-HEAL-01, FR-HEAL-02
  - files: `scripts/maint/lib/lifecycle.py`, `scripts/maint/lib/recovery.py`, `manifest/apps.yaml`, `scripts/ops/heartbeat-listmonk.sh`, `tests/unit/test_recovery_slow_start.py`
  - check: `python -m pytest tests/unit/test_recovery_slow_start.py tests/unit/test_recovery.py -q`
  - needs: none
  - tier: standard
  - type: code

- [x] **T2** Kuma heal sees a stuck statistics row
  - covers: FR-APP-03, FR-MON-02
  - files: `scripts/maint/lib/pusher.py`, `scripts/maint/lib/kuma.py`, `scripts/maint/lib/cli.py`, `tests/unit/test_pusher_kuma_self_heal.py`, `tests/unit/test_canary.py`
  - check: `python -m pytest tests/unit/test_pusher_kuma_self_heal.py tests/unit/test_canary.py -q`
  - needs: none
  - tier: standard
  - type: code

- [x] **T3** FAQ status link, FAQ drift check, safe smoke test
  - covers: FR-DEP-01
  - files: `scripts/data/qflix-faq.html`, `README.md`, `docs/internal-app-tunnels.md`, `scripts/canaries/deploy-drift.sh`, `scripts/smoke-test-plex.sh`, `tests/unit/test_member_links_and_smoke.py`
  - check: `python -m pytest tests/unit/test_member_links_and_smoke.py -q`
  - needs: none
  - tier: standard
  - type: code

- [ ] **T4** Fold the changed requirements into the baseline; full proof
  - covers: FR-HEAL-01, FR-HEAL-02, FR-APP-03, FR-MON-02, FR-DEP-01
  - files: `REQUIREMENTS.md`
  - check: `bash tests/run.sh -q`
  - needs: T1, T2, T3, T5
  - tier: standard
  - type: docs

- [x] **T5** Random failures found in the full proof: no `printf | grep -q` under pipefail, no overlapping patches in threads
  - covers: FR-HEAL-01
  - files: `scripts/lib/cron.sh`, `scripts/canaries/cron-liveness.sh`, `scripts/canaries/deploy-drift.sh`, `scripts/configure/91-nginx-root-to-dash.sh`, `scripts/configure/92-sabnzbd-vhost.sh`, `scripts/configure/308-native-sabnzbd-install.sh`, `scripts/configure/309-native-tautulli-install.sh`, `scripts/configure/312-native-postgres-install.sh`, `tests/unit/test_recovery.py`
  - check: `python -m pytest tests/unit/test_recovery.py tests/unit/test_sabnzbd_vhost.py tests/unit/test_native_tautulli_install.py -q`
  - needs: T1
  - tier: standard
  - type: code

## Operator steps (not run by agents)

- Merge the pull request after green CI.
- Deploy to the box outside the Monday window, then run the FAQ step of `scripts/configure/60-www-images.sh`.
