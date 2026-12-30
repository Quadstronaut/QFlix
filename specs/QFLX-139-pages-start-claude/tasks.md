---
spec: QFLX-139-pages-start-claude
phase: tasks
status: approved
variant: quick
approved: 2026-12-30
body_sha: 17a7bfad32b856a495a7621feb70398a2a63247b7c5bfb45be6c0cf4c6d39ec4
---
# Alerts that page also start Claude: tasks

Each task is one agent run: under 10 files, one check command. Tasks with no `needs` between them run in parallel. Start only after QFLX-138 is merged into this branch.

- [ ] **T1** Page queue, limits and the Claude line on pages
  - covers: FR-FIX-01, FR-FIX-04, FR-PAGE-01
  - files: `scripts/maint/lib/fix_jobs.py`, `scripts/maint/lib/notify.py`, `scripts/maint/lib/manifest.py`, `manifest/apps.yaml`, `tests/unit/test_fix_jobs.py`, `tests/unit/test_notify*.py`
  - check: `python -m pytest tests/unit -q -k "fix_jobs or notify or manifest or paging"`
  - needs: none
  - tier: standard
  - type: code

- [x] **T2** The program with the fixed list of actions
  - covers: FR-FIX-03
  - files: `scripts/maint/fixer_tools.py`, `tests/unit/test_fixer_tools.py`
  - check: `python -m pytest tests/unit/test_fixer_tools.py tests/unit/test_mcp_dispatch.py -q`
  - needs: none
  - tier: hard
  - type: code

- [x] **T3** The fixer cycle: post, run Claude, verify, post
  - covers: FR-FIX-01, FR-FIX-02, FR-FIX-03, FR-FIX-05
  - files: `scripts/maint/page-fixer.py`, `tests/unit/test_page_fixer.py`
  - check: `python -m pytest tests/unit/test_page_fixer.py tests/unit/test_fix_jobs.py tests/unit/test_fixer_tools.py -q`
  - needs: T1, T2
  - tier: hard
  - type: code

- [x] **T4** Timer, monitor, installer and the line on Kuma's channel
  - covers: FR-FIX-04, FR-FIX-05, FR-PAGE-01
  - files: `scripts/maint/systemd/manitoba-maint-page-fixer.*`, `scripts/configure/350-claude-fixer-install.sh`, `scripts/configure/240-maintenance-install.sh`, `scripts/maint/lib/kuma.py`, `scripts/maint/bootstrap-kuma-monitors.py`, `manifest/jobs.yaml`, `versions.env`, `tests/unit/test_fixer_wiring.py`, `tests/unit/test_kuma.py`
  - check: `python -m pytest tests/unit -q -k "wiring or bootstrap or kuma or audit or installer"`
  - needs: T3
  - tier: standard
  - type: config

- [ ] **T5** Fold the requirements into the baseline; docs; full proof
  - covers: FR-FIX-01, FR-FIX-02, FR-FIX-03, FR-FIX-04, FR-FIX-05, FR-PAGE-01
  - files: `REQUIREMENTS.md`, `SPECIFICATION.md`, `README.md`, `inventory.md`, `scripts/data/qflix-faq.html`
  - check: `bash tests/run.sh -q`
  - needs: T4
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Create the API key in a Console workspace of its own with a monthly limit of 100 dollars, and store it on the box as `claude-fixer.key`.
- Merge the pull request after green CI.
- Deploy outside the Monday window, send one test page, then remove the off switch.
