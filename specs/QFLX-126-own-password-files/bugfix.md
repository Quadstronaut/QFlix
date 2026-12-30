---
spec: QFLX-126-own-password-files
phase: bugfix
status: approved
baseline: REQUIREMENTS.md@7616cff2
approved: 2026-12-29
body_sha: 32839192be706f744ffcab4ae74743740a0959e66432aa6f4e3a06f696b8a88a
---
# Scripts still log in with the old shared password: bugfix

Ticket: QFLX-126

## Current behaviour

qBittorrent, Uptime Kuma and SABnzbd got their own passwords on 2026-12-10, the web server on 2026-12-30.

- WHEN the migration mutes or checks the Kuma channels (`scripts/migrate/kuma_channels.py`) THE SYSTEM tries only the shared passwords, so the login fails with `login-failed`.
- WHEN the Tautulli gate watcher clears the status page incident THE SYSTEM logs in to Kuma with the web server password, so it fails.
- WHEN a new box is prepared (`scripts/migrate/15-bootstrap-new.sh`) THE SYSTEM does not copy the four new password files, so the new box starts with wrong passwords.
- WHEN Listmonk or SABnzbd is installed again THE SYSTEM sets the web server password as the admin password, not the password the operator has on record.

## Expected behaviour

### FR-SEC-01 Secrets

- Baseline: changes FR-SEC-01
- Acceptance:
  - WHERE a service has a password file of its own THE SYSTEM SHALL use that file first in every script that logs in to or installs the service, and the shared password only when the file is missing or empty.
  - WHEN a new box is prepared THE SYSTEM SHALL copy the password file of every service that has one, and SHALL go on without an error when an optional file is missing.

## Must stay unchanged

- WHEN no file of its own exists for a service THE SYSTEM SHALL CONTINUE TO use the shared password as before.
- WHEN a required secret is missing on this PC THE SYSTEM SHALL CONTINUE TO treat it as it does today.
- THE SYSTEM SHALL CONTINUE TO keep every password out of its output.

## Not in scope

- Changing any password. The web server password was changed by hand under the runbook.
- One-time scripts under `scripts/ops/decommission-*`.

## Done when

`bash tests/run.sh -q` exits 0, and `tests/unit/test_own_password_files.py`, which fails before the fix, passes.
