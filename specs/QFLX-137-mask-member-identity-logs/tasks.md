---
spec: QFLX-137-mask-member-identity-logs
phase: tasks
status: approved
variant: quick
approved: 2026-12-29
body_sha: 7bf64dfd712f4e31582018bc7dc5e9cb88ba5209e6a350d56dd38737d67b73ce
---
# Mask member identity in collected logs: tasks

Each task is one agent run: under 10 files, one check command. Tasks with no `needs` between them run in parallel.

- [x] **T1** Masking module with member list, rules and filter command
  - covers: FR-LOG-03, FR-LOG-04
  - files: `scripts/mcp/log_privacy.py`, `tests/unit/test_log_privacy.py`
  - check: `python -m pytest tests/unit/test_log_privacy.py -q`
  - needs: none
  - tier: standard
  - type: code

- [x] **T2** Mask in the log reader, hold back in the collector, ship the new file
  - covers: FR-LOG-03, FR-LOG-04
  - files: `scripts/mcp/logs.py`, `scripts/maint/qflix-vlogs-ingest.py`, `scripts/configure/240-maintenance-install.sh`, `scripts/configure/80-vlogs-install.sh`, `tests/unit/test_mcp_logs.py`, `tests/unit/test_qflix_vlogs_ingest.py`, `tests/unit/test_vlogs_ingester_deps_staged.py`
  - check: `python -m pytest tests/unit/test_mcp_logs.py tests/unit/test_log_zones.py tests/unit/test_qflix_vlogs_ingest.py tests/unit/test_vlogs_ingester_deps_staged.py -q`
  - needs: T1
  - tier: standard
  - type: code

- [x] **T3** Review agent evidence goes through the filter
  - covers: FR-LOG-03
  - files: `scripts/local-llm/qflix-rea.ps1`, `tests/unit/test_log_privacy.py`
  - check: `python -m pytest tests/unit/test_log_privacy.py -q`
  - needs: T1
  - tier: standard
  - type: code

- [ ] **T4** Fold the changed requirements into the baseline; full proof
  - covers: FR-LOG-03, FR-LOG-04
  - files: `REQUIREMENTS.md`
  - check: `bash tests/run.sh -q`
  - needs: T2, T3
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Approve this specification.
- Merge the pull request after CI is green.
- Approve the deploy to the box, outside the Monday window. Then the live count is repeated and written on QFLX-137.
