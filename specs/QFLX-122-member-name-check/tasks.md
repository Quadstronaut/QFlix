---
spec: QFLX-122-member-name-check
phase: tasks
status: closed
variant: quick
approved: 2026-12-30
body_sha: b6a5d56a3140675d811580207f6b14b9b6a306cae3b0f30bd27203d25ca536d2
closed: 2026-12-31
---
# The member-name check reads every tracked file: tasks

- [x] **T1** The check reads every file kind and never prints what it found
  - covers: FR-PRIV-02, FR-PRIV-03
  - files: `tests/unit/test_no_pii_in_repo.py`, `tests/unit/test_mcp_app_status.py`, `tests/unit/test_log_privacy.py`, `tests/unit/test_native_sh.py`, `tests/unit/test_native_bazarr_install.py`, `docs/arr-audit-2026-05-09.md`
  - check: `python -m pytest tests/unit/test_no_pii_in_repo.py tests/unit/test_mcp_app_status.py tests/unit/test_log_privacy.py tests/unit/test_native_sh.py tests/unit/test_native_bazarr_install.py -q`
  - needs: none
  - tier: standard
  - type: test

- [x] **T2** Fold the changed requirements into the baseline; full proof
  - covers: FR-PRIV-02, FR-PRIV-03
  - files: `REQUIREMENTS.md`
  - check: `bash tests/run.sh -q`
  - needs: T1
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Approve this specification.
- Merge the pull request after CI is green. There is nothing to deploy.
