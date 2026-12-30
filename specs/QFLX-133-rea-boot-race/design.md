---
spec: QFLX-133-rea-boot-race
phase: design
status: approved
approved: 2026-12-29
body_sha: 2160b563ce18e6312dacbacbf854e9c0c02d36ecdfd8cac9a125755ede224bbb
---
# Weekly log audit pages after a PC boot because the tunnel is not up yet: design

## Approach

The watchdog script is not tracked, because it holds the real host name, so no test covers it. Its logic moves into a small tracked library with no host in it. The untracked launcher keeps only the host and the port list and calls the library. The audit asks how long the PC has been up and waits longer after a boot.

## Components

| File | Change |
| --- | --- |
| `scripts/local/tunnel-lib.ps1` | New. All watchdog logic; no host name, no port list |
| `scripts/local-llm/qflix-rea.ps1` | `Get-TunnelWaitSec` gives the wait; the tunnel step of `Invoke-Main` uses it |
| `tests/local-llm/test-tunnel-lib.ps1` | New |
| `tests/local-llm/test-qflix-rea.ps1` | New cases for the wait |
| `.github/workflows/tests.yml` | The `pwsh` job runs the new test file |

## Data and interfaces

- The library runs on Windows PowerShell 5.1 (the scheduled task) and PowerShell 7 (CI, Linux). ASCII only. Dot-sourcing it does nothing but define functions.
- `Get-TunnelCheckInterval -RunningSec <n>`: 30 below 600, else 300.
- `Test-TunnelRestartDue -PortOpen <bool> -ProcessExited <bool> -ProcessAgeSec <n>`: true when the process has ended, or the port is closed and the age is above 45.
- `Get-TunnelSshArgs -SshHost <s> -Forwards <string[]>`: today's options (`-N`, `ExitOnForwardFailure=no`, `ServerAliveInterval=30`, `ServerAliveCountMax=3`, `StrictHostKeyChecking=accept-new`, `BatchMode=yes`) plus `ConnectTimeout=15`.
- `Add-TunnelLog -Path <s> -Text <s> -MaxBytes 1048576`: appends with a time stamp and drops the oldest half when the file is too large.
- `Invoke-TunnelWatch -SshHost -Forwards -ProbePort -LogDir`: the endless loop with stop and clean-up in `finally`. Start-Process empties its error file at each start, so the old content goes to the log before a restart. Default `LogDir`: `%LOCALAPPDATA%\QFlix\tunnel`.
- `Get-TunnelWaitSec -UptimeSec <n or null>`: null or 900 and more gives 120; below 900 gives the larger of 120 and 900 minus the uptime. Uptime comes from the last boot time in `Win32_OperatingSystem`; any error gives null.

## Error handling

- The log cannot be written: go on without it. The tunnel matters more.
- The uptime is negative or unreadable: 120 s, as today.
- The box is down for a long time: at most one new ssh per check, so one per 30 s in the first 10 minutes and one per 300 s after that.

## Test strategy

- `tests/local-llm/test-tunnel-lib.ps1`: every pure function at its limits; the log cap; the library text holds no host name; the loop with a fake start and probe restarts a tunnel that dies 50 s after its start within 90 s.
- `tests/local-llm/test-qflix-rea.ps1`: the wait for 0, 100, 899, 900 seconds and for null; `Invoke-Main` passes the value on.

## Rollout and rollback

After the merge the operator's untracked launcher `scripts/manitoba-tunnel.ps1` is changed by hand to call the library, and its task is restarted. Undo: put the old launcher back from the hourly backup and revert the merge. The box is not touched.

## Risks

- The audit starts up to 13 minutes later after a boot: harmless, it runs once a week.
- A cold boot with a pending catch-up run cannot be tried without restarting the PC: the loop test stands in for it, and the live proof stays an operator step.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-WS-02 | `scripts/local-llm/qflix-rea.ps1` (`Get-TunnelWaitSec`, `Invoke-Main`) |
| FR-WS-03 | `scripts/local/tunnel-lib.ps1` |

## Decisions needed

None.
