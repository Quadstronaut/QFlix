---
spec: QFLX-135-asbuilt-baseline
phase: design
status: approved
approved: 2026-12-21
body_sha: 20fd037417725360d3768a3a1d14650002974db72ab5c6f8f420f19ddaeba2b3
---
# QFlix as-built baseline: design

## Approach

Documentation only. Write the root `SPECIFICATION.md` as the as-built baseline: every requirement in `requirements.md`, grouped by area, with the same IDs and wording, plus a short header saying what was measured and when. No code, config or box change. Each requirement maps to the code that already satisfies it (map below), so a later spec can cite `Baseline: changes FR-...`.

## Components

| File | Change |
| --- | --- |
| `SPECIFICATION.md` | new: the as-built baseline (areas APP, HEAL, PAR, WIN, MON, PAGE, AUD, LIB, ENT, MEM, DASH, PRIV, SEC, DEP) |
| `specs/QFLX-135-asbuilt-baseline/` | requirements, design and tasks for this spec |

## Data and interfaces

None. The requirement ID scheme is `FR-<AREA>-NN`; later specs continue the numbering per area.

## Error handling

Not applicable to a document. The risk is a wrong statement, handled under Risks.

## Test strategy

- A check that every `### FR-` heading in `requirements.md` appears in `SPECIFICATION.md`.
- The release-bar proof `bash tests/run.sh -q` (unchanged code, so it proves nothing regressed by accident).
- Numbers were spot-checked against the code on 2026-12-21 (canary timeout 600 s, strikes 3, recovery cap 5, re-arm 900 s, escalation cooldown 24 h, Kuma heal 180/300 s, fleet storm 8, entitlement 34% / 10 mutations, Listmonk 48 h / 12 removals, torrent janitor 2.0 / 30 d / 20 / 95%, reaper 45 d / 50 / 30%, unstick 6 h / 4 h / 10 / 5, regrab 3 in 24 h, fallback 5/10/15 d and TV 30 d with 14..112 d re-arm, dash caches 30 s / 4 s and 3 per hour, newsletter Mon 08:00 America/Phoenix, live audit 4 a day).

## Rollout and rollback

Merge to master by pull request. Nothing is deployed: `SPECIFICATION.md` is not shipped to the box. Rollback is reverting the commit.

## Risks

- A statement that is wrong or goes stale: each requirement names its code in the map, and the docs-vs-code pass on 2026-12-21 (PR #178) fixed every disagreement found before this was written.
- Member data or a real hostname in the spec: the file uses environment-variable and file names only, and `tests/unit/test_no_pii_in_repo.py` scans it like every tracked file.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-APP-01 | `manifest/apps.yaml`, `scripts/maint/lib/manifest.py` |
| FR-APP-02 | `scripts/maint/lib/health.py` (`probe`, `require_unit_active`) |
| FR-APP-03 | `scripts/maint/lib/pusher.py` (cycle, stall breaker, Kuma self-heal) |
| FR-HEAL-01 | `scripts/maint/lib/pusher.py` (strikes), `scripts/maint/lib/recovery.py` (`trigger_async`, `run`) |
| FR-HEAL-02 | `scripts/maint/lib/recovery.py` (auto-downgrade, crash-loop, older-build, wedged, page_once) |
| FR-PAR-01 | `scripts/maint/lib/runtime_parity.py` |
| FR-PAR-02 | `scripts/maint/lib/dormant_stop.py`, `scripts/lib/appctl` (`stop-dormant`, dormant refusal) |
| FR-WIN-01 | `scripts/maint/lib/window.py`, `scripts/maint/lib/hostpolicy_ultra.py`, `scripts/maint/lib/listmonk.py`, audit class C-11 |
| FR-MON-01 | `manifest/apps.yaml` `canaries:`, `scripts/maint/lib/cli.py` (canary push), `scripts/canaries/` |
| FR-MON-02 | `scripts/maint/bootstrap-kuma-monitors.py`, `scripts/maint/lib/kuma.py`, `manifest/jobs.yaml`, audit class C-01 |
| FR-MON-03 | `scripts/canaries/tdarr-transcode-stall.sh` |
| FR-PAGE-01 | `manifest/apps.yaml` `paging:`, `scripts/maint/lib/paging.py`, `scripts/maint/lib/notify.py`, `scripts/maint/bootstrap-kuma-monitors.py` |
| FR-PAGE-02 | `scripts/maint/lib/fleet.py`, `scripts/maint/lib/pusher.py` |
| FR-AUD-01 | `scripts/maint/qflix-audit.py`, `scripts/maint/lib/audit/`, `manifest/defect-classes.yaml` |
| FR-AUD-02 | `scripts/maint/qflix-audit-live.py` |
| FR-AUD-03 | `scripts/canaries/deploy-drift.sh`, `scripts/maint/lib/deploy_parity.py` |
| FR-AUD-04 | `scripts/canaries/rea-liveness.sh` |
| FR-LIB-01 | `scripts/maint/qflix-reaper.py` |
| FR-LIB-02 | `scripts/canaries/quota.sh` |
| FR-LIB-03 | `scripts/maint/qflix-torrent-janitor.py` |
| FR-LIB-04 | `scripts/maint/audio-disposition-janitor.py`, `scripts/maint/unknown-codec-stream-janitor.py`, `scripts/maint/qflix-poster-janitor.py`, `scripts/maint/qflix-anime-janitor.py` |
| FR-LIB-05 | `scripts/maint/arr-housekeeping.py` (`--unstick`) |
| FR-LIB-06 | `scripts/mcp/missing.py`, `scripts/mcp/quality_fallback.py`, `scripts/mcp/specials_policy.py` |
| FR-LIB-07 | `scripts/configure/50b-tdarr-config.py`, `scripts/configure/tdarr-flows/qflix-direct-play-fix.json` |
| FR-ENT-01 | `scripts/maint/qflix-entitlement.py`, `scripts/maint/lib/entitlement.py`, `scripts/maint/lib/plexshare.py`, `scripts/maint/lib/seerrusers.py` |
| FR-ENT-02 | `scripts/maint/qflix-entitlement.py`, `scripts/maint/lib/members.py` (`gate_is_armed`) |
| FR-MEM-01 | `scripts/ops/listmonk-sync.py`, `scripts/maint/lib/mail_members.py` |
| FR-MEM-02 | `scripts/qflix-newsletter/`, `scripts/maint/systemd/qflix-newsletter.timer` |
| FR-DASH-01 | `apps/qflix-dash/src/lib/server/` (`status.ts`, `usage.ts`, `ratelimit.ts`) |
| FR-PRIV-01 | `tests/unit/test_no_pii_in_repo.py`, `tests/unit/test_pii_repr_sweep.py`, `tests/unit/test_mcp_dispatch.py` |
| FR-SEC-01 | `scripts/lib/secrets.sh`, `scripts/maint/lib/secrets.py`, `scripts/maint/qflix-audit-live.py` (L-04) |
| FR-DEP-01 | GitHub branch protection (per `CLAUDE.md`), `scripts/configure/240-maintenance-install.sh` (install smoke) |

## Decisions needed

None.
