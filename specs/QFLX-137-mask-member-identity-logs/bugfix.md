---
spec: QFLX-137-mask-member-identity-logs
phase: bugfix
status: approved
baseline: REQUIREMENTS.md@7616cff2
approved: 2026-12-30
body_sha: 532d01b2213810e65585bf5b0bbd70ae14eaf10f690a78b42ee66ba83959b854
---
# Mask member identity in collected logs: bugfix

Ticket: QFLX-137

## Current behaviour

- WHEN an app writes a member's name, email or internet address into its log THE SYSTEM copies that line unchanged into the central log store and keeps it 90 days.
- WHEN a workstation tool asks for an app's log THE SYSTEM returns those lines unchanged.
- WHEN the review agent on the operator's PC collects its evidence THE SYSTEM includes Plex, nginx and Listmonk log lines unchanged.

Root cause: `scripts/mcp/logs.py` (`parse_line`) passes the message text through untouched, and the review agent reads some log files without it. Nothing on either path knows what a member identity is.

Measured on the live box, 2026-12-25, as counts only:

| Where | Lines searched | Member name or email | Public internet address |
| --- | --- | --- | --- |
| Log store, Seerr | 264,238 (60 days) | 0 | 0 |
| Log store, Tautulli | 5,475 (45 days) | 0 | 0 |
| Log store, Plex | 15,975 (45 days) | 0 | 6, all from the operator's own session |
| Tautulli's own log file | 26,231 | 1 | not counted |

So today this is a missing guard, not a leak in the store. The Tautulli line shows that the apps do write names, and one more verbose log level would be enough to fill the store with them.

How to see it: pass a line with an invented name, email and public address through `parse_line`. All three come back.

## Expected behaviour

### FR-LOG-03 Member identity is masked in collected logs

- Baseline: changes FR-PRIV-01
- Acceptance:
  - WHEN a collected log line contains an email address THE SYSTEM SHALL replace it with `<email>`.
  - WHEN it contains a public internet address, version 4 or 6, THE SYSTEM SHALL replace it with `<ip>`.
  - WHEN it contains the name of a member known to Seerr or Tautulli, in any letter case and as a whole word, THE SYSTEM SHALL replace it with `<member>`.
  - WHERE a member's name is shorter than 5 characters THE SYSTEM SHALL replace it only next to a word that marks a user, such as `user`, `username` or `friendly_name`, so that ordinary words survive.
  - THE SYSTEM SHALL apply this before a line is stored, returned by a workstation tool, or handed to the review agent.

### FR-LOG-04 No member list, no member-facing logs

- Baseline: new
- Acceptance:
  - IF the member list cannot be read THEN THE SYSTEM SHALL hold back the logs of Seerr, Tautulli, Plex, Listmonk and nginx, and report an error that names the cause without naming a member.
  - WHEN the list can be read again THE SYSTEM SHALL collect the held-back lines, so that none is lost.
  - WHILE the list cannot be read THE SYSTEM SHALL keep collecting every other app, with emails and public addresses masked.

## Must stay unchanged

- WHEN a line holds no identity THE SYSTEM SHALL CONTINUE TO return the same time, level, text and source as before.
- WHEN a line holds a loopback or private address, or a version number such as `2.3.1.4`, THE SYSTEM SHALL CONTINUE TO show it.
- WHEN a line names the operator's own account THE SYSTEM SHALL CONTINUE TO show it, because the same word is in every file path.
- WHEN a masked line is sent again after a failed store THE SYSTEM SHALL CONTINUE TO recognize it as already stored.
- WHILE the member list is readable THE SYSTEM SHALL CONTINUE TO collect every app every 5 minutes, one stored line per log line.

## Not in scope

- The apps' own log files on the box. Only the operator can read them, and QFlix does not write them.
- Movie and series titles in logs. Without a member beside them they are content, which FR-PRIV-01 allows.
- Lines already stored. None names a member. The six Plex lines hold the operator's own address and expire within 90 days.

## Done when

`bash tests/run.sh -q` exits 0, and `tests/unit/test_log_privacy.py`, which fails before the fix, passes.
