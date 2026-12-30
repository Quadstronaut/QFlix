---
spec: QFLX-138-cold-start-heal
phase: bugfix
status: approved
baseline: REQUIREMENTS.md@7616cff2
approved: 2026-12-29
body_sha: a42b100fbe45d9505e4834b3072c87627fb3aac5f951f4c1012a2ba88a905149
---
# Cold start: self-heal must not slow it down: bugfix

Ticket: QFLX-138

## Current behaviour

Seen on 2026-12-29 (UTC) when the provider resumed the slot and all services started at once.

- WHEN an app is alive but needs longer than about 100 s to open its port THE SYSTEM restarts it 3 times, pages "could not be started, operator needed" and latches it. Proof: Seerr started 00:25:48, was restarted 00:28:36, 00:28:46 and 00:29:16, paged 00:30:18, and recovered alone by 00:33:55. Cause: `scripts/maint/lib/recovery.py` `_recovery_loop` never asks how old the unit is.
- WHEN Listmonk is still in its start step THE SYSTEM restarts it from cron (`scripts/ops/heartbeat-listmonk.sh`). Proof: cron restart 00:30:01, 14 s after the recovery restart.
- WHEN a Kuma statistics row is stuck THE SYSTEM gets HTTP 404 for every push of one monitor, counts Kuma as healthy and does nothing. The monitor stays DOWN until UTC midnight. Cause: `scripts/maint/lib/pusher.py` `_kuma_reachability` accepts every `http_` result.
- WHEN a member opens the status link in the FAQ THE SYSTEM answers 404. The deployed FAQ is also from 2026-09-15, and no check sees that.
- WHEN `scripts/smoke-test-plex.sh` check B9 runs THE SYSTEM stops every live Plex stream, because `--dry-run` is missing.

## Expected behaviour

### FR-HEAL-01 Strike-gated auto-recovery

- Baseline: changes FR-HEAL-01
- Acceptance:
  - WHILE an app's systemd unit is active or activating, has no automatic restart since its last start, and is younger than `start_grace_s` (default 600 s, per-app override in the manifest) THE SYSTEM SHALL treat a failed probe as still starting and SHALL NOT restart, latch or page the app.
  - WHEN `start_grace_s` has passed and the probe still fails THE SYSTEM SHALL run recovery, even if the process is alive.
  - WHEN recovery waits after its own restart THE SYSTEM SHALL stop that wait at most `start_grace_s` after the restart, whatever the unit age is.
  - IF the unit is failed, inactive or was restarted by systemd since its last start, or its age cannot be read, THEN THE SYSTEM SHALL recover the app without a grace.
  - WHEN the operator runs `manitoba-maint recover <app>` THE SYSTEM SHALL do the first restart at once.
  - WHILE Listmonk is activating THE SYSTEM SHALL NOT restart it from the cron heartbeat.

### FR-HEAL-02 Escalation and rollback

- Baseline: changes FR-HEAL-02
- Acceptance:
  - WHEN recovery is exhausted, each restart having had its full start grace or a crash, and the app recorded a `previous_version` THE SYSTEM SHALL try one automatic downgrade before paging.

### FR-APP-03 Pusher cycle

- Baseline: changes FR-APP-03
- Acceptance:
  - WHEN Kuma has rejected pushes with a statistics-row constraint error for 180 s THE SYSTEM SHALL restart Kuma at most once per 1800 s, never inside the maintenance window.
  - IF Kuma answers a push with any other error (for example an unknown token) THEN THE SYSTEM SHALL NOT restart Kuma.

### FR-MON-02 Kuma monitor set and heartbeats

- Baseline: changes FR-MON-02
- Acceptance:
  - WHEN a canary push is rejected with a daily statistics-row constraint error THE SYSTEM SHALL signal the pusher, and only the pusher SHALL restart Kuma.
  - IF that signal is from before the current UTC day THEN THE SYSTEM SHALL delete it and SHALL NOT restart Kuma.

### FR-DEP-01 Release path

- Baseline: changes FR-DEP-01
- Acceptance:
  - THE SYSTEM SHALL give members a FAQ whose status link opens the live status page.
  - WHEN the deployed FAQ differs from the FAQ on master THE SYSTEM SHALL report it as deploy drift.
  - THE SYSTEM SHALL NOT stop a member stream from a smoke test.

## Must stay unchanged

- WHEN an app process is alive but its port is lost (qBittorrent, 2026-07-08) THE SYSTEM SHALL CONTINUE TO restart it, with a 180 s grace for qBittorrent.
- WHEN an app fails 3 consecutive probes THE SYSTEM SHALL CONTINUE TO start recovery, at most 5 at once, with the 900 s latch.
- WHILE an app is still starting THE SYSTEM SHALL CONTINUE TO push it DOWN to Kuma, so member-facing monitors still page.
- WHEN Kuma is unreachable for 180 s THE SYSTEM SHALL CONTINUE TO restart it at most once per 300 s.

## Not in scope

- Plex start grace (provider container, no unit age).
- Standalone self-pushers that hit the same Kuma error on their own.
- A read-only mode for `scripts/smoke-test.sh`.

## Done when

`bash tests/run.sh -q` exits 0, and the new tests that failed before the fix pass.
