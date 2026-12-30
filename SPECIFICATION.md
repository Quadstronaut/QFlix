# QFlix specification (as-built baseline)

This file describes what QFlix is, how it is built and what it does today. The requirements were first measured against the code at commit 7f7e68ae and the live box on 2026-12-21 (QFLX-135). The other sections, and the requirements marked "added", were checked against the code at commit 16933802 on 2026-12-25 (QFLX-136). Nothing here changes behaviour. Later specs cite it as `Baseline: changes FR-...`. Every requirement carries a `Satisfied by` line naming the code that meets it.

Operating rules live in `CLAUDE.md`. Real hostnames never appear here; `seedbox.example.com` stands for the box.

**Status:** Approved by the operator, 2026-12-25, with the edits asked for in the review. Approves this specification only; it does not start any building.

## Summary

QFlix is a private streaming service that one person runs for friends and family. A member asks for a movie or show, it is found, downloaded, converted so it plays on any device, and appears in Plex, usually without anyone touching it.

It runs on one rented, shared Ultra.cc server (the "box") with no administrator rights. Because one person runs it, most of the code in this repo is not the apps. It is the system that keeps the apps alive: it checks them every minute, repairs them, cleans up old media, controls who has access, and only calls the operator when members would notice.

| In numbers | |
|---|---|
| Apps in the manifest | 30: 18 native services, 10 scheduled jobs, 1 provider-managed app (Plex), 1 library |
| End-to-end checks (canaries) | 44 |
| Monitors in Uptime Kuma | 87, of which 13 page the operator |
| Media kept | 45 days per file |
| Release state | Maintenance: bug fixes and dependency updates only |

## Scope

In scope:

- Requests, downloads, subtitles, conversion and playback for movies, shows and anime.
- Health checks, self-repair, a weekly maintenance window, and drift checks against this repo.
- Retention, disk quota defence and library clean-up.
- Access that follows membership, a weekly newsletter, and a public home page.
- Operator tools on the workstation and the phone.

Not in scope:

- New apps or features. The product is stable.
- Bringing back retired services. `CLAUDE.md` lists them.
- Moving to the larger server slot. That work has its own branch and starts only when the operator says so.
- Showing anyone what a member watches. This is a permanent rule, not a missing feature.
- Being a Starhold product. QFlix is personal.

## Users

| User | What they do | What they touch |
|---|---|---|
| Member | Requests titles, watches, checks if QFlix is up, asks for help, reads the weekly email | Seerr, Plex, the home page, email |
| Operator | Gets paged for member-facing faults, invites people, deploys fixes | Discord, SSH tunnel, workstation tools, phone app |
| Claude | Investigates and fixes under the rules in `CLAUDE.md` | This repo, the workstation tools, the phone fixer |

Members never sign in to the box or to an admin page.

## Architecture

```mermaid
flowchart TB
  member([Member])
  operator([Operator])

  subgraph BOX["Ultra.cc box, one unprivileged user"]
    proxy[User nginx: public pages]
    dash[Home page: qflix-dash]
    seerr[Seerr: requests]
    plex[Plex: playback]
    arr[Sonarr x2, Radarr x2, Prowlarr, Bazarr x2]
    dl[qBittorrent, SABnzbd, Unpackerr]
    tdarr[Tdarr: convert to a format every device plays]
    lib[(Media library)]
    maint[manitoba-maint: probe, repair, window, canaries]
    jobs[Scheduled jobs: retention, janitors, access gate, newsletter]
    kuma[(Uptime Kuma: 87 push monitors)]
    fixer[Page fixer: Claude with a fixed list of actions]
    logs[(VictoriaLogs: 90 days)]
  end

  indexers[Indexers, Usenet provider]
  ent[Entitlement service]
  discord[Discord]
  claude[Claude API, own key and budget]
  pc[Workstation: tunnel, tool server, weekly log audit]
  phone[Phone: QFlix Admin app]

  member --> proxy
  proxy --> dash & seerr & plex
  seerr --> arr --> dl --> lib --> plex
  arr --> indexers
  tdarr --> lib
  maint -->|every 60 s| kuma
  maint -->|restart, roll back| arr
  jobs --> lib
  jobs --> ent
  arr --> logs
  maint -->|only member-facing faults| discord --> operator
  kuma -->|a page| fixer
  fixer <--> claude
  fixer -->|restart, search, unstick| arr
  fixer -->|received, complete, operator needed| discord
  operator --> pc & phone
  pc -->|SSH| maint
  phone -->|SSH, one fixed command| maint
```

Main design decisions:

1. **One file declares everything.** `manifest/apps.yaml` names every app, canary and paging monitor. The daemon, the installers, the audits and the document tests all read it.
2. **Status is pushed, not pulled.** Uptime Kuma runs in its own network space and cannot reach the apps. The pusher sends results to Kuma, and repair starts from the pusher itself.
3. **Apps run natively.** Twelve apps left the provider's containers for user services with pinned versions. Plex is the only app the provider still manages. The old containers stay installed but asleep, and FR-PAR-01 and FR-PAR-02 stop them from waking up next to the native copy.
4. **Every concern is its own job.** Each has its own module, timer and monitor, so one failure cannot hide another.
5. **When unsure, do nothing to members.** An unknown access answer changes nothing. An unknown file age keeps the file.
6. **Nothing essential depends on the workstation.** The collector and log ingest moved to the box. The workstation adds a second opinion and convenience.
7. **An unattended Claude gets actions, not a shell.** The page fixer can run one program with a fixed list of actions, so text in a log cannot talk it into damage. "Complete" comes from the monitors, never from Claude.

### Main flows

**A request becomes something to watch**

1. A member requests a title in Seerr.
2. Seerr tells the matching Sonarr or Radarr. Anime has its own pair.
3. Prowlarr searches the indexers. The grab goes to SABnzbd (Usenet, preferred for shows) or qBittorrent.
4. The file is hardlinked or moved into the library, and Bazarr adds subtitles.
5. Plex shows it. Tdarr converts it if a common device could not play it directly.
6. Stuck downloads are replaced (FR-LIB-05). Titles that stay missing get wider searches (FR-LIB-06).

**A fault is repaired**

1. The pusher probes every app each minute. Canaries test whole paths, such as real playback.
2. After three failed probes, recovery restarts the app up to three times.
3. If that fails and an older version is known, recovery rolls back once.
4. If it still fails and members would notice, Discord pages the operator once. Everything else waits for the Monday summary.
5. The page also starts Claude (FR-FIX-01). It looks for the cause, repairs what its actions allow and reports in the same channel: complete, or operator needed. One file on the box, `~/.opt/maint/page-fixer/off`, switches this off.

**Old media leaves**

1. The reaper runs daily and deletes files more than 45 days old.
2. Seerr is reconciled, so a member can request the title again.
3. At 90% of the disk quota, the quota canary runs the reaper early.

**Access follows membership**

1. The operator invites a person in Plex and adds them to the private member list.
2. Every 15 minutes the gate asks the entitlement service: yes, no, or unknown.
3. Yes opens the libraries and requests. No starts a grace period and then reduces access. Unknown changes nothing.

## Repository map

| Path | Purpose |
|---|---|
| `manifest/` | `apps.yaml` (apps, canaries, paging), `jobs.yaml` (80 jobs and the monitor that watches each), audit and policy lists |
| `versions.env` | Pinned app versions |
| `scripts/maint/` | The `manitoba-maint` daemon, page fixer, retention, janitors, access gate, audits, collector |
| `scripts/canaries/` | One script per canary |
| `scripts/configure/`, `scripts/install/` | Numbered installers, run from the workstation |
| `scripts/mcp/` | Helpers on the box for the tool server, the phone and missing-title jobs |
| `scripts/local/`, `scripts/local-llm/` | Workstation tool server, weekly log audit, workstation backup |
| `scripts/qflix-newsletter/` | Weekly email |
| `apps/qflix-dash/` | Public home page (SvelteKit) |
| `apps/heartbeat-android/` | QFlix Admin phone app (Kotlin) |
| `tests/` | Python and PowerShell tests |
| `docs/` | Runbooks, incidents and earlier designs |

## Requirements

Moved to [REQUIREMENTS.md](REQUIREMENTS.md). Same section number, same IDs.

## Public pages

| Page | Who | Protection |
|---|---|---|
| Home page `/` | Anyone | Public by design; no member data |
| Plex | Members | Plex account |
| Seerr | Members | Plex account |
| Status page, FAQ, newsletter archive | Anyone | Public by design |
| Tautulli | Operator | Its own sign-in; it holds viewing history |
| Everything else (Sonarr, Radarr, Prowlarr, qBittorrent, Listmonk admin, Kuma admin) | Operator | See `docs/internal-app-tunnels.md`; the supported way in is the SSH tunnel |

## Schedule

UTC unless noted.

| When | Job |
|---|---|
| Every minute | App probes, page fixer |
| Every 5 minutes | Log collection, provider maintenance check |
| Every 15 minutes | Access gate |
| Hourly | Collector, deploy-drift canary, stuck-download check |
| Daily 03:00 to 07:30 | Library moves 03:00, unknown-codec clean-up 04:00, audio 04:30, retention 05:00, torrents 05:30, posters and specials 06:00, code audit 06:30, missing search 07:00, quality fallback 07:30 |
| 02:45, 08:45, 14:45, 20:45 | Live audit |
| Sunday | Backup trim 03:30, app audit 04:00, quality profiles 04:30 |
| Monday 11:00 to 15:00 | Maintenance window; no other box work |
| Monday 15:00 (08:00 Phoenix) | Newsletter |

## Data

| Data | Where | Kept |
|---|---|---|
| Movies and shows | Media library on the box | 45 days per file, unless excluded or tagged `permanent` |
| App settings and databases | `~/.apps/<app>` on the box | While the app exists |
| Maintenance state, ledgers, deletion records | `~/.opt/maint` on the box | Durable; the first place to look after a fault |
| App logs | VictoriaLogs on the box | 90 days |
| Hourly snapshots | `~/.opt/qflix-collect` on the box | 30 days |
| Newsletter posters | Public web folder on the box | 30 days |
| Member list | Private file, never in this repo | While they are a member |
| Newsletter addresses | Listmonk database | Unsubscribed when membership ends |

## Configuration and secrets

- Apps, checks and paging: `manifest/apps.yaml`. Versions: `versions.env`.
- Page fixer: model, limits and read-only monitors are in the `fixer:` block of `manifest/apps.yaml`; its API key is `~/secrets/claude-fixer.key` on the box only.
- Secrets: one value per file in the untracked `secrets/` folder on the workstation and `~/secrets/` on the box. `docs/secrets-convention.md` lists the names, and `docs/rotation-runbook.md` says how to change them.
- Live deletes are switched on by small service overrides that exist only on the box, so a fresh install deletes nothing until the operator arms it.

## External services

Ultra.cc (hosting), Plex, the indexers and one Usenet provider, Discord, TMDB (posters), GitHub (code, tests, Seerr build), the entitlement service, a mail provider for Listmonk, and Claude (newsletter blurb, phone fixer, page fixer). If any of these stops, the apps on the box keep running with what they have.

## Security and privacy

- Member viewing activity is never shown, reported or published (FR-PRIV-01).
- This repo is public. Tests refuse member details and real hostnames (FR-PRIV-01).
- Nothing runs with administrator rights. The box does not offer them.
- The phone and the invite page have their own keys, each tied to one fixed program.
- The page fixer sends log lines to Claude only from apps whose logs hold no member identity (FR-FIX-03).
- Admin access is by SSH only. Wrong user names trigger the provider's ban, so tools never guess them.

## Build, test and deploy

1. Work on a branch and open a pull request. `pytest`, `audit` and `pwsh` must pass.
2. Full local proof: `bash tests/run.sh -q`.
3. Deploy from the workstation with `scripts/configure/240-maintenance-install.sh`, never during the Monday window.
4. The deploy-drift canary confirms the box equals master.

The release bar is in `CLAUDE.md`. In short: tests green on master; master, GitHub and the box on the same commit; canaries green; dependency updates merged.

## Known gaps

1. **App databases have no copy off the box.** Sonarr, Radarr, Prowlarr, Bazarr and Tautulli make their own backups, but on the same disk. Seerr, Listmonk's Postgres and SABnzbd have had no new backup archive since they left the provider's containers in October 2026 (checked 2026-12-25). Losing the box would lose requests, subscriptions and history.
2. **The wiki is out of date.** It was last updated in August 2026, and most of its counts are wrong.
3. **There is no license file** in this public repo.
4. **The release-tag process is dormant.** It waits for a second server that does not exist.

## Open questions

- **Q1. Fix the two gaps that matter (backups, and member identity in the log store)?** Answered by the operator 2026-12-25: fix both. Logs: done with QFLX-137 on 2026-12-30 (FR-LOG-03, FR-LOG-04). Backups: a nightly encrypted copy of the app databases outside the box, with its own specification.
- **Q2. The wiki?** Options: (a) retire it and point to this file and the README; (b) update it by hand. Recommendation: (a).
- **Q3. A license?** Options: (a) none, so all rights stay reserved; (b) an open license. Recommendation: (a).
- **Q4. The dormant release-tag process?** Options: (a) keep it as is; (b) remove it. Recommendation: (a), because it costs nothing.
