---
spec: QFLX-122-member-name-check
phase: bugfix
status: approved
baseline: REQUIREMENTS.md@c29616c
approved: 2026-12-30
body_sha: 889342dfe013e3e244fd0c4c7199474b87f9436479888a8fcc1905af3e3cd997
---
# The member-name check reads every tracked file: bugfix

Ticket: QFLX-122 (items 1, 2 and 3)

## Current behaviour

`tests/unit/test_no_pii_in_repo.py` looks for email addresses and real hostnames in every tracked text file. Its check for member activity and public internet addresses reads only `.json` and `.jsonl`: 28 of 1,031 files on master at `c29616c`.

- WHEN a tracked YAML, TOML, XML, CSV, Markdown or source file pairs a username with watch hours, plays or a request count THE SYSTEM passes it.
- WHEN a tracked JSON file holds a username under a key other than `user` THE SYSTEM passes it. Tautulli and Seerr use `friendly_name`, `username`, `displayName`, `plexUsername` and `requestedBy`.
- WHEN a username is itself the key of an activity row THE SYSTEM passes it.
- WHEN a tracked file holds a public address in the dashed form Plex uses in its host names, or in the usual dotted form outside JSON, THE SYSTEM passes it.
- WHEN the hostname check fails THE SYSTEM prints the hostname it found, and an address used as a JSON key is printed as part of the path. The test log is public.

How to see it: put an invented activity row in a `.yaml` or `.py` string and give it to the check. Nothing is reported.

Root cause: `test_no_member_activity_or_public_ips_in_json_fixtures` skips every file that does not end in `.json` or `.jsonl`, and `json_pii_findings` knows one key.

## Expected behaviour

### FR-PRIV-02 Member names and public addresses are refused in every tracked text file

- Baseline: changes FR-PRIV-01
- Acceptance:
  - WHEN a tracked JSON, JSONL, YAML, TOML, XML or CSV file, a Markdown table, or an object or tag written inside any other text file pairs a member key with a usage key THE SYSTEM SHALL fail unless the name is synthetic (`user-<x>`).
  - WHEN a key that only ever holds a member's name (`friendly_name`, `displayName`, `plexUsername`, `jellyfinUsername`, `requestedBy`) has a literal value THE SYSTEM SHALL fail unless the value is synthetic, with or without a usage key beside it.
  - WHEN a name is the key of an activity row THE SYSTEM SHALL fail unless it is synthetic.
  - WHEN any tracked text file holds a public IPv4 address, dotted or in the dashed `plex.direct` form, THE SYSTEM SHALL fail.
  - IF a structured file cannot be parsed THEN THE SYSTEM SHALL still check it as plain text.

### FR-PRIV-03 A finding never repeats what it found

- Baseline: new
- Acceptance:
  - WHEN any check in the file fails THE SYSTEM SHALL print the file and the line or path only, never the name, address or hostname.
  - WHEN part of a path could itself be a name or an address THE SYSTEM SHALL print `*` in its place.

## Must stay unchanged

- WHEN a file holds an email address or a real hostname THE SYSTEM SHALL CONTINUE TO fail, with the same allowed placeholder domains.
- WHEN a file holds a private, loopback or documentation address, or a version number, THE SYSTEM SHALL CONTINUE TO pass.
- WHEN a row names the operator's own account THE SYSTEM SHALL CONTINUE TO pass, except in a JSON activity row, where it fails today.
- THE SYSTEM SHALL CONTINUE TO read only files that git tracks, and to have no exemption list of files.

## Not in scope

- A name in running prose, with no key or table around it. Its shape is the same as any other word, so this check cannot see it. The rule in `CLAUDE.md` still covers it.
- The rest of QFLX-122: items 4 to 8 are not about member names.
- Changes to the box. This is a test, so nothing is deployed.

## Done when

`bash tests/run.sh -q` exits 0, and `tests/unit/test_no_pii_in_repo.py` holds one test for each file kind and rule above, each of which fails on the code at `c29616c`.
