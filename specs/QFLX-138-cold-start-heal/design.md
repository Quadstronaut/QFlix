---
spec: QFLX-138-cold-start-heal
phase: design
status: approved
approved: 2026-12-29
body_sha: 40ae17d99029ea3a5351fcbf5a6f36cd90c684517669133c55643b4845e3f1a6
---
# Cold start: self-heal must not slow it down: design

## Approach

Ask systemd how old a unit is before restarting it. Young, alive and never auto-restarted means "still starting": wait. Teach the existing Kuma heal to see a stuck statistics row. Repair the FAQ link, its drift check and the smoke test. A prototype of the first two parts was run: 5 of 13 new tests fail on master, 13 of 13 pass with the change.

## Components

| File | Change |
| --- | --- |
| `scripts/maint/lib/lifecycle.py` | new `start_age_s(app)`: unit age from `InactiveExitTimestampMonotonic`; None when not active/activating, `NRestarts` is not 0, not systemd class, or unreadable |
| `scripts/maint/lib/recovery.py` | `_still_starting(app)`; `trigger_async` worker returns early for a starting app; `_recovery_loop` re-probes every 15 s while starting, with a hard deadline |
| `manifest/apps.yaml` | defaults `start_grace_s: 600`; qbittorrent `start_grace_s: 180` |
| `scripts/ops/heartbeat-listmonk.sh` | exit when the unit is activating |
| `scripts/maint/lib/pusher.py` | remember tokens whose latest push hit `constraint failed: stat_`; count that as not healthy; 1800 s cooldown for this case |
| `scripts/maint/lib/kuma.py`, `scripts/maint/lib/cli.py` | canary push writes marker `kuma-stats-wedge` in the state directory on a `stat_daily` collision |
| `scripts/data/qflix-faq.html`, `README.md`, `docs/internal-app-tunnels.md` | correct status page link |
| `scripts/canaries/deploy-drift.sh` | compare the deployed FAQ with master, after host substitution |
| `scripts/smoke-test-plex.sh` | B9 gets `--dry-run` |

## Data and interfaces

- Manifest key `start_grace_s` (seconds; 0 switches the grace off).
- Environment `MANITOBA_KUMA_WEDGE_COOLDOWN` (default 1800).
- Marker file `kuma-stats-wedge` in the maint state directory. The pusher deletes it when it restarts Kuma, or when it is from an earlier UTC day.

## Error handling

- Unit age unreadable: behave as today (restart).
- Kuma error text changes in an upgrade: behave as today (no heal).
- Tokens and response bodies are never logged.

## Test strategy

- `tests/unit/test_recovery_slow_start.py`: starting unit left alone; activating counts as starting; loop does not restart a unit it just started; outside restarter still ends in `failed`; old, crashed and failed units recovered at once.
- `tests/unit/test_pusher_kuma_self_heal.py`, `tests/unit/test_canary.py`: stuck row restarts Kuma once per 1800 s; plain 404 never does; stale marker ignored.
- `tests/unit/test_member_links_and_smoke.py`: FAQ link; every `kill_stream` call in a smoke test has `--dry-run`; Listmonk guard; FAQ drift reported.

## Rollout and rollback

Merge after green CI, deploy outside Monday 11:00 to 15:00 UTC, run the FAQ step. Undo: revert the merge and deploy again, or set `start_grace_s: 0` and `MANITOBA_KUMA_HEAL_AFTER=0`.

## Risks

- An app that is alive but never opens its port gets its first restart after 10 min, not 3, and the recovery page after about 40 min, not 5. Its Kuma monitor still goes DOWN at once, and member-facing monitors still page.
- A waiting recovery holds one of 5 slots for up to 30 min: contained by the hard deadline.
- A Kuma restart blinds all monitors for about 25 s: contained by the 180 s threshold and the 1800 s cooldown.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-HEAL-01 | `scripts/maint/lib/lifecycle.py`, `scripts/maint/lib/recovery.py`, `scripts/ops/heartbeat-listmonk.sh` |
| FR-HEAL-02 | `scripts/maint/lib/recovery.py` |
| FR-APP-03 | `scripts/maint/lib/pusher.py` |
| FR-MON-02 | `scripts/maint/lib/cli.py`, `scripts/maint/lib/kuma.py` |
| FR-DEP-01 | `scripts/data/qflix-faq.html`, `scripts/canaries/deploy-drift.sh`, `scripts/smoke-test-plex.sh` |

## Decisions needed

None.
