---
spec: QFLX-133-rea-boot-race
phase: tasks
status: approved
variant: quick
approved: 2026-12-29
body_sha: a75fe61e77d360d35225dcd2e668d9267719708cb01332485313cd23a6775ad4
---
# Weekly log audit pages after a PC boot because the tunnel is not up yet: tasks

Each task is one agent run: under 10 files, one check command. Tasks with no `needs` between them run in parallel.

- [ ] **T1** Tracked watchdog library with tests, run by CI
  - covers: FR-WS-03
  - files: `scripts/local/tunnel-lib.ps1`, `tests/local-llm/test-tunnel-lib.ps1`, `.github/workflows/tests.yml`
  - check: `pwsh -NoProfile -File tests/local-llm/test-tunnel-lib.ps1 && powershell.exe -NoProfile -ExecutionPolicy Bypass -File tests/local-llm/test-tunnel-lib.ps1 && python -m pytest tests/unit/audit/test_c10_test_in_ci.py -q`
  - needs: none
  - tier: standard
  - type: code

- [ ] **T2** The audit waits longer for the tunnel after a boot
  - covers: FR-WS-02
  - files: `scripts/local-llm/qflix-rea.ps1`, `tests/local-llm/test-qflix-rea.ps1`
  - check: `pwsh -NoProfile -File tests/local-llm/test-qflix-rea.ps1`
  - needs: none
  - tier: standard
  - type: code

- [ ] **T3** Fold the changed requirements into the baseline; full proof
  - covers: FR-WS-02, FR-WS-03
  - files: `REQUIREMENTS.md`
  - check: `bash tests/run.sh -q`
  - needs: T1, T2
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Merge the pull request after CI is green.
- Change the untracked launcher to call the library and restart its task.
- Live proof: a cold boot with a pending catch-up run gives no `tunnel_timeout` line. The audit task is switched off since 2026-12-16, so this waits until it is switched on again.
