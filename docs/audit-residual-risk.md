# Audit residual-risk register

> **Read this first.** The Convergent Audit Regime does **not** deliver "no new
> findings ever again". That outcome is not achievable and any claim to the
> contrary is wrong. What it delivers is **run-to-run determinism**: the same
> commit produces the same `report_digest`, so a change is always attributable
> to an input change or a newly enrolled class. Everything below is what is
> **still** capable of producing genuinely new findings, forever.

Every row here is machine-checked. `manifest/audit-scope.yaml:residuals` and
every `status: residual` class in `manifest/defect-classes.yaml` must have a row
whose first cell is its id, and every row's `last_reviewed` must be inside its
cadence. A missing row or a lapsed review is a **REGIME INTEGRITY** failure
(`qflix-audit` exit **2**), not a finding — see `docs/audit-regime.md`.

**Before a review lapses (QFLX-95).** From six days before the first failing
run, the audit prints `RESIDUAL REVIEWS DUE SOON` and adds `due_soon=` to its Kuma message.
Since 2026-12-08 the box's daily timer run also posts one Discord reminder with
an operator @mention when the first failing run is **5 days** away and again
when it is **tomorrow**, naming each review and the date it starts failing. That
is two posts per review, not one a day (a manual start of the unit on a ping
day posts again). Only a run with `--push-kuma` posts, which is the timer run:
CI and a plain hand-run never do. A run that is already exit 2 for another
reason posts no reminder. The reminder is the one deliberate exception to quiet
paging (`qflix-audit.py:_post_discord`): a lapse blocks every merge, and the
warning used to sit only in a monitor that was still UP, so
`R-TDARR-COTENANT-LOOPBACK` lapsed unseen on 2026-12-04. To renew: review the
row, then set `last_reviewed` in `manifest/audit-scope.yaml` and in the table
below.

---

## The seven permanent residuals

| id | residual | why it cannot be closed | owner | cadence (days) | last reviewed |
|---|---|---|---|---|---|
| R1 | Upstream / platform change — Tdarr, the *arr suite, Plex, SABnzbd, the Ultra.cc platform. | Unbounded and out of our control. "Never again" would be a claim about third parties' future behaviour. In-tree evidence: the entire tdarr-WASM-OOM saga, and the UCC kernel re-IP that broke Tautulli. | operator | 90 | 2026-10-30 |
| R2 | Live box drift between audit runs (classes L-01..L-09). | Deployed state mutates out-of-band; offline detectors cannot see it. Bounded only by how often `qflix-audit-live.py` runs. | operator | 30 | 2026-12-08 |
| R3 | Semantic defects with no syntactic signature — a policy contradiction between two config surfaces that share no token, a wrong threshold, wrong business logic. | Undecidable in general (Rice). The regime trades semantic completeness for syntactic exhaustiveness, deliberately. **This is what an LLM audit is genuinely good at**; the regime does not replace it, it shrinks the LLM's job from "search everything" to "search the residual". | operator | 90 | 2026-10-30 |
| R4 | S2 untracked file bodies — `scripts/manitoba-tunnel.ps1`. | **SCOPE NARROWED 2026-09-27 — the half this row was mostly about is CLOSED.** `scripts/local-llm/qflix-rea.ps1` is now **tracked** (operator decision, for archival). Its body is ordinary S1 subject matter, every offline detector sees it, and the `tests/local-llm/test-qflix-rea.ps1` suite — **519 cases that skipped on every hosted runner** for the life of this row — runs unconditionally in the `pwsh` job. It was never excluded for secrets, and was re-verified clean at enrolment: no FQDN (`Resolve-SshHost` reads `secrets/seedbox.ssh-host` at runtime), no token, no credential, no member data. What REMAINS residual is the tunnel launcher alone, which really does carry the operator host details and stays out of a public repo; it has no policy to extract and nothing in the repo depends on its internals. The history below is kept because it explains what the surface cost while REA was on it.  Only their extracted **policy** is guarded (`manifest/rea-noise-classes.yaml`, C-07). A body edit that does not touch policy is invisible to CI, and that part cannot be closed while the files stay out of a public repo. **What changed 2026-08-03: it is no longer also _unrecoverable_.** `scripts/local-llm/backup-untracked.ps1` reads the S2 member list, copies each file hourly into the same `B:\BAKS\Documents` mirror `Backup-Documents` uses, keeps a content-addressed version history *outside* the `/MIR` purge scope, SHA256-verifies all three, and exits non-zero + pages Discord on any divergence. Measured the day it landed: the mirror was **22 hours and two edits behind** `qflix-rea.ps1` while every surface reported success. **What changed 2026-08-19: the REA policy surface count went 4 → 2, so policy drift is no longer a thing a human can cause.** It used to live on four surfaces — yaml `classes`, yaml `prompt_segments`, the `$Script:NoiseFindingRules` literal in the ps1, and the ps1's "NEVER report" prompt sentence — and the untracked pair fell behind the tracked pair three times in three weeks (2026-07-29, 2026-08-06, 2026-08-19; the last left the yaml at 27 classes and the ps1 at 25, C-07 red, `report_digest` host-dependent, and both new classes **inert** while REA kept paging on them). The two ps1 surfaces are now **derived, never authored**: `scripts/local-llm/rea-noise-classes.ps1` (tracked) `Get-ReaNoiseRules` hands REA the live table straight from the yaml, and `Sync-ReaNoiseMirror` — called from `Invoke-Main`, non-fatal — regenerates the ps1's inert text mirror of that table and appends any never-report clause the prompt is missing. A class added to the yaml **alone** is enforcing on the next run and leaves C-07 clean, with no ps1 edit; proven by `tests/local-llm/test-rea-noise-classes.ps1` ("a yaml-only class reaches both surfaces with no ps1 edit"). What is *still* residual: the sync can only **stub** prompt prose from `marker` + `prompt_clause`, so the human-written explanation of *why* a class is benign — and of the sibling shape that must still page — remains a hand-authored, unverified quality. And the body of the ps1 outside the two generated regions is as invisible to CI as it ever was. | operator | 90 | 2026-12-08 |
| R5 | **CI itself is unwatched.** If GitHub Actions silently stops running, everything above stays green and the digest stops changing for the most boring possible reason. | The mitigation (assert the last successful `master` run is < 7 days old via the GitHub API) needs network and a token; every detector in this regime is offline by construction. **Not implemented.** This is the last turtle and it is named so it is never a surprise. | operator | 30 | 2026-12-08 |
| R6 | A defect class nobody has thought of yet. | The regime does not prevent this. It guarantees that once a class is thought of **once**, it is enumerated **exhaustively** and never re-sampled. | operator | 180 | 2026-07-29 |
| R7 | **A broken LINK between two apps that are both individually green.** The REA ownership gate (added 2026-09-02) holds any connection failure whose target port resolves in `secrets/*.port`, on the grounds that the target has its own Kuma monitor and the page duplicates it green *or* red. A link that is broken while both endpoints are up is therefore held and will not page. | Deliberate, not an oversight, and the alternative is worse: before the gate, one root cause produced 45 REA pages in 24h of which 2 were real, and a channel nobody reads protects nothing. Per the compartmentalize law a link that matters gets its **own** canary with its own timer and Kuma check (the `bazarr2 -> sonarr2` SignalR negotiate path is the live example and has none). Partial cover: held findings are written to the audit log by rule id and counted on the daily heartbeat, which no longer titles itself "clean" when its only findings were repeats, so a persistent one is visible in the next day's review rather than silent. Closing this properly means writing the canary, not loosening the gate. | operator | 90 | 2026-12-08 |

## Surface residuals

| id | residual | why it cannot be closed | owner | cadence (days) | last reviewed |
|---|---|---|---|---|---|
| R-WORKSTATION-SCHEDULED-TASKS | The Windows scheduled tasks behind the workstation half: `\QFlix-LLM\QFlix Random Error Audit` and `\Archangel\Backups\QFlix-Untracked-Backup`. | Existence, schedule and enabled-state are live workstation state. A disabled task looks exactly like a quiet week. (The path was written `\Archangel\QFlix-LLM\` here until 2026-08-03; `Get-ScheduledTask` says it is at the root, `\QFlix-LLM\`.) Partial cover: REA is watched from the **box** by `scripts/canaries/rea-liveness.sh`; the backup task has no external watcher, but `-VerifyOnly` reds on a receipt older than 48h so anything that asks can see it. | operator | 90 | 2026-11-02 |
| R-TDARR-COTENANT-LOOPBACK | Tdarr's keyless admin API: who besides our uid can still drive it. **NARROWED 2026-11-03 (QFLX-97).** | Tdarr 2.17.01 has no working auth, and the slot shares one network namespace with every tenant (measured 2026-11-02: 148 listening uids, 947 loopback listeners), so QFLX-96's `127.0.0.1` bind left it open to ~150 uids. **Closed for co-tenant connections:** Tdarr now listens only on a unix socket in a 0700 dir, and `tdarr-uid-relay` owns `127.0.0.1:<serverPort>`, forwarding only peers `NETLINK_SOCK_DIAG` attributes to our uid and refusing on any lookup failure (proved live: our uid passes, our own real connection is refused when the relay treats our uid as foreign, and the kernel reports a co-tenant's socket with its own uid; canary `tdarr-loopback-bind` hourly). The port is held by the systemd user manager (`tdarr-uid-relay.socket`), so a relay crash or restart never frees it. **Still open:** (1) a squatter. A tenant who binds the port before our socket unit does (a reboot or user-manager restart before `sockets.target`, or the installer's stop-Tdarr / start-socket handover) keeps it for as long as they like, because the socket unit then fails. Since the PR #131 review the Tdarr Node `Requires=` that socket, so it does not start and is never handed the squatter's flows (with the original `Wants=` it started anyway and ran them as our uid, reproduced under user systemd). A winning squatter still causes a Tdarr outage until they let go ("Tdarr", "Tdarr Node" and the canary go red), and every script or probe that calls `127.0.0.1:<port>` talks to them instead of Tdarr. Closing it fully needs the port held before any tenant can run, or a server identity check our clients lack. (2) A tenant can flood the relay with connections it refuses: availability only. (3) Every process running as our uid is trusted by design. A Tdarr with a working auth gate (2.91.01+) would cover (1) and (3); that upgrade is its own project (QFLX-97 item 4; the box runs glibc 2.41). | operator | 30 | 2026-12-08 |
| R-WORKSTATION-OLLAMA-SERVICE | The local ollama service and its model set. | Live workstation state. The model store was relocated to `B:\AIModels` on 2026-07-24 after a deletion killed `serve` on every boot. | operator | 90 | 2026-10-30 |
| R-DASH-CI | `apps/qflix-dash` has a `svelte-check` gate that this repo's CI does not run. | 16 errors -> 0 was a manual milestone (`8a694da`), not an enforced one. Enrolling it means a Node toolchain in CI. | operator | 90 | 2026-10-30 |

## Live defect classes (L-01..L-09)

These are **named** classes with **no offline detector**, by construction. They
belong to `scripts/maint/qflix-audit-live.py` (its own module, its own timer,
its own Kuma monitor — per the compartmentalisation design law) and they are the
classes that will keep producing new findings forever.

| id | live class | why it cannot be decided offline |
|---|---|---|
| L-01 | Repo unit files vs **deployed** unit files. | Drop-ins that exist only on the box are **by design** out of repo — the reaper is armed with `--max-pct 100` and the torrent-janitor with `--execute` via on-box drop-ins precisely so a repo clone cannot arm a mass delete. Repo text cannot tell you what systemd will actually run. |
| L-02 | Deployed timers/services absent from the repo entirely. | A unit that exists only on the box is invisible to a glob over the repo. Only `systemctl --user list-unit-files` knows. |
| L-03 | Live Kuma monitor set vs manifest. | Needs `kuma.db`, which is box-local. `/metrics` is not a substitute: it omits daily self-pushers for ~22h/day between beats, so a `/metrics`-based check false-flags them as drift. |
| L-04 | Every declared secret key exists on the box with the correct mode. | Secrets are never in git (public repo). Existence and file mode are properties of the box's filesystem only. |
| L-05 | Every self-pusher has a **persisted** push token. | The born-mute class: a push token is a live Kuma artifact in `~/secrets/kuma-push-tokens.json`, and a missing one makes the job exit 0 silently. Nothing in the repo can observe it. |
| L-06 | Quota / thread ceiling / disk. | Inherently live numbers on a shared seedbox whose limits Ultra.cc can change out-of-band (128 cores visible, `ulimit -u` 2000, `ulimit -v` 10GB). |
| L-07 | Stale-green push monitors. | Kuma's push-timeout timers reset on Kuma restart; a beat already overdue at restart gets a fresh deadline that can land past the job's next run, so the missed run never pages (2026-08-18: reaper + torrent-janitor + audit-regime, green on 36-38h beats after the host reboot). Only live `kuma.db` shows beat age vs window. |
| L-08 | Listen set of a swapped app differs from the one recorded before its swap. | The recorded set (`~/.opt/maint/swap/<slug>/listen-set.before`) and the socket table are box state. The per-minute predicates (woken container, two process trees, port owner) run in the pusher; this leg is only the 6-hourly diff against the baseline (QFLX-20). |
| L-09 | Kuma channel wiring disagrees with the manifest's member-facing `paging:` set. | Attached channels live in `kuma.db` (`monitor_notification`). QFLX-123: auto-heal must be on every monitor and Discord on exactly the member-facing ones; a deaf member-facing monitor or a UI-created monitor that inherits Discord is only visible in the live table. Bootstrap repairs on demand; L-09 is the 6-hourly guard. |

## Known, unclosed dead-man gaps

- **Deployed systemd unit CONTENT drift is invisible to every auditor**
  (council 2026-08-18). `deploy-drift.sh` byte-compares only `*.py`/`*.sh`
  under `~/scripts`; L-01/L-02 compare unit NAME SETS. A deployed unit whose
  ExecStart, Environment or token line diverges from the repo's copy is seen
  by nothing - f72910f's stale-ExecStart find was manual. Expected divergences
  (bootstrap-written tokens, on-box arming drop-ins) make a naive byte-compare
  wrong by design, so closing this needs a field-aware comparison, not a glob
  extension. Accepted residual until designed.

Adjudicated in `manifest/jobs.yaml` with `open_gap: true`. Each is reported as an
**advisory finding on every run** — `open_gap` moves a gap from *unknown* to
*known, dated and owned*; it does not make it disappear.

| timer | gap |
|---|---|
| `manitoba-maint-arr-audit` | Weekly *arr audit notifies on findings but pushes no heartbeat, so a permanently-failing unit is indistinguishable from a clean week. |
| `manitoba-maint-window` | Monday window orchestrator. If both it and its watchdog fail to start, nothing pages. |
| `manitoba-maint-window-watchdog` | The watcher with no watcher. An instance of the turtle problem; the chain currently ends here. |
| ~~`manitoba-maint-flaresolverr-canary`~~ (retired 2026-10-11 with FlareSolverr) | **Found by the detector, not by a hand-list.** Not in `manifest/apps.yaml:canaries`, so it has no monitor and no dead-man; if its timer dies the only signal is the absence of Discord messages nobody expected. |

## What changing this file costs

Nothing may be removed from here without either (a) landing the detector that
makes it enumerable, or (b) writing down why the risk no longer exists. A row
deleted without one of those breaks the ledger-pair check and exits 2.
