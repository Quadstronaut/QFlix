---
spec: QFLX-139-pages-start-claude
phase: design
status: approved
approved: 2026-12-30
body_sha: e658bb936806d852b23c3ab3a4d09270685a8351878ba9a69730d7001623afbe
---
# Alerts that page also start Claude: design

## Approach

A new timer on the box runs every minute. It collects new pages from two places: DOWN edges in `kuma.db` and a queue that `notify()` writes. It opens one job, posts, runs `claude -p` with an API key and a budget, waits for the monitors and posts the result. Claude gets one tool: a program with a fixed list of actions, built on the list the phone app already uses. The fixer is its own module and timer, so it works when the pusher is dead.

## Components

| File | Change |
| --- | --- |
| `scripts/maint/lib/fix_jobs.py` | new: page queue, Kuma DOWN edges (read-only), open job, cost ledger, limits, off switch |
| `scripts/maint/lib/notify.py` | on a page of `warning` or higher: queue it and add the Claude line; new argument `fixer=False` for the fixer's own posts |
| `scripts/maint/lib/manifest.py`, `manifest/apps.yaml` | new `fixer:` block with the limits, the model and the read-only monitors |
| `scripts/maint/fixer_tools.py` | new: the only program Claude can run; reuses the handlers of `scripts/mcp/dispatch.py`, adds `unit`, `canary`, `recover`, `restart-kuma`, `restart-pusher` |
| `scripts/maint/page-fixer.py` | new: one cycle: collect, post, run Claude, verify, post, push the heartbeat |
| `scripts/maint/systemd/manitoba-maint-page-fixer.service`, `.timer` | new: every minute, memory limit 1500 MB, no overlap |
| `scripts/configure/350-claude-fixer-install.sh`, `versions.env` | new: pinned Claude Code binary with checksum, self-update off, key check, `--test-page` |
| `scripts/configure/240-maintenance-install.sh`, `scripts/maint/lib/kuma.py`, `manifest/jobs.yaml` | deploy the files; monitor "QFlix Page Fixer" |
| `scripts/maint/bootstrap-kuma-monitors.py` | set the fixed line on the Discord channel |

## Data and interfaces

- State directory `~/.opt/maint/page-fixer/`: `queue.jsonl`, `job.json`, `ledger.jsonl` (cost per job), `actions.jsonl`, `seen.json` (last Kuma heartbeat id handled).
- Off switch: the file `~/.opt/maint/page-fixer/off`.
- Manifest `fixer:` keys: `model` (claude-sonnet-5-6), `job_usd` 5, `day_usd` 20, `month_usd` 100, `job_minutes` 25, `settle_minutes` 10, `jobs_per_monitor_day` 2, `read_only_monitors`.
- Secret file `claude-fixer.key`, mode 600. Claude gets it through `apiKeyHelper`, not through an environment variable.
- Claude call: `claude -p --bare --tools Bash --permission-mode dontAsk --allowedTools "Bash(<path>/fixer_tools.py *)" --max-budget-usd 5 --output-format json --json-schema <cause, actions, needs_operator>`, request on standard input.
- First run: `seen.json` starts at the newest heartbeat, so old pages open no jobs.

## Error handling

- `kuma.db` unreadable: use the notify queue only, and push the heartbeat DOWN.
- Queue write fails in `notify()`: the page is still sent; only the job is lost.
- Discord refuses a post: logged like every other failed page.
- Claude exits with an error, wrong output or a refused key: "operator needed", with the error class and never the raw text.
- Limits file unreadable: count as limit reached, do not spend.

## Test strategy

- `tests/unit/test_fix_jobs.py`: both sources, one job per incident, no loop on own posts, window, limits, off switch, unknown cost.
- `tests/unit/test_fixer_tools.py`: exact list of actions; refused logs; start grace; read-only monitors; no shell characters pass.
- `tests/unit/test_page_fixer.py`: with a fake `claude`: received, complete, operator needed, timeout, cut-off job, Claude says fixed but monitor DOWN.
- `tests/unit/test_fixer_wiring.py`: timer, monitor, installer, pinned version, no key in the repo.

## Rollout and rollback

After QFLX-138 is merged, because FR-FIX-03 needs its start grace. Deploy with the off switch set, store the key, send one test page, then remove the switch. Undo: create the off switch (at once), or stop the timer and revert the merge.

## Risks

- Text in a log tries to give Claude orders: contained by the fixed list of actions; the worst case is a needless restart.
- Claude and self-heal repair the same app at once: `recover` uses the per-app lock and the start grace.
- The credit is shared with other unattended jobs: 100 of the 200 dollars a month at most, and a limit on the key itself in the Console.
- Log lines go to Anthropic: only from apps whose logs hold no member identity.
- The key lies on a shared server: mode 600, own workspace, can be revoked alone.
- Memory on a busy box: limit of 1500 MB; if Claude is killed, the job ends as "operator needed".

## Requirement map

| Requirement | Satisfied by |
| --- | --- |
| FR-FIX-01 | `scripts/maint/lib/fix_jobs.py`, `scripts/maint/lib/notify.py`, `scripts/maint/page-fixer.py` |
| FR-FIX-02 | `scripts/maint/page-fixer.py` |
| FR-FIX-03 | `scripts/maint/fixer_tools.py`, `scripts/maint/page-fixer.py` |
| FR-FIX-04 | `scripts/maint/lib/fix_jobs.py`, `manifest/apps.yaml` |
| FR-FIX-05 | `scripts/maint/page-fixer.py`, `scripts/maint/lib/kuma.py`, `manifest/jobs.yaml` |
| FR-PAGE-01 | `scripts/maint/lib/notify.py`, `scripts/maint/bootstrap-kuma-monitors.py` |

## Decisions needed

None.
