---
spec: QFLX-135-asbuilt-baseline
phase: tasks
status: closed
variant: quick
approved: 2026-12-21
body_sha: a7cf7d5f28f4ddef1b14645adf278eddad8131ecc393f67aa50aabcac3879323
closed: 2026-12-21
---
# QFlix as-built baseline: tasks

Each task is one agent run: under 10 files, one check command. Tasks with no `needs` between them run in parallel.

- [x] **T1** Fold the as-built requirements into the root baseline; full proof
  - covers: FR-APP-01, FR-APP-02, FR-APP-03, FR-HEAL-01, FR-HEAL-02, FR-PAR-01, FR-PAR-02, FR-WIN-01, FR-MON-01, FR-MON-02, FR-MON-03, FR-PAGE-01, FR-PAGE-02, FR-AUD-01, FR-AUD-02, FR-AUD-03, FR-AUD-04, FR-LIB-01, FR-LIB-02, FR-LIB-03, FR-LIB-04, FR-LIB-05, FR-LIB-06, FR-LIB-07, FR-ENT-01, FR-ENT-02, FR-MEM-01, FR-MEM-02, FR-DASH-01, FR-PRIV-01, FR-SEC-01, FR-DEP-01
  - files: `SPECIFICATION.md`
  - check: `bash tests/run.sh -q`
  - needs: none
  - tier: standard
  - type: docs

## Operator steps (not run by agents)

- Merge the spec's pull request to master after CI is green. Nothing to deploy: `SPECIFICATION.md` is not shipped to the box.
