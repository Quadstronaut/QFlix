---
spec: QFLX-126-own-password-files
phase: design
status: approved
approved: 2026-12-29
body_sha: 0172477b9e8ba81267dd68ae763e7500d4bd88105da234a713609c56e6ea6353
---
# Scripts still log in with the old shared password: design

## Approach

Give the scripts that were missed the same order the other Kuma scripts already have: own file first, then the shared one.

## Components

| File | Change |
| --- | --- |
| `scripts/migrate/kuma_channels.py` | tries `uptimekuma.password` first; skips a missing or empty file |
| `scripts/ops/tautulli-gate-watch.sh` | reads `uptimekuma.password`, else `htpasswd.password` |
| `scripts/configure/43-listmonk-install.sh` | reads `listmonk.admin_password`, else `htpasswd.password` |
| `scripts/configure/90-sabnzbd-usenet-install.sh` | reads `sabnzbd.password`, else `htpasswd.password` |
| `scripts/migrate/15-bootstrap-new.sh` | copies the four files; they are optional |
| `docs/rotation-runbook.md`, `docs/secrets-convention.md` | the new files, and how to change the web server password from the box |
| `tests/unit/test_own_password_files.py` | New |

## Data and interfaces

Optional secret files: `qbittorrent.password`, `uptimekuma.password`, `sabnzbd.password`, `listmonk.admin_password`.

## Error handling

A missing or empty optional file falls back to the shared password. No password is printed.

## Test strategy

`python -m pytest tests/unit/test_own_password_files.py -q`: login order with a fake Kuma client, the read lines of the three shell scripts run against temporary files, and the copy list of the bootstrap.

## Rollout and rollback

Merge, then the normal deploy outside the Monday window. Undo: revert the merge.

## Risks

- `kuma_channels.py` also runs on a box without the maint library beside it: it keeps its own short list, and a test compares it with `lib/kuma_auth.py`.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-SEC-01 | the files above |

## Decisions needed

None.
