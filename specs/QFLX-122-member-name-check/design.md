---
spec: QFLX-122-member-name-check
phase: design
status: approved
approved: 2026-12-30
body_sha: 8c226481b4f965481ef20ce1b3663056b3a6c5483901ef41242824f42497305e
---
# The member-name check reads every tracked file: design

## Approach

Structured files are parsed into plain dictionaries and lists, and one walk checks them all. Every text file, parsed or not, also gets a plain-text pass that looks inside `{...}` objects, `<...>` tags and Markdown tables, which is how samples end up in code and documents. Everything stays in the one test file, with the parsers from Python and PyYAML that the suite already installs.

## Components

| File | Change |
| --- | --- |
| `tests/unit/test_no_pii_in_repo.py` | `json_pii_findings` becomes `pii_findings(rel, text)`. New readers, keys, address rules and tests. The hostname test prints file and line |
| `tests/unit/test_mcp_app_status.py` | Invented names become `user-<x>` |
| `tests/unit/test_log_privacy.py` | One sample line is filled in from a parameter, not written as a literal |
| `tests/unit/test_native_sh.py` | A made-up version number that reads as a public address becomes one that does not |
| `tests/unit/test_native_bazarr_install.py` | The dashed address becomes the documentation address `203-0-113-10` |
| `docs/arr-audit-2026-05-09.md` | `user-c` stands for two people. The second becomes a new letter |

## Data and interfaces

- `pii_findings(rel, text) -> list[str]`: findings as `<line or path>: <what>`.
- Readers by file ending: `json`, `jsonl`, `yaml` and `yml` (all documents), `toml`, `xml` and `svg` (attributes and simple child elements become keys), `csv` and `tsv` (first row is the keys).
- Keys that hold a name only beside a usage key: `user`, `username`, `user_name`, `member`.
- Keys that always hold a name: `friendly_name`, `displayName`, `display_name`, `plexUsername`, `plex_username`, `jellyfinUsername`, `requestedBy`, `requested_by`. Spelling is matched exactly, because SABnzbd has a server setting called `displayname`.
- Usage keys: `hours`, `plays`, `count`, `total_plays`, `total_duration`, `watched`, `requests`.
- Synthetic values: `user-<x>`, a template such as `{name}` or `<name>`, an address under an example domain, an empty value. The operator's own account name is allowed outside JSON activity rows.
- Name as a key: a dictionary under `users`, `members`, `by_user`, `watch` or `requests` whose value holds a usage key.
- Addresses: `ipaddress` decides what is public. A number within 30 characters after the word "version" on the same line, or right after a "v", is a version. `8.8.8.8` and `1.2.3.4` are allowed by name, because they identify nobody and tests need an address that counts as public.
- Printed paths keep only the key names listed here and list positions. Any other key becomes `*`.

## Error handling

| Failure | Result |
| --- | --- |
| A structured file does not parse (some fixtures are broken on purpose) | The plain-text pass still checks it |
| PyYAML is missing | The test errors. It never passes by skipping |
| Fewer than 500 files are found | The existing guard fails the run |

## Test strategy

All names in tests are invented and put together at run time, as the file already does, so that the check can read its own source.

| Requirement | Test |
| --- | --- |
| FR-PRIV-02 | One case each for YAML, TOML, XML attributes, XML elements, CSV, a Markdown table, a Python dictionary, a Kotlin string and a TypeScript object: found with an invented name, clean with `user-a` |
| FR-PRIV-02 | One case for each always-a-name key, for a name used as a key, for a dotted and a dashed address, and for a broken YAML file |
| FR-PRIV-02 | The whole tracked tree is clean |
| FR-PRIV-03 | No finding holds the invented name, address or hostname, also when it is a key |

Command: `python -m pytest tests/unit/test_no_pii_in_repo.py -q`.

A trial of these rules over master at `c29616c` took under 2 seconds. It reported four files. Three hold only invented names and are in the table above or are this test's own samples. The fourth was the SABnzbd setting, which exact spelling removes.

## Rollout and rollback

Merge after CI is green. Nothing goes to the box. Rollback: revert the merge.

## Risks

- A false alarm blocks a pull request: the message says which synthetic form to use, and the trial above found only the four files.
- A name in prose passes: stated in the bugfix file, because a check that seems complete is worse than a known limit.
- A new file kind appears: the plain-text pass covers it from the first day.

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-PRIV-02 | `tests/unit/test_no_pii_in_repo.py` (`pii_findings`, `test_no_member_names_or_public_ips_in_tracked_files`) |
| FR-PRIV-03 | `tests/unit/test_no_pii_in_repo.py` (`pii_findings`, `test_no_real_seedbox_hostnames_are_committed`) |

## Decisions needed

None.
