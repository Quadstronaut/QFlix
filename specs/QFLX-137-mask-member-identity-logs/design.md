---
spec: QFLX-137-mask-member-identity-logs
phase: design
status: approved
approved: 2026-12-29
body_sha: 961cfeeec2fcaac925374e5cee03ef7f50ec69c9331c348409de9fe554b22c13
---
# Mask member identity in collected logs: design

## Approach

One small module knows how to mask a line. `parse_line` calls it, and every collected line already passes through `parse_line`. The review agent reads some files directly, so its remote output goes through the same module as a filter. The member list is read from the live databases on each run and is never written anywhere.

## Components

| File | Change |
| --- | --- |
| `scripts/mcp/log_privacy.py` | New. Reads the member list, masks text, and works as a line filter on standard input |
| `scripts/mcp/logs.py` | `parse_line` masks the message. `collect_for` returns an error for a held-back app |
| `scripts/maint/qflix-vlogs-ingest.py` | Skips a held-back app before reading, so its position does not move |
| `scripts/local-llm/qflix-rea.ps1` | Sends the remote evidence through the filter |
| `scripts/configure/240-maintenance-install.sh`, `80-vlogs-install.sh` | Ship the new file beside `logs.py`. `70-mcp-install.sh` already ships the whole folder |
| `tests/unit/test_log_privacy.py` | New |
| `tests/unit/test_mcp_logs.py`, `test_qflix_vlogs_ingest.py`, `test_vlogs_ingester_deps_staged.py` | Extended |

## Data and interfaces

- `load_members() -> list[str]`: raises `MemberListUnavailable`. Read-only SQLite connections, 5 second limit.
  - Tautulli `users`: `username`, `friendly_name`, `email`, without rows where `is_admin` is 1.
  - Seerr `user`: `email`, `username`, `plexUsername`, `jellyfinUsername`, without the owner (id 1).
  - An empty result counts as unavailable: there are always members.
- `mask(text, members) -> str`: emails first, then addresses, then names, longest name first.
- `HOLD_BACK = {"seerr", "tautulli", "plex", "listmonk", "nginx"}`.
- Command: `log_privacy.py --filter` reads standard input and writes masked lines.
- Address rule: only addresses that Python's `ipaddress` calls global are masked, and not right after the word "version" or a "v".
- The list is loaded once per process. No cache file, no new secret, no new setting.

## Error handling

| Failure | Result |
| --- | --- |
| A database is missing, locked or empty | The five apps are held back this cycle. The ingest prints `<app>: held-back member list unavailable` and counts a failure. Positions do not move |
| It lasts 30 minutes | The existing vlogs-stall check turns red, because tracked apps have no new lines |
| `logs.py` is asked for a held-back app | Returns `error` and no lines. The hourly collector already reports that as a source error |
| The filter in the review agent fails | The evidence run stops with an error. It never falls back to unmasked text |

Error texts name the database file, never its content.

## Test strategy

All data in tests is invented. Databases are temporary files with the real column names.

| Requirement | Test |
| --- | --- |
| FR-LOG-03 | `test_log_privacy.py`: email, both address kinds, name in different case, short name beside and away from a user word, private address, version number, operator's name. One test goes through `parse_line` and fails before the fix |
| FR-LOG-03, storing | `test_qflix_vlogs_ingest.py`: the body sent to the store holds no invented identity, on the file route and the journal route |
| FR-LOG-03, review agent | `test_log_privacy.py`: the filter masks standard input, and the script text pipes the remote output through it |
| FR-LOG-04 | `test_qflix_vlogs_ingest.py`: list missing, five apps skipped, others stored, position unchanged, lines arrive in the next good cycle |
| Shipping | `test_vlogs_ingester_deps_staged.py`: also follows what `logs.py` imports, so the new file cannot be forgotten |

## Rollout and rollback

1. Merge, then the operator-approved deploy with `240-maintenance-install.sh`, outside the Monday window (11:00 to 15:00 UTC).
2. The next 5-minute run uses the new code. No service restarts.
3. Repeat the count from the bugfix file for lines stored after the deploy. It must be zero.

Rollback: revert the merge and deploy again. Stored lines need no change.

## Risks

- A member's name is also an ordinary word: whole-word matching and the short-name rule limit it. The cost is a `<member>` in a harmless line, never a leak.
- The review agent has rules that ignore known noise by text: masking changes only identities, and the task checks those rules against masked samples.
- A former member who was deleted from both databases is no longer in the list: their email and address are still masked by pattern, their name is not.
- Slower collection: two small reads and one pattern per run. The task records the time before and after.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-LOG-03 | `scripts/mcp/log_privacy.py` (`mask`), `scripts/mcp/logs.py` (`parse_line`), `scripts/local-llm/qflix-rea.ps1` |
| FR-LOG-04 | `scripts/mcp/log_privacy.py` (`load_members`), `scripts/maint/qflix-vlogs-ingest.py` (`main`), `scripts/mcp/logs.py` (`collect_for`) |

## Decisions needed

None.
