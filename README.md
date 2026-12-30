<div align="center">

<img src="Q.png" width="180" alt="QFlix">

# QFlix

**A reproducible, self-healing Plex stack on a single Ultra.cc shared seedbox.**

_One operator. One manifest. One maintenance window. Everything else is wires._

<p>
  <a href="scripts/smoke-test.sh"><img alt="Smoke" src="https://img.shields.io/badge/smoke-54%2F54_pass-ff8c42?style=for-the-badge&labelColor=0a1628"></a>
  <a href="manifest/apps.yaml"><img alt="Manifest" src="https://img.shields.io/badge/manifest-30_apps-7dd3fc?style=for-the-badge&labelColor=0a1628"></a>
  <a href="#operator-visibility"><img alt="Kuma" src="https://img.shields.io/badge/Kuma-87%2F87_up-d4af37?style=for-the-badge&labelColor=0a1628"></a>
  <a href="#required-apps"><img alt="Plex primary" src="https://img.shields.io/badge/Plex-primary-e5a00d?style=for-the-badge&labelColor=0a1628&logo=plex&logoColor=e5a00d"></a>
  <a href="#notification-channel"><img alt="Discord webhook" src="https://img.shields.io/badge/alerts-Discord_+_@ping-5865F2?style=for-the-badge&labelColor=0a1628&logo=discord&logoColor=white"></a>
</p>

<sub>install scripts · single-source manifest · Python maintenance daemon · app-upgrade-all weekly sweep · Kuma-integrated auto-recovery · end-to-end canaries · weekly Plex digest newsletter</sub>

</div>

---

<p align="center">
  <a href="#at-a-glance">At a glance</a> ·
  <a href="#required-apps">Required apps</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#project-timeline">Timeline</a> ·
  <a href="#manifest--single-source-of-truth">Manifest</a> ·
  <a href="#repo-layout">Repo layout</a> ·
  <a href="#how-its-run">How it's run</a> ·
  <a href="#where-to-dig-in">Dig in</a>
</p>

---

## At a glance

| Surface | Count | State |
|---|---:|---|
| Apps in manifest (`manifest/apps.yaml`) | **30** | 1 UCC · 18 systemd · 10 cron · 1 library (FlareSolverr retired 2026-10-11) |
| End-to-end canaries (`manifest/apps.yaml` `canaries:`) | **44** | movie · anime · mobile-ux · qbit-stall · sab-stall · bazarr-ingest · tdarr-pause-integrity · stream-cap-liveness · cron-liveness · unstick-rate · vlogs-stall · kometa-libraries · stale-log-watchdog · kometa-deploy-drift · prowlarr-indexer-health · prowlarr-app-sync · hardlink-integrity · library-container-sanity · plex-transcoder · plex-playback · plex-unmatched · plex-intro-markers · tautulli-plex-link · quota · newsletter-digest · thread-ceiling · tdarr-scanner · tdarr-healthcheck · tdarr-transcode-stall · ucc-gate-stuck · dash-asset-integrity · timer-liveness · deploy-drift · rea-liveness · arr-plex-parity · prowlarr-proxy-link-fatal · plex-decision-stable-file · seerr-arr-parity · vlogs-time-integrity · seerr-commit-tag · tdarr-loopback-bind · kuma-push-stall |
| Kuma push monitors (manitoba-owned) | **87** | 30 manifest apps + 44 canaries + 1 pusher self-heartbeat + 1 fleet-aggregate + 1 "QFlix Reaper" + 1 "QFlix Audio Disposition" + 1 "qflix-anime-janitor" + 1 "QFlix Torrent Janitor" + 1 "QFlix Unknown Codec Stream" + 1 "QFlix Poster Janitor" + 1 "QFlix Collect" + 1 "QFlix Audit Regime" + 1 "QFlix Audit Live" + 1 "QFlix Entitlement Gate" + 1 "QFlix Page Fixer". ("34 canaries" here read stale against the **35** on the row above until 2026-08-24 — the guard only enforces the bolded total, so the breakdown drifted unseen.) "QFlix Poster Janitor" (declared 2026-08-24) is the newest and is `manifest_only` until `bootstrap-kuma-monitors.py` next runs on the box. 0 external: "QFlix Collect" was reclassified manitoba-owned on 2026-07-29 because the collector moved off the workstation onto the box on 2026-07-09, so the drift audit and `bootstrap-kuma-monitors.py` now treat it as mandatory. Its Kuma name still reads "(workstation)" — cosmetic only; renaming needs a coordinated live change. **All 74 are live** as of 2026-08-16: `manitoba-maint kuma audit` reported `manifest 78 / kuma 78 / matched 78, no drift` on 2026-08-08; the books stack was decommissioned 2026-08-16 and its four monitors deleted, taking both sides to 74. The three canary monitors declared 2026-08-03 ("Canary Prowlarr App Sync", "Canary Plex Unmatched", "Canary REA Liveness") were created by `bootstrap-kuma-monitors.py` on a subsequent deploy, as was "Canary Bazarr Ingest" (2026-08-06) — see [docs/audit-regime.md](docs/audit-regime.md). A freshly created monitor is born BOTH tokenless and mute, and both halves are repaired in the same bootstrap run: Bazarr Ingest came up `+ channels [1, 2] (was NONE)` and needed its push token captured by a live `getMonitor` round trip before the install smoke would pass (63/63). "Canary Seerr Arr Parity" (declared 2026-09-13, the Seerr/*arr cross-system reconciliation gap — spec section 4) is the newest and is `manifest_only` until `bootstrap-kuma-monitors.py` next runs on the box - a true finding while it lasts, not drift noise, and it is born BOTH mute and tokenless until that run reconciles both halves. |
| Cron + systemd timers | **72** _(timer files on the box, counted 2026-12-30 with the command in [Repo layout](#repo-layout), with the page fixer's timer. Older count, 63 on 2026-08-07 via `systemctl --user list-timers` — 46 tracked in `scripts/maint/systemd/` plus the 7 installer-generated units now declared in `manifest/jobs.yaml` via `unit:`, plus the 2 canary timers added 2026-08-07, plus `manitoba-maint-poster-janitor.timer` added 2026-08-24, plus `manitoba-maint-canary-arr-plex-parity.timer` added 2026-08-26, plus `manitoba-maint-canary-prowlarr-proxy-link-fatal.timer` added 2026-09-10, plus `manitoba-maint-canary-plex-decision-stable-file.timer` added 2026-09-12, plus `manitoba-maint-canary-seerr-arr-parity.timer` added 2026-09-13, plus `manitoba-maint-canary-seerr-commit-tag.timer` added 2026-10-20 (QFLX-58). `timer-liveness` asserts every declared one is loaded+active+scheduled: 54/54 at last run, 60 once stream-cap-liveness, poster-janitor, arr-plex-parity, prowlarr-proxy-link-fatal, plex-decision-stable-file and seerr-arr-parity deploy.)_ | window-aware (Mon 11–15 UTC drain) |
| pytest suite (`tests/unit/`) | **4500+** | pure-Python, no SSH |
| Notification channels | **1** | Discord webhook + operator @ping on error/critical |

> [!NOTE]
> The string `seedbox.example.com` is the **sanitized** form for the public repo. Operator-local clones substitute the real FQDN from `secrets/seedbox.host` (and `secrets/seedbox.ssh-host` when the SSH host differs from the public HTTPS host — typical on shared Ultra.cc where SSH lands on the shared box but HTTPS lands on the operator slot).

---

## Required apps

The kickoff defines a non-negotiable core. Every other app exists to feed, observe, or serve it.

| Role | App | Why it's load-bearing |
|---|---|---|
| 🟠 Media server | **Plex** | Canonical (Jellyfin trial concluded 2026-05-10; Plex is the only library users see) |
| 🟠 User requests | **Seerr** | The user-facing front door — "I want X" + in-item issue reporting |
| 🟠 Indexers | **Prowlarr** | Single aggregator; *arr stack reads from here, not raw indexers |
| 🟠 TV | **Sonarr** + **Sonarr2** (anime branch) | One per release-naming convention |
| 🟠 Movies | **Radarr** + **Radarr2** (anime branch) | Same split |
| 🟠 Subtitles | **Bazarr** + **Bazarr 2** (anime branch) | One per arr-pair — Bazarr is hard-capped at one Sonarr + one Radarr each, so the second anime instance is a bare-Python install pinned to Bazarr-1's version (`bazarr2-sync.timer`) |
| 🟠 Retention | **qflix-reaper** | **Per-file 45-day retention** (option D, shipped 2026-09-15): every episode file / movie file is available to members for 45 days from the moment Plex imported it — graded on the Plex **leaf** `addedAt` corroborated by the *arr's `dateAdded` (always the newer; the Plex *container* clock and file mtime are rejected — the container clock deleted Futurama 70 minutes after it was requested on 2026-09-12). Whether a show is airing is not a consideration. Deleting an episode file unmonitors its episode(s) in the same operation so Sonarr never re-grabs what just expired; a series RECORD is removed only when the show has **ended AND holds zero files** and does not carry the `permanent` tag (`scripts/maint/qflix-permanent.py --auto` tags every continuing series; a permanent show keeps its record at zero files so new episodes keep arriving), and the Plex show item is deleted with it (a removed folder is never re-scanned, so refresh+emptyTrash left ghosts). Floor `MIN_FILE_AGE_FLOOR_DAYS=45` is raise-only; a file with no determinable clock is withheld, counted and named. Script-driven (`scripts/maint/qflix-reaper.py`, daily timer, `--max-items 50` shared between file deletes and record removals, audit manifest with `series_removals[]` written before any delete, run lock; the 30%-per-library tripwire is disabled live via the on-box `--max-pct 100` drop-in — operator decision 2026-07-13). Media that can't resolve to a single *arr id is an **orphan** — never deleted, and graced: a fresh orphan reds the run for 24h, then downgrades to a weekly WARN ([2026-07-14 spec](docs/superpowers/specs/2026-07-14-reaper-orphan-grace-design.md)). Seerr reconciliation sweeps every status and clears stuck DELETED seasons so reaped titles are re-requestable; a member's live request on a cleared row is re-created on their behalf (the clear cascades requests — Yellowjackets 2026-09-15), and a row whose requests cannot be read is withheld. Plex-watchlist auto-request is disabled for every member (operator ruling 2026-09-15): requests are made in Seerr, never inferred from a watchlist. Spec: [2026-09-12 per-file retention](docs/superpowers/specs/2026-09-12-reaper-d-per-file-retention-spec.md). Replaced Maintainerr 2026-06-20. |

Surrounding cast (qBittorrent, SABnzbd, Tautulli, Tdarr, Listmonk, qflix-newsletter, Buildarr, Recyclarr, Kometa, qflix-dash, Kuma, manitoba-maint, 44 canaries, python-plexapi venv, postgres, unpackerr, upgradinatorr): same single-source-of-truth manifest, same maintenance window. Download clients are now dual-stack: **torrent** (qBittorrent) and **Usenet** (SABnzbd + NZBgeek indexer + Frugal block account). Full breakdown in [`inventory.md`](inventory.md).

---

## Architecture

### High level

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','clusterBkg':'#05101f','clusterBorder':'#7dd3fc','edgeLabelBackground':'#0a1628','fontFamily':'Segoe UI, Roboto, sans-serif'}}}%%
flowchart LR
  classDef ext fill:#0e1d33,stroke:#ff8c42,color:#f8fafc
  classDef user fill:#0e1d33,stroke:#7dd3fc,color:#f8fafc
  classDef seedbox fill:#0a1628,stroke:#d4af37,color:#f8fafc
  classDef kuma fill:#05101f,stroke:#7dd3fc,color:#f8fafc

  user[Operator workstation<br/>Windows + SSH tunnel]:::user
  friends[Friends + family<br/>Plex SSO]:::ext
  ext[Indexers + Trackers]:::ext

  subgraph SB[Ultra.cc seedbox · host netns]
    direction TB
    nginx[user-nginx<br/>proxy.d fragments]:::seedbox
    plex[Plex]:::seedbox
    arr[Sonarr · Sonarr2 · Radarr · Radarr2<br/>Prowlarr · Bazarr · Bazarr 2 · qBittorrent]:::seedbox
    requests[Seerr<br/>requests + issue tracking]:::seedbox
    maint[manitoba-maint<br/>pusher · webhook · window · canary-*]:::seedbox
    comms[Listmonk + qflix-newsletter<br/>Mon 08:00 digest]:::seedbox
  end

  kuma[(Uptime Kuma<br/>isolated netns · 87 push monitors)]:::kuma
  discord[Discord webhook<br/>operator @ping on error/critical]:::ext

  friends -->|HTTPS| nginx --> plex
  friends -->|HTTPS| nginx --> requests
  requests --> arr --> ext
  arr -->|hardlinks| plex
  user -->|SSH tunnel · admin only| arr
  maint -->|push every 60s| kuma
  kuma -.->|down event| maint
  maint -->|escalation| discord
  comms -->|SMTP| friends
```

> [!IMPORTANT]
> The "isolated netns" detail matters: Kuma cannot reach the host's loopback. That's why **pusher pushes status TO Kuma** and **auto-heal fires from the pusher itself** (not from a Kuma webhook), once it sees three consecutive failed probes.

### Four data flows

<details><summary><b>1. Media ingestion</b> — "I want to watch X"</summary>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','actorBkg':'#0e1d33','actorBorder':'#ff8c42','actorTextColor':'#f8fafc','signalColor':'#7dd3fc','signalTextColor':'#cbd5e1','labelBoxBkgColor':'#0e1d33','labelTextColor':'#d4af37','noteBkgColor':'#05101f','noteTextColor':'#cbd5e1'}}}%%
sequenceDiagram
  autonumber
  participant U as User
  participant J as Seerr
  participant S as Sonarr / Radarr
  participant P as Prowlarr
  participant I as Indexer
  participant Q as qBittorrent
  participant FS as Hardlink ~/data/media
  participant PX as Plex
  U->>J: request title
  J->>S: /api/v3/command (add + search)
  S->>P: /api/v1/search?query=…
  P->>I: HTTPS
  I-->>P: torznab/newznab results
  P-->>S: ranked results
  S->>Q: add torrent
  Q->>FS: download → /data/torrents/...
  Q->>S: "Run external program" on completion
  S->>FS: import (hardlink, not copy)
  S->>PX: partial scan via Plex Media Server Connect (native, no script)
  PX-->>U: ready to stream
```

Hardlinks are sacred — *arrs hardlink, never copy. `scripts/smoke-test.sh` step 5 spot-checks linkcount ≥ 2 on a sample of Movies.

</details>

<details><summary><b>2. Library hygiene</b> — "I want my disk back"</summary>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','clusterBkg':'#05101f','clusterBorder':'#7dd3fc','edgeLabelBackground':'#0a1628','fontFamily':'Segoe UI, Roboto, sans-serif'}}}%%
flowchart TB
  classDef nightly fill:#0e1d33,stroke:#ff8c42,color:#f8fafc
  classDef weekly fill:#0a1628,stroke:#d4af37,color:#f8fafc
  M[qflix-reaper<br/>daily 45-day per-file retention]:::nightly
  M -->|in Plex more than 45 days| del{eligible?}
  del -->|caps: 50 items / 30% per lib · audit manifest| fileDel[delete file + Plex item<br/>re-requestable via Seerr]

  R[Recyclarr<br/>weekly Sun 04:30]:::weekly --> trash[TRaSH-Guides → *arr quality profiles]
  K[Kometa<br/>daily 03:30]:::weekly --> meta[Plex-meta-manager → collections + posters]
  B[Buildarr<br/>nightly 04:30]:::nightly --> yaml[~/.apps/buildarr/buildarr.yml<br/>declarative *arr reconcile]
  U[Upgradinatorr<br/>weekly Sun 06:00]:::weekly --> stale[re-search 5+3+5+3 stale grabs]
```

Recyclarr, Kometa, Buildarr, and Upgradinatorr are cron-class — no UI, just systemd timers firing oneshot services.

</details>

<details id="operator-visibility"><summary><b>3. Operator visibility</b> — "is anything on fire?"</summary>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','clusterBkg':'#05101f','clusterBorder':'#7dd3fc','edgeLabelBackground':'#0a1628','fontFamily':'Segoe UI, Roboto, sans-serif'}}}%%
flowchart LR
  classDef probe fill:#0e1d33,stroke:#7dd3fc,color:#f8fafc
  classDef alert fill:#0a1628,stroke:#ff8c42,color:#f8fafc

  P[manitoba-maint-pusher<br/>every 60s]:::probe
  P -->|probe http/systemd/process| status{healthy?}
  status -->|yes| push1[push UP to Kuma]
  status -->|3× fail| recovery[recovery.trigger_async]
  recovery -->|lifecycle.start ≤3 attempts| status
  recovery -->|still failing| notify[notify.py<br/>Discord + @operator ping]:::alert
  notify -->|a page also starts| fixer[page-fixer.py<br/>Claude · fixed list of actions]:::probe
  fixer -->|complete · operator needed| notify

  C1[Canary movie · hourly]:::probe -->|push| K[(Kuma<br/>87 push monitors)]
  C2[Canary anime · hourly]:::probe -->|push| K
  C3[Canary plex-transcoder · 10min]:::probe -->|push| K
  C4[Canary mobile-ux · 15min]:::probe -->|push| K
  C5[Canary qbit-stall · every 15min]:::probe -->|push| K
  C6[Canary vlogs-stall · every 15min]:::probe -->|push| K
  C7[+ 38 more canaries, including<br/>sab-stall · newsletter-digest · kometa-libraries · stale-log-watchdog · kometa-deploy-drift<br/>prowlarr-indexer-health · hardlink-integrity · tautulli-plex-link · quota<br/>thread-ceiling · tdarr-scanner · tdarr-healthcheck · ucc-gate-stuck · dash-asset-integrity]:::probe -->|push| K
  push1 --> K
  K -->|status page| public[/HTTPS /status/public/]
```

Each canary asserts a whole pipeline, not just liveness. Mobile-UX renders the public qflix-dash board and checks HTML size + the `/` → board redirect. Levels `error` and `critical` add the operator user-id from `secrets/discord-operator.id` as a `<@id>` mention in the Discord payload so the operator gets a push notification, not just an embed.

> [!NOTE]
> **Coverage is comprehensive** as of 2026-05-11 — every app in `manifest/apps.yaml` has a Kuma push monitor and reports continuously. `health.py` supports seven probe kinds: `http_api`, `http_root` (both with optional `hostname` override for Docker-bridge-only services), `systemd_only`, `systemd_oneshot` (scheduled jobs), `port_listen`, `import_check` (tilde-expanded), and `process_pattern` (pgrep-backed for raw processes like `unpackerr` and the Postgres `checkpointer` subprocess).

</details>

<details><summary><b>4. Subscriber comms</b> — Monday-morning Plex digest</summary>

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','clusterBkg':'#05101f','clusterBorder':'#7dd3fc','edgeLabelBackground':'#0a1628','fontFamily':'Segoe UI, Roboto, sans-serif'}}}%%
flowchart TB
  classDef src fill:#0a1628,stroke:#7dd3fc,color:#f8fafc
  classDef proc fill:#0e1d33,stroke:#ff8c42,color:#f8fafc
  classDef out fill:#0e1d33,stroke:#d4af37,color:#f8fafc

  timer[qflix-newsletter.timer<br/>Mon 08:00 — post-maintenance]:::proc
  timer --> py[~/.apps/qflix-newsletter/.venv/bin/python -m qflix_newsletter]:::proc

  T[Tautulli recently_added · 50 items]:::src --> norm[normalize → RecentItem / CalendarItem]:::proc
  S1[Sonarr /calendar 14d]:::src --> norm
  S2[Sonarr2 /calendar 14d anime]:::src --> norm
  R1[Radarr /calendar 14d]:::src --> norm
  R2[Radarr2 /calendar 14d anime]:::src --> norm
  TMDB[TMDB ratings for Pick of Week]:::src --> norm

  py --> norm
  norm --> mirror[mirror_posters · SHA-keyed cache<br/>TMDB → Tautulli fallback<br/>~/www/images/newsletter/]:::proc
  GH[GitHub · public repo<br/>week's commits + digest-branch blurb]:::src --> bts[Behind the scenes<br/>Claude blurb override · else commit recap]:::proc
  mirror --> jinja[Jinja2 render<br/>weekly.html.j2 · QFlix theme]:::proc
  bts --> jinja

  jinja --> camp[Listmonk POST /api/campaigns]:::proc
  camp -->|status=running| smtp[SMTP fan-out]:::out
  smtp --> subs[Subscribers]:::out
  camp --> archive[server-rendered archive<br/>https://fqdn/listmonk/campaign/uuid]:::out
```

Email sections: **Pick of Week → New Movies → New TV → New Anime → Coming Soon → Behind the scenes → Nerd Corner.** The "Behind the scenes" recap is written by a Mon-14:00-UTC cloud routine (`/qflix-digest`) that commits a friendly, non-technical blurb to the `newsletter-digest` branch an hour before send; if it's missing or stale the newsletter auto-builds the recap from that week's public commits. On blurb-less weeks a separate **"This week's tune-ups"** sub-line is appended from the maintenance window's `~/.opt/maint/last-upgrade.json`. Failure modes are isolated — the section goes silent only if BOTH the blurb and the commit recap are empty; the rest of the email still ships. (Gemini "AI Picks" was retired 2026-06-27 — the free tier returned `429 limit:0` on every run, so it never rendered.) Posters are mirrored to `~/www/images/newsletter/<sha>.<ext>` at render time so delivered mail survives upstream TMDB CDN rot; cache is pruned daily by `qflix-poster-cache-prune.timer` (30-day retention). See `scripts/qflix-newsletter/qflix_newsletter/main.py` and `posters.py`.

</details>

---

## Project timeline

```mermaid
%%{init: {'theme':'base','themeVariables':{'primaryColor':'#0e1d33','primaryTextColor':'#f8fafc','primaryBorderColor':'#ff8c42','lineColor':'#7dd3fc','secondaryColor':'#05101f','tertiaryColor':'#0a1628','cScale0':'#ff8c42','cScale1':'#7dd3fc','cScale2':'#d4af37','cScale3':'#0e1d33','fontFamily':'Segoe UI, Roboto, sans-serif'}}}%%
timeline
  title Recent decisions + state changes
  2025-09 : Initial QFlix bring-up
          : Ultra.cc seedbox provisioned
          : Plex + *arr stack + qBit
  2026-01 : Maintainerr replaces Deleterr
          : Recyclarr wired to TRaSH-Guides
  2026-04 : manitoba-maint daemon shipped
          : Kuma push monitors per app
          : Mon 04-08 maintenance window
          : 4 end-to-end canaries
  2026-05-09 : *arr audit + Phase 3 sweep
            : Decypharr declined · Stremio declined
            : Buildarr installed
  2026-05-10 : Notifiarr purged → direct Discord
            : Conjurr + Newsletterr → qflix-newsletter (one Python)
            : Jellyfin uninstalled (Plex-primary)
            : Maintainerr false-park claim corrected
            : Phase 6-7 README + bookmarks refresh
  2026-05-11 : Repo renamed Optimize-Manitoba → QFlix
            : readarr / mylar3 / ombi purged
            : unpackerr + upgradinatorr + postgres added to manifest
            : 4 silent monitors wired to Discord
            : inventory.md created as live source of truth
            : Discord operator @ping on error/critical
            : Jellyseerr → Seerr swap (v3.2.0 install, 4 *arr servers via API, trustProxy on)
            : Smoke 45/45/0 · public-access bookmarks audited + fixed
            : End-user + operator FAQ page shipped at /faq/ (74 KB self-contained)
            : Buildarr patched to manage Sonarr v4 + Radarr v6 (7 venv edits at scripts/patches/, idempotent re-apply, Result=success on all 4 instances)
  2026-05-22 : 7-gap triage closed (Tdarr port secret · qBit orphan categories · Plex vlogs ingest · 5 stale Prowlarr indexers · Radarr FNAF3 stub · 20/20 hardlink false-positive · workstation push token)
            : bootstrap-kuma-monitors.py now seeds from existing tokens + syncs kuma_external_monitors PUSH tokens — operator-regenerated monitors auto-recover (PR #42)
            : hardlink-integrity canary rewritten qBit-side (enumerate qbit-completed → check library inode) — eliminates the share-ratio-removal false-positive that fired the old library-mtime sample design 20/20
            : Plex log surface wired into vlogs-ingest (Mon-DD-YYYY timestamp parser added to scripts/mcp/logs.py — Plex was the last unmanaged log)
            : Kuma totals 50 UP / 2 dormant / 0 DOWN
  2026-06-20 : Maintainerr decommissioned — Plex-ID resolution bug made deletes unfixable
            : qflix-reaper armed (script-driven 60-day autodelete · caps + audit manifest)
            : deletion + maintainerr-rule-sanity canaries retired (13 canaries remain)
  2026-06-22 : Usenet path added — SABnzbd + NZBgeek + Frugal block account
            : Sonarr delay-profile flipped Usenet-preferred (dead-swarm back-catalog fix)
  2026-06-24 : Full stack audit — 33/33 apps UP · 13/13 canaries green · smoke 51/56
            : dead Prowlarr indexer "TorrentDownload" disabled (cleared chronic canary)
            : Sonarr/Sonarr2 4.0.17→4.0.18 + qBittorrent 5.0.3→5.2 flagged for cp-upgrade sweep
  2026-06-26 : Maintainerr decom finished — quota canary reclaim repointed to qflix-reaper · orphan refs + secrets purged
            : SABnzbd manifested (33→34 apps) + Kuma monitor "SABnzbd" added
            : qui (orphaned autobrr qBit web-UI, port 42010) removed
            : VictoriaLogs crash-loop fixed (GOMAXPROCS=4 thread-cap)
  2026-08-20 : Arbiter-led e2e audit (11 finders + refuters) — 0 P0 · 2402 tests · 76/76 Kuma green
            : red canaries now write WHY to journald (was Kuma-msg only) · reaper logs delete-failure reason
            : Tdarr = universal H.264 8-bit High@4.1 on all 5 libraries (hevc/av1 re-encoded, 39 queued)
            : Maintainerr remnants + Tuesday.md/WARN.md trashed · radarr2 remote-path health cleared
  2026-08-23 : cover-art mjpeg made `-profile:v` abort whole transcodes — pinned to `:v:0`
            : ghost FileJSONDB record (a janitor temp Tdarr indexed) held 2 canaries red 11 days
            : canary ghost-suppression must be EARNED — an unreadable media tree can't fake green
            : empty library `cache` built the worker dir at `/` → every transcode worker died EACCES
            : new canary "Tdarr Transcode Stall" — the outage above was green on all 5 Tdarr surfaces
  2026-08-24 : the flow gated on CODEC, not on playability — 28 already-h264 files were out of policy
            : 12 × High 10 (undecodable on Tizen) + 16 × level >4.1 now gated and converging
            : 3rd unstaged-script hole → invariant test: every scheduled script must ship
```

---

## Manifest — single source of truth

> [!IMPORTANT]
> `manifest/apps.yaml` is the **only** place that records "what apps exist." Health probes, systemd units, Kuma monitors, recovery, and the weekly upgrader all read from here.

<details><summary>Schema</summary>

```yaml
defaults:
  health_timeout_s: 5
  recovery_attempts: 3
  recovery_backoff_s: [10, 30, 60]
  lifecycle_timeout_s: 60
  kuma_recheck_delay_s: 90

kuma_external_monitors:        # other-project monitors in the shared Kuma — excluded from "all up"
  - "Some Other Project"       # example; the live list is empty

apps:
  sonarr:
    class: systemd              # ucc | systemd | cron | library
    unit: qflix-sonarr.service
    ucc_slug: sonarr            # the dormant provider container it replaced
    kuma_monitor: "Sonarr"      # null = no Kuma monitor (still in manifest)
    parked: false               # true = pusher skips auto-heal
    health:
      kind: http_api            # http_api | http_root | systemd_only | process_pattern | import_check
      path_template: "/{urlbase}/api/v3/system/status"
      auth_header: "X-Api-Key"
      auth_secret: sonarr.key
      port_secret: sonarr.port
      urlbase_secret: sonarr.urlbase
      expect_status: 200
    upgrade:                    # optional
      kind: tarball_swap        # tarball_swap | zip_swap | pip_install | git_checkout
      url_template: "..."
      target_path: "..."
      version_pin:              # optional cap
        source: versions.env
        key: SONARR_VERSION
        max: "4.0.x"
        max_reason: "GLIBC blocker"
```

</details>

<details><summary>Class semantics</summary>

| Class | Started via | Stopped via | Typical example |
|---|---|---|---|
| `ucc` | `app-<slug> start` (UCC wrapper) | `app-<slug> stop` | sonarr, seerr, plex |
| `systemd` | `systemctl --user start <unit>` | matching `stop` | listmonk, tdarr-server |
| `cron` | timer fires service (oneshot) | n/a — fires + exits | recyclarr, buildarr, qflix-newsletter |
| `library` | n/a — no service | n/a | python-plexapi |

The pusher dispatches on `class` for both lifecycle ops and probe selection.

</details>

---

## Repo layout

```text
manifest/apps.yaml           # 30 apps + 44 canaries — single source of truth
versions.env                 # pinned versions (native apps, Tdarr, Node)
inventory.md                 # live snapshot of every artifact on the seedbox

docs/
  internal-app-tunnels.md    # public/internal split + ssh -L command per INTERNAL app
  secrets-convention.md      # ~/secrets/ inventory + filename rules
  operator-deferred.md       # manual steps that can't be scripted yet
  transition-log.md          # reversible state-changes log
  arr-audit-*.md             # *arr stack audits + punch-lists
  external/ultracc-reference.md
  superpowers/               # plan + spec docs (longer-form designs)

scripts/
  bootstrap-discover.sh      # fresh-seedbox discovery
  manitoba-tunnel.ps1        # workstation SSH tunnel daemon (gitignored — hardcodes FQDN)
  local-llm/                 # workstation local-LLM helpers (qflix-rea.ps1 — tracked since 2026-09-27)
  local/                     # workstation daemons + MCP server
    qflix-collect.ps1        # hourly seedbox snapshot → B:\QFlix\data\
    install-qflix-collect.ps1
    qflix-mcp/               # stdio MCP server (qflix_query_logs + 13 more tools)
  mcp/                       # seedbox-side helpers invoked over SSH
    collect.py · logs.py · unstick.py · missing.py · plex.py · app_status.py

apps/
  heartbeat-android/         # QFlix Heartbeat v2 — operator phone dashboard (Kotlin/Compose)
    provision.ps1            # one-shot key/hostkey/config push to the phone
  qflix-dash/                # public home page (SvelteKit)

scripts/ (continued)
  smoke-test.sh              # production smoke (~51 checks across the whole stack)
  smoke-test-plex.sh         # Plex-ecosystem-only smoke
  qflix-top.sh               # htop-style CPU/RAM viewer — your components vs other tenants
  canaries/                  # 44 end-to-end pipeline checks (bash)
  configure/                 # phased install/configure scripts (numbered)
  install/                   # lower-level installer libs
  lib/                       # shared bash helpers
  data/                      # static config: kuma-qflix*.css, prowlarr indexer JSON
  ops/                       # cron-friendly heartbeats per long-running app
  plex/                      # kill_stream, stream_stats
  post-import/               # *arr post-import callbacks
  smoke/                     # arr-audit + arr-audit-fixes
  qflix-newsletter/          # Mon-08:00 weekly digest Python package
  maint/                     # the maintenance daemon
    manitoba-maint           # CLI entrypoint
    app-upgrade-all.sh       # weekly `app-<name> upgrade` sweep
    arr-housekeeping.py      # daily Find-Missing + hourly stuck-queue unstick
    page-fixer.py            # a page starts Claude; fixer_tools.py is all it can run
    lib/                     # manifest · health · lifecycle · recovery
                             # kuma · pusher · window · notify · state · cli · qbit
    systemd/                 # 102 services + 72 timers LIVE in ~/.config/systemd/user/
                             # (2026-12-30). This is a live-box measurement, NOT a
                             # count of this repo directory — the panel templates
                             # some units. Re-count with exactly:
                             #   ls ~/.config/systemd/user/*.service | wc -l
                             #   ls ~/.config/systemd/user/*.timer   | wc -l
                             # The timer figure is the same number the "Cron +
                             # systemd timers" at-a-glance row quotes; the FAQ
                             # stack paragraph quotes both. tests/unit/
                             # test_doc_counts.py pins all three together.

secrets/                     # gitignored — per-secret one-line files
tests/                       # 4500+ pytest tests (unit/) — pure-Python, no SSH;
                             # plus 477 PowerShell cases (local-llm/) guarding
                             # the REA alerting layer, run by the `pwsh` CI job
```

---

## How it's run

QFlix runs unattended most of the week. The things worth knowing if you're reading the code or wondering how the lights stay on:

<a id="notification-channel"></a>

- **Maintenance window — Mon 11:00–15:00 UTC.** The only time the stack is allowed to break itself. Recyclarr syncs TRaSH-Guides, Kometa rebuilds collections, Buildarr reconciles *arr config, and `app-upgrade-all.sh` runs `app-<name> upgrade` for every UCC-managed app sequentially (replaces the prior Playwright clicker on cp.ultra.cc as of 2026-05-13). Auto-heal is paused for the duration so restarts don't race the upgrades. → [FAQ §8](https://quadstronaut.seedbox.example.com/faq/#sec-window)
- **Self-heal loop.** Outside the window, a pusher probes every app every 60 s and pushes status to Uptime Kuma. After 3 consecutive failures it tries up to 3 restarts (10 s · 30 s · 60 s back-off) before paging on Discord. Most outages resolve inside 2 minutes without the operator touching anything. → [FAQ §10](https://quadstronaut.seedbox.example.com/faq/#sec-monitoring)
- **🤖 Page fixer.** A page also starts Claude on the box (`scripts/maint/page-fixer.py`, every minute). It gets **one program with a fixed list of actions** (look, restart, search, unstick) and no shell, files or web, plus its own API key and a hard budget: 5 dollars or 25 minutes a job, 20 dollars a day, 100 a month. It posts _job received_, then _complete_ or _operator needed_ in the same channel, and "complete" comes from the monitors, never from Claude. Off switch: `touch ~/.opt/maint/page-fixer/off`. Install: `scripts/configure/350-claude-fixer-install.sh`. → [requirements FR-FIX-01 to 05](REQUIREMENTS.md)
- **One alert channel.** A single Discord webhook with an operator `@ping` on `error` / `critical` levels (Notifiarr was retired 2026-05-10). → [FAQ §15](https://quadstronaut.seedbox.example.com/faq/#sec-discord)
- **Smoke test.** `scripts/smoke-test.sh` runs ~51 assertions across Prowlarr, *arr↔qBit, hardlinks, app liveness, and the maintenance system. Run after every tracked change. → [FAQ — what does smoke cover](https://quadstronaut.seedbox.example.com/faq/#q-smoke-buckets)
- **Resource viewer.** `scripts/qflix-top.sh` is an htop-style live view of how much CPU/RAM each QFlix component is using — in ratio to each other **and** to the rest of the shared Ultra.cc box. Runs unprivileged and `hidepid`-safe: "other tenants" is derived as box-total-minus-yours from `/proc/stat` + `/proc/meminfo`, never by snooping foreign processes. Processes are grouped by cgroup, so Plex's server + transcoder + plugins collapse into one line and sonarr/sonarr2 stay distinct. Your share is reported three ways — % of in-use CPU, whole-core equivalent, and % of all 128 cores — so the numbers reconcile instead of fighting each other. `--view app|role|both`, live keys `[a]/[r]/[b]/[+]/[-]/[q]`, or `--once` for a pipe-friendly snapshot. Lives in your seedbox `$HOME`.
- **QFlix Random Error Audit (REA).** Workstation-side second-opinion audit (`scripts/local-llm/qflix-rea.ps1` — tracked since 2026-09-27; Task Scheduler at `\QFlix-LLM\QFlix Random Error Audit`). **Weekly**, Mondays 12:00 workstation-local (after the 11:00–15:00 UTC Monday maintenance window, to catch what the maintenance broke; hourly retries until midnight until one run lands a verdict), after the SSH tunnel is up, it pulls 14 seedbox log surfaces (*arr logs, systemd journal errors, cron mail spool, maint pipeline, nginx errors, Plex errors, Kuma red-state, SABnzbd, Tdarr, Kometa, config-sync (buildarr/recyclarr/bazarr2), app extras (dash/newsletter/unpackerr), reaper daily log, VictoriaLogs aggregate) in **one SSH call** (widened from 7 to 14 sources 2026-07-25 — see CHANGELOG.md), then hands the consolidated blob to every code-capable Ollama model installed locally (auto-discovered via regex — `qwen3-coder:30b`, `qwen2.5-coder:7b`, `qwen3:8b` today). Models run sequentially, then a finding has to survive **four independent floors** before it reaches Discord — rebuilt 2026-09-02 after a measured 45 pages in 24h of which **2 were real** (operator: *"if I'm getting pinged 40+ times that's just noise, not a useful alert"*). (1) **Noise policy** — 39 enforced classes from `manifest/rea-noise-classes.yaml`, each carrying written evidence and a sibling shape that must still page. (2) **Ownership gate** — REA reads *logs*, which are history, while Kuma and the 44 canaries measure *live state*, so a connection failure whose target port resolves in `secrets/*.port` is held: that target has its own monitor and the page is a duplicate whether the monitor is green (already resolved) or red (already paged). REA's job is the **residue** — faults nothing else can see — and an unmanaged target still pages. (3) **Consensus floor** — findings merge on a collector-anchored *excerpt* key, never on the model-authored `signature` (models re-invent that hourly, so one bazarr line once paged as four), and a finding only one model flagged never pings. (4) **Cross-run page ledger** — a key that already paged stays quiet for 24h, so an unchanged fault cannot page 72 times over its 3-day freshness window; the stamp clears on recovery, making the cooldown per-*outage*. Every floor **fails open**, and every held finding is written to the audit log by rule id and counted on the daily heartbeat — which no longer titles itself "clean" when its only findings were already-paged repeats. **Since 2026-11-11 (QFLX-123) every completed weekly run posts exactly ONE `[WARN]` summary** (orange, operator @ping, never the red `[ALERT]`) to the QFlix alerts channel, clean or not: run time, the window covered (last 8 days = since the previous weekly run, including the Monday maintenance window), the finding count, one line per surviving finding, and `Not paged this week: N - <names>` counted on the box over the same SSH hop from `~/.opt/maint/weekly-events.jsonl` (non-member `notify()` calls, quiet paging #160) plus important DOWN beats on non-Discord monitors read-only from `kuma.db` (the Kuma auto-heal webhook has never delivered a POST, so those edges exist nowhere else) ("unknown" if it cannot be read; the summary still posts). It replaces the hourly-era per-finding page and daily "clean" heartbeat. A failure (Ollama down, SSH, all models no-op) on an attempt that still has an hourly retry is logged, not posted; only the last attempt of the week turns it into that week's one `[WARN]`. Spec: [`docs/superpowers/specs/2026-05-11-qflix-rea-design.md`](docs/superpowers/specs/2026-05-11-qflix-rea-design.md). Install: `scripts/local-llm/qflix-rea.ps1 -Install`. Not wired into Kuma — purely local set of eyes.
- **Log aggregation — VictoriaLogs on the seedbox.** Single Linux binary at `~/.apps/vlogs/bin/victoria-logs-prod`, storing 90 d of every managed app's logs at `~/.apps/vlogs/data/` (<512 MB RAM, indexed). Three user-systemd units: `victorialogs.service` (long-running server, bound loopback-only on `secrets/vlogs.port`), `qflix-vlogs-ingest.timer` (every 5 min, imports `scripts/mcp/logs.py` in-process and POSTs JSON-lines to `127.0.0.1:<vlogs.port>/insert/jsonline`), and `manitoba-maint-canary-vlogs-stall.timer` (every 15 min, detects server down or zero-ingest stalls). The MCP server (`scripts/local/qflix-mcp/qflix_mcp.py`) exposes two reads: `qflix_get_logs` (live SSH pull, narrow window) and `qflix_query_logs` (LogsQL against the persistent index via SSH-exec'd curl — e.g. `level:Error AND app:radarr`). Install: `scripts/configure/80-vlogs-install.sh`. Kuma monitors: `VictoriaLogs`, `Qflix VLogs Ingest`, `Canary VLogs Stall`. UI from workstation: `ssh -L $PORT:127.0.0.1:$PORT $SEEDBOX -N`, then `http://127.0.0.1:$PORT/select/vmui/`. Moved off the workstation 2026-05-14 to satisfy the autonomy mandate (workstation off ≠ logs lost).
- **📱 QFlix Heartbeat (phone).** Read-only Android dashboard on the operator's Pixel 6 (`apps/heartbeat-android/`, Kotlin/Compose, dark M3). One pull-to-refresh = one SSH exec of `scripts/mcp/app_status.py` over a dedicated ed25519 key whose `authorized_keys` entry is pinned to `command="…app_status.py",restrict` — the key **cannot** run anything else. Shows: disk/bandwidth quota bars (bandwidth is %-only — Ultra.cc exposes no GB figures), Kuma up/down + red details, live streams∶users fraction (fractional ⇒ multi-streamers), top-5 requesters + watch time (30 d), qBit/SAB queues + stuck items + recent auto-unsticks, and a derived alert banner (disk ≥80/90%, bandwidth low, Kuma reds, auto-heal failures, stuck >0). Install: `bash scripts/configure/74-heartbeat-status-install.sh` then `apps/heartbeat-android/provision.ps1` (moves the private key to the phone and deletes the box copy). Spec: [`docs/superpowers/specs/2026-07-15-heartbeat-android-design.md`](docs/superpowers/specs/2026-07-15-heartbeat-android-design.md).
- **Missing-content sweep + quality fallback.** `qflix-missing-search.timer` (daily 07:00) runs `arr-housekeeping.py` in Find-Missing mode across Sonarr/Sonarr2/Radarr/Radarr2 and re-searches anything the *arr stack has not downloaded. `qflix-quality-fallback.timer` (daily 07:30, 30 min after the sweep) runs `scripts/mcp/quality_fallback.py`: a movie still missing after 5 days gets demoted to a looser quality profile so *something* lands; day 10 loosens further; day 15 parks the item and pages the operator. Any successful grab at any fallback stage restores the original quality profile so the upgrader can improve it later. CAM/telesync/workprint are hard-banned in all profiles. TV gets no quality loosening: a day-5 Discord heads-up, then at day 30 the episode backs off (unmonitored, re-searched automatically at 14/28/56/112 days, never given up). Both timers are manifest cron entries with Kuma monitors.

### What's reachable without the SSH tunnel

| Surface | URL | Auth |
|---|---|---|
| Plex | `https://<fqdn>/web/` | Plex SSO |
| Seerr (requests) | `https://seerr-<fqdn>/` (its own vhost since 2026-09-15; `https://<fqdn>/seerr/` 301s there — the sub-path shim broke search/reload on phones) | Plex SSO |
| FAQ + tutorial | `https://<fqdn>/faq/` | none |
| qflix-dash (public board) | `https://<fqdn>/` | none |
| Tautulli (read-only stats) | `https://<fqdn>/tautulli/` | none |
| Listmonk archive | `https://<fqdn>/<slug>/` | none |
| Kuma status page | `https://uptimekuma-<fqdn>/status/public` | none |

Every *arr admin UI, Kuma admin, Listmonk admin, and qBittorrent live behind a workstation SSH tunnel and never touch the public surface. → [FAQ §7 for the tunnel setup](https://quadstronaut.seedbox.example.com/faq/#sec-tunnel)

---

## Where to dig in

- **End-user + contributor FAQ** → [quadstronaut.seedbox.example.com/faq/](https://quadstronaut.seedbox.example.com/faq/) — 18 sections, 70 Q&As. Covers requesting media, anime routing, why things disappear, the maintenance window, hardlinks, the top 10 recurring screw-ups, an emergency playbook, and a Nerd Corner that walks through every technology QFlix is built on. Source lives in [`scripts/data/qflix-faq.html`](scripts/data/qflix-faq.html).
- **What's installed where on the seedbox?** → [`inventory.md`](inventory.md) — the live source of truth, kept in sync with the manifest.
- **What apps exist?** → [`manifest/apps.yaml`](manifest/apps.yaml) — the single source of truth for health probes, monitors, recovery, and the upgrader.
- **Public status page** → [Uptime Kuma](https://uptimekuma-quadstronaut.seedbox.example.com/status/public) — every monitor, no login. User-facing incident notices are posted here.
- **Incident log** → [`docs/incidents.md`](docs/incidents.md) — operator-facing technical record of outages; the source of truth behind the status-page incidents.

## Local development

QFlix is a one-operator project, but the test suite is set up so a
contributor can run it from a fresh clone:

```bash
git clone https://github.com/Quadstronaut/QFlix.git && cd QFlix
bash tests/run.sh        # creates tests/.venv, installs pytest/pyyaml/requests/jinja2/tzdata,
                         # runs tests/unit/ — pure-Python, no SSH needed.
                         # The only entry point: bare `pytest` at repo root fails collection.
```

Live integration (smoke tests, canaries, anything under `scripts/install/`
and `scripts/configure/`) requires a populated `secrets/` directory —
see [`docs/secrets-convention.md`](docs/secrets-convention.md) for the
canonical file list. `scripts/bootstrap-discover.sh` SSHes into a live
seedbox and populates the local `secrets/` from existing app configs.

The MCP server (`scripts/local/qflix-mcp/`) is a separate workstation-side
piece — register it with Claude Code via
`scripts/local/qflix-mcp/install.ps1`. Build context: `docs/superpowers/specs/2026-05-12-qflix-mcp-design.md`.

<div align="center">
<sub><br><img src="Q.png" width="48" alt=""><br><b>QFlix</b> · single operator · single manifest · single window<br><sub><code>quadstronaut.seedbox.example.com</code></sub></sub>
</div>
