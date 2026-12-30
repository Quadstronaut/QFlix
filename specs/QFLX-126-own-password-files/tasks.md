---
spec: QFLX-126-own-password-files
phase: tasks
status: approved
variant: quick
approved: 2026-12-29
body_sha: 9ced80330556d0f1e5554742c11d1a82b46e4e1903f6825accb631695538a331
---
# Scripts still log in with the old shared password: tasks

- [x] **T1** Own password file first in the scripts that were missed
  - covers: FR-SEC-01
  - files: `scripts/migrate/kuma_channels.py`, `scripts/migrate/15-bootstrap-new.sh`, `scripts/ops/tautulli-gate-watch.sh`, `scripts/configure/43-listmonk-install.sh`, `scripts/configure/90-sabnzbd-usenet-install.sh`, `docs/rotation-runbook.md`, `docs/secrets-convention.md`, `tests/unit/test_own_password_files.py`
  - check: `python -m pytest tests/unit/test_own_password_files.py tests/unit/test_migrate_scripts.py tests/unit/test_migrate_manifest.py -q`
  - needs: none
  - tier: standard
  - type: code

- [ ] **T2** Fold the changed requirement into the baseline; full proof
  - covers: FR-SEC-01
  - files: `REQUIREMENTS.md`
  - check: `bash tests/run.sh -q`
  - needs: T1
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Merge the pull request after CI is green, then deploy outside the Monday window.
