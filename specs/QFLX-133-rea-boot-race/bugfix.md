---
spec: QFLX-133-rea-boot-race
phase: bugfix
status: approved
baseline: REQUIREMENTS.md@7616cff2
approved: 2026-12-29
body_sha: ca9f2869852eb8bd4fd96d50c0d7cf03b6eb0bcbe56510074b1d4d9adbbc4d1d
---
# Weekly log audit pages after a PC boot because the tunnel is not up yet: bugfix

Ticket: QFLX-133

## Current behaviour

Seen on 2026-12-16 on the operator's PC, times local.

- WHEN the PC starts and its network route changes shortly after THE SYSTEM leaves a dead SSH tunnel in place for up to 300 s, because the watchdog's first check comes 300 s after the start. Proof: ssh started 17:32:49, the route changed 17:33:39, the first check and restart came 17:37:52.
- WHEN the weekly log audit runs as a catch-up after a boot THE SYSTEM waits 120 s for the tunnel, writes `tunnel_timeout` and pages, because a catch-up counts as the final attempt of the week. Proof: start 17:35:16, page 17:37:21, 31 s before the watchdog repaired the tunnel.
- WHEN ssh ends THE SYSTEM keeps no reason, because its error output is not stored.

## Expected behaviour

### FR-WS-02 Weekly log audit on the workstation

- Baseline: changes FR-WS-02
- Acceptance:
  - WHILE the PC has been up for less than 15 minutes THE SYSTEM SHALL keep waiting for the tunnel and SHALL NOT record or page `tunnel_timeout`.
  - WHEN the PC has been up for 15 minutes or more THE SYSTEM SHALL wait 120 s for the tunnel, as before.
  - IF the uptime cannot be read THEN THE SYSTEM SHALL wait 120 s, as before.

### FR-WS-03 Workstation tunnel watchdog

- Baseline: new
- Acceptance:
  - WHILE the tunnel watchdog has run for less than 10 minutes THE SYSTEM SHALL check the tunnel every 30 s, and after that every 300 s.
  - WHEN a check finds the tunnel down and its ssh process is older than 45 s, or has ended, THE SYSTEM SHALL restart it.
  - THE SYSTEM SHALL give up a connection attempt after 15 s.
  - THE SYSTEM SHALL keep the error output of ssh in a local log of at most 1 MB, with the time of each start.

## Must stay unchanged

- WHEN the tunnel stays down for the whole wait on the final attempt THE SYSTEM SHALL CONTINUE TO page `tunnel_timeout` once.
- WHEN an earlier Monday attempt fails THE SYSTEM SHALL CONTINUE TO defer the page to the next hourly retry.
- WHEN the watchdog ends THE SYSTEM SHALL CONTINUE TO stop its ssh process and only processes of this tunnel.
- THE SYSTEM SHALL CONTINUE TO keep the real host name out of every tracked file.

## Not in scope

- Moving the audit or the tunnel to another machine, and switching the disabled tasks on again (operator decision of 2026-12-16).
- The list of forwarded ports.
- The rea-liveness canary on the box and its mute.

## Done when

`bash tests/run.sh -q` exits 0, and the new cases in `tests/local-llm/test-tunnel-lib.ps1` and `tests/local-llm/test-qflix-rea.ps1`, which fail before the fix, pass.
