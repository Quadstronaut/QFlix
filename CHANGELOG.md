# Changelog

## 2026-12-31 - Member-name check reads every tracked file (QFLX-122)

The test that keeps member activity and public addresses out of the repository
read only `.json` and `.jsonl`. It now reads every tracked text file, and a
failure no longer prints what it found.

## 2026-12-30 - A page now starts Claude on the box (QFLX-139)

Every alert that pages the operator also opens a Claude job. Claude works from a
fixed list of actions, under spending limits and with an off switch, and reports
in the same channel. See FR-FIX-01 to 05 in `REQUIREMENTS.md`.

## 2026-12-30 - Cold start: self-heal waits for slow apps (QFLX-138)

After the provider resumed the slot, healthy slow apps were restarted and paged.
Recovery now gives a starting unit a grace time (default 600 s).

## 2026-12-30 - Member identity masked in collected logs (QFLX-137)

Names, e-mail addresses and public internet addresses are masked on the paths
that collect app logs.

## 2026-12-30 - Weekly log audit waits for the tunnel after a boot (QFLX-133)

The audit on the operator's PC no longer pages because the SSH tunnel was not up
yet just after a restart.

## 2026-12-11 - Audit Live heartbeat: same neighbour-disk quota failure (QFLX-132)

"QFlix Audit Live" went DOWN after the 2026-12-10 20:45Z run. The run itself
was healthy except L-06: it called a bare `quota -p`, the same call that broke
the quota canary (QFLX-131), got no line for our disk, marked L-06 unavailable
and, by design, pushed DOWN for partial coverage. Exit status was 0, so no
unit retry followed and the monitor stayed down until the next slot.

- **Fix.** L-06 now asks only for the filesystem that holds `$HOME`
  (`quota -w -p -f <mount>`) and keeps only that device's line.
- **Test.** A neighbour-disk I/O error with no line for our device reads as
  unavailable, never as another device's percentage.

## 2026-12-10 - Quota canary: a neighbour's failing disk no longer pages (QFLX-131)

The quota canary failed with `quota-parse-fail msg=no-dev-line-in-quota-output`
on 2026-12-10 (and for an hour on 2026-11-24). Our disk was healthy at 22% of
its limit. The box is a shared host: a bare `quota` call walks every quota
filesystem on it, and when another customer's disk answered with an
`Input/output error`, `quota` printed only that error and no line for ours.

- **Fix.** `quota.sh` now asks only for the filesystem that holds `$HOME`
  (`quota -w -p -f <mount>`) and keeps only the line of that device.
- **Named failure.** If `df` cannot name the home filesystem the canary says so
  (`df-could-not-name-the-home-filesystem`) and does not call `quota`.
- **Test.** `test_canary_quota_home_filesystem.py` runs the canary against a
  fake `quota` that fails the way the real one did. It fails on the old script.

## 2026-12-08 - Residual reviews: Discord reminder before a lapse (QFLX-95)

`R-TDARR-COTENANT-LOOPBACK` lapsed on 2026-12-04. The box audit failed four
daily runs and the `audit` check blocked every PR until the review was renewed
(#168). The five-day warning from QFLX-95 did print, but only in the audit's own
output and in the Kuma message of a monitor that was still UP, so nobody saw it.

- **Reminder.** The daily timer run now posts one Discord message with an
  operator @mention when the first failing run is 5 days away and again when it
  is tomorrow. It names each review and the date it starts failing. Operator
  decision, 2026-12-08.
- **Quiet paging is unchanged.** The reminder is posted by the audit script
  itself (`qflix-audit.py`, which runs from the git checkout), so no deployed
  file changes and `lib.notify` still pages only for member-facing monitors.
  Runs without `--push-kuma` (CI, hand-runs) never post.
- **Reviews renewed.** `R-TDARR-COTENANT-LOOPBACK`, `R2`, `R5` (#168), and `R4`
  early plus the docs-only row `R7` (#169).

## 2026-11-26 - Weekly audit: held finding dismissed, roll-up headline fixed (QFLX-126)

The held single-model finding (radarr http2-stream-reset) is the same vendor-feed
poll (ServerSideNotificationService, radarr.servarr.com) failing with an HTTP/2
INTERNAL_ERROR instead of a timeout. Harmless, and it never paged. The weekly
roll-up keeps only the first line of each notification, so every arr-unstick
sweep showed as a bare "arr-unstick swept:". That first line now carries the
count and the reasons.

## 2026-11-24 - Weekly audit follow-through: one false page, twelve confirmed fixes (QFLX-126)

The 2026-11-23 weekly audit paged one finding, Radarr "Failed to retrieve
notifications". It is harmless: Radarr polling its vendor's announcement feed,
which fails on the vendor's side a few times a day. A verified audit pass of the
automation ran alongside it. Each finding below was confirmed three ways before
it was fixed, and each fix ships with a test.

- **The page itself.** The log-store source strips the logger name, so the
  existing rule could not match. New rule `arr-cloud-news-fetch-bare` claims
  the excerpt only when it is that one message and nothing else.
- **Weekly summary.** Adds "Currently DOWN (not paged)" from Kuma state, so a
  monitor red for more than seven days no longer reads "0 ... Clean". Routine
  info notices are one number, not twelve names.
- **Failed weekly post.** `discord_post_failed` no longer settles the week; the
  hourly retry posts again. `rea-liveness` reds (`rea-summary-undelivered`)
  when the failure still stands after 12 hours.
- **Secrets in the shared temp dir.** Three canaries wrote a live qBittorrent
  session cookie and queue files to the box's shared tmpfs, world-readable.
  They now use a private `mktemp` dir under `~/.opt/maint`, umask 077. The five
  *arr installers set a private `TMPDIR` so backup staging stays out of it too.
- **Reaper.** P-4 keeps a series record that still has wanted or in-flight
  episodes. An unreadable exclude file aborts the run. A movie Radarr cannot
  vouch for is withheld. Seerr reconciliation refuses over 25 rows
  (`QFLIX_REAPER_SEERR_MAX_ROWS`) and keeps a movie Radarr is still searching for.
- **unstick.** Download-client categories map to their *arr (`tv-sonarr`,
  `sonarr-anime`, `radarr-anime`); any other category is refused, not deleted.
- **arr-housekeeping.** When one *arr has 5 or more downloads past the import
  grace at once (`ARR_IMPORT_SYSTEMIC_MIN`), import-mode delete, blocklist and
  park are held and reported instead of run.
- **Remux janitors.** Re-stat before the replace; a file that changed or
  vanished during the remux is skipped, not overwritten or recreated.
- **Entitlement oracle.** New row 2a pages a payer the service has forgotten
  even while another payer is entitled, unless the gate already reduced them.
- **app_status.** The per-member `top5` section is opt-in, so the bare run (the
  legacy Heartbeat key's forced command) no longer returns it.
- **audit-live.** Moved from :15 to :45 to sit clear of Kuma's nightly push
  stall, with a 15-minute retry (twice per slot).

Box steps (env files, leftover temp files) and the operator's decisions
(rotating the exposed secrets, the legacy phone key) are on the ticket.

## 2026-11-19 - QFlix mail goes only to entitled members (QFLX-125)

The Listmonk Subscribers list held 17 records (12 confirmed) while only about
five people are active members. The nightly `listmonk-sync.py` added every Plex
friend and Seerr user and never removed anyone, so de-entitled and never-paid
accounts kept receiving the digest and maintenance notices.

- **Fix.** `qflix-entitlement.py` now ends each armed run by reconciling the
  list from its own plans (`lib/mail_members.py`): entitled or exempt share
  accounts stay, everyone else is unsubscribed from the list (never deleted,
  never blocklisted), re-entitled members are re-added. Fails closed, sends
  nothing, logs counts only, backs up before any change. Optional
  `secrets/mail-allowlist.txt` (household ids) restricts recipients to the
  operator's named list; while it disagrees with the gate the sync only removes.
- **`listmonk-sync.py`** only subscribes people in the gate's snapshot
  (`~/.opt/maint/entitlement/mail-eligible.json`) and aborts if it is missing or
  older than 48h.
- Mail transport (Gmail SMTP) is unchanged.

## 2026-11-03 - MP4s keep their container; Verity un-parked, Kuma 126 green (QFLX-97)

`Canary Tdarr Transcode Error` (Kuma 126) had been red for ~167h on one file,
`Verity (2026) WEBDL-1080p.mp4`. The file and the canary were fine; the flow was
wrong.

- **Cause.** Both ffmpeg paths in `qflix-direct-play-fix` ended in an
  unconditional `Set Container mkv`, with every source stream copied. Matroska
  cannot hold `mov_text` subtitles or the MP4 chapter text track (`bin_data`),
  so the muxer aborted: `[matroska] Subtitle codec 94213 is not supported`.
  Verity was the only one of the library's MP4s with non-AAC audio (EAC3), so
  it was the only one that ever reached ffmpeg.
- **Fix.** New `checkFileExtension` gates `qfxCheckMp4Audio` / `qfxCheckMp4Video`
  ("mp4") between Ensure-AAC and Set-Container. An MP4 goes straight to Execute
  and keeps its own container, gaining only the AAC track (or the h264 re-encode
  on the video path). Every other container takes the old mkv path unchanged.
  `forceConform` was rejected: it would have deleted all 36 subtitle tracks.
  Pinned by `tests/unit/test_tdarr_flow_mp4_keep_container.py`.
- **Proof before the real file.** A harness ran Tdarr's own installed plugin JS
  and ffmpeg 5.0.1 over the flow graph on a 60s clip cut from Verity with the
  same 40-stream layout. The old flow reproduced the matroska error. The new flow
  returned every source stream plus AAC. A 10s HEVC MP4 took the video path and
  stayed MP4 (h264 High@4.1, yuv420p). An MKV control still went to mkv.
- **Live.** The flow was pushed through Tdarr's `cruddb` API (in memory) and
  `50b`'s `ensure_flow` (on disk plus the sidecar). The repo, memory, disk and
  sidecar are byte-identical, with no restart. A verified backup was taken.
  Plex and Tautulli showed 0 sessions. Only Verity was requeued, and it took
  `.. qfxEnsureAacAudio > qfxCheckMp4Audio > qfxExecuteAudio > qfxReplace` in
  3m45s.
- **Result.** Before: 40 streams (h264, eac3 5.1, 36 mov_text, bin_data chapter
  track, mjpeg cover), 8,909,853,470 B. After: all 40 still present, with every
  subtitle language in order, plus `aac` 2.0 128k, plus a regenerated chapter
  track, 9,027,303,132 B. Duration is identical (7256.834s) and the 9 chapters
  are identical. Plex re-analysed it as mp4, h264, eac3+aac, with 36 subtitles
  and 9 chapters, and its decision is `directplay`. Kuma 126 went green on a
  manual canary run (0 parked beyond 48h).
- **Known side effect.** ffmpeg writes a fresh chapter track from the parsed
  chapters and keeps the original as a plain data stream (re-tagged `gpmd`). The
  output therefore has one extra data stream. Plex ignores data streams.
- **Other MP4s.** All 14 MP4 records were dry-run through the old and new flows
  with the real plugins. The 12 h264+AAC files route identically and never reach
  ffmpeg (`qfxCheckAac > qfxReplace`). Verity now does the same, so there is no
  re-process loop.
- **`Primetime (2026) WEBDL-1080p.mp4`** arrived about 1h before the deploy
  with the same shape and hit the old flow. It was fixed the same way, on the
  operator's instruction, with the same safeguards: probe recorded, verified
  backup, 0 sessions, one-file requeue, and the same node trail. Before: 5
  streams (h264, eac3 5.1, 2 mov_text, mjpeg cover), 8,440,657,046 B, 6589.44s.
  After: all 5 plus `aac` 2.0, 8,544,683,234 B, and the same duration. Plex
  reports `directplay`. The canary now shows 0 Transcode-error records in total.
- **Review fix: not every MP4 stream copies back into MP4.** Tdarr's ffmpeg
  5.0.1 refuses `flac` and `truehd` in MP4 as experimental (Execute never passes
  `-strict -2`) and has no MP4 tag for `pcm_*`. Such MP4s exited 1 on the
  keep-container path, where the old mkv path exited 0. A second gate on each path
  (`qfxCheckNoMp4CopyAudio` / `qfxCheckNoMp4CopyVideo`, audio `codec_name`
  includes `flac,truehd,pcm_`) sends them back to mkv.
  - **Measured:** I generated MP4s on the box and ran them through Tdarr's own
    plugins and ffmpeg. aac, ac3, eac3, mp3, mp2, opus, vorbis, dts and alac copy
    into MP4 cleanly. flac, truehd, pcm_s16le and pcm_s24le now take mkv and exit
    0, the same as the old flow. An HEVC+FLAC MP4 takes the mkv video path.
  - **Known limit:** an MP4 that carries one of those codecs *and* mov_text
    cannot be remuxed into either container without dropping a stream, and it
    still fails. It failed the same way before QFLX-97.
  - **Wording:** the earlier claim that keep-container "cannot fail where mkv
    did" was wrong and is corrected in the flow description and the test
    docstring.
  - **Live:** deployed the same way, with repo, memory and disk identical. All 14
    MP4 records route identically under both flow versions, so no live file is
    affected.
- **Rollback.** Revert the commit and redeploy master's flow JSON the same way
  (`cruddb` update, then `ensure_flow`). The files need no rollback, since they
  only gained a stream.

## 2026-11-03 - Plex decision canary reads a log with binary bytes in it (QFLX-97)

`Canary Plex Decision Stable File` had been red since 2026-11-02T14:35Z as
`plex-log-unparseable`, and Plex was fine. Line 43 of `Plex Media Server.log` is
an "Error parsing HTTP request" line carrying raw request bytes. One such byte
makes GNU grep treat the whole file as binary and print only "binary file
matches".

- **Probe 0** (`grep -oE` for the newest timestamp) found nothing, which is the
  red.
- **Probe 1** (`grep -F` for decision failures) was the worse half. It would have
  fed that notice to the loop instead of the failure lines, so a real finding
  would have read as `seen=0` and a clean PASS.

Both reads now use `grep -a`. New tests splice a binary line into the fixture
log. They check that the freshness probe still passes, that a stable unplayable
file still reds through the binary line, and that every `grep` of `$LOG` carries
`-a`. All three fail on the old script.
## 2026-11-03 - Only our uid can reach Tdarr (QFLX-97)

QFLX-96 took Tdarr off the internet, but `127.0.0.1` on this slot is shared by
every tenant (one network namespace, ~150 listening uids), and Tdarr 2.17.01
has no working auth: whoever connects can rewrite its DB and reach its plugin
and ffmpeg-argv routes as our uid. Cut over live at 06:44 UTC with one Tdarr
restart at 0 busy workers (after the Verity requeue finished).

- **Tdarr has no TCP port.** `50a` now makes it listen on
  `/run/user/<uid>/qflix-tdarr/tdarr.sock` (dir 0700, ownership checked, stale
  socket cleared) and keeps reporting `remoteAddress 127.0.0.1`, which nodeRelay
  stores on the node record. It migrates a QFLX-96-patched `servers.js` in place.
- **uid relay.** New `scripts/ops/tdarr-uid-relay.py` serves
  `127.0.0.1:<serverPort>` and forwards a connection only when
  `NETLINK_SOCK_DIAG` (exact 4-tuple lookup of the peer socket, reply verified)
  says it belongs to our uid. Any lookup error is a refusal. It reads nothing
  from a client before deciding. Tdarr Node, the pusher probe and every API
  script keep the same address and need no changes.
- **The port is never free.** `tdarr-uid-relay.socket` holds it in the systemd
  user manager, so a relay crash or restart queues connections instead of
  leaving the port for a co-tenant to bind and impersonate the server to our
  Node. Measured live: during a relay restart, no 100 ms sample saw the port
  without a listener.
- **Install and upgrade reproduce it.** New `50d-tdarr-uid-relay.sh` (refuses
  relay code whose `--selftest` fails on the box, backs up what it replaces,
  adds dependency drop-ins to both Tdarr units). `50-tdarr-install.sh` calls it and
  hands the port over with stop Tdarr, start socket, start Tdarr. The
  tdarr-server `zip_swap` post steps are now 50a, then start socket + service.
- **Heal the right thing.** `heartbeat-tdarr-server.sh` probes Tdarr on its
  socket and restarts only the relay when Tdarr is up but the relay is not;
  previously a relay outage would have looked like Tdarr down and cost
  in-flight transcodes. `tdarr-port-drain.sh` drains the unix socket (the
  relay owns the TCP port for good).
- **Watched.** Canary `tdarr-loopback-bind` (still hourly at :55: every
  15-minute phase collides with an hourly timer) now asserts the port's only
  holder is the relay, that the socket unit holds the exact address, that no
  Tdarr process owns any TCP listener, the 0700 dir, both markers, and the
  running relay's heartbeat (fresh, unit MainPID, allows only our uid, own
  kernel-lookup selftest passing, code matches disk), plus the on-disk
  `--selftest`. A dead relay also reds the per-minute "Tdarr" monitor, whose
  probe goes through it. Smoke `tdarr-loopback-bound` asserts the same model;
  new `tdarr-relay-uid-gate`.

- **The Node never serves a squatter.** It `Requires=` the socket unit (PR #131
  review): if a co-tenant binds the port first, the socket fails and the Node
  does not start, instead of starting beside the squatter and running their
  flows as our uid, as the first draft's `Wants=` allowed.

Residual R-TDARR-COTENANT-LOOPBACK is narrowed, not closed: a co-tenant who
binds the port before our socket (boot, or the installer handover) can hold it
and cause an outage that our API scripts talk into; plus relay DoS and
same-uid trust.

## 2026-11-02 - Tdarr is off the internet; its tunnel works (QFLX-96)

Tdarr 2.17.01 has no working auth, and it was reachable two ways without a
login: the `/tdarr/` nginx route, and the raw port on the box's public address.
Both closed live, with one Tdarr restart while no worker was busy.

- **Route retired.** `proxy.d/tdarr.conf` moved aside and nginx reloaded. Its
  comment said the parent server block enforced `auth_basic`; nothing did. The
  installer now retires the fragment instead of writing it.
- **Loopback bind.** `listen(port, cb)` passes no host, so `serverIP` and the
  unit's `HOST=` never bound anything. New `50a-tdarr-server-loopback.py` patches
  `srcug/api/servers.js`, marker-guarded and all-or-nothing, in the same way as
  the existing `worker1.js` patch. Hardcoded so a rewritten config fails closed.
- **Tunnel loop.** Any `Host` containing `serverPort` was redirected to
  `webUIPort`, and this box pins the two equal, so a tunnel looped on every path
  outside `api/v2`. The same patch gates the redirect on the ports differing.
- **Installer verify fails closed** on a public 200 or a non-loopback bind. Smoke
  gains `tdarr-loopback-bound` and `tdarr-no-public-route`.
- **Docs:** the claim that the outer nginx applies htpasswd was false and is
  corrected. Each route is only as private as the app behind it.

- **UI panels fill (2026-11-03).** The `/webui` socket.io namespace lived on a
  second server bound to `webUIPort`, which never listens while it equals
  `serverPort` (a swallowed `EADDRINUSE` on 18 of 18 starts since 2026-08-20,
  before and after the loopback patch). The browser got `Invalid namespace`, so
  Nodes, OS Mem, Libraries and Flows were empty. 50a's fourth edit, in
  `srcug/api/mainApi.js`, registers `/webui` on the one listener when the ports
  are equal. Applied live with one Tdarr restart at 0 busy workers; the node
  re-registered and a browser over the tunnel shows every panel. Smoke gains
  `tdarr-webui-namespace`, a real socket.io handshake: nothing spoke socket.io
  before, which is how this survived.
- **Upgrades keep the patch.** The tdarr-server `zip_swap` unzipped the vendor
  files and restarted with no re-patch, while its loopback health probe passed
  on a wildcard bind. 50a is now its post step (shipped by 240), and a refusal
  stops the upgrade before the restart.
- **A scheduled bind watcher.** New hourly canary `tdarr-loopback-bind` (Kuma
  "Canary Tdarr Loopback Bind") asserts the live listener is `127.0.0.1` only
  and servers.js still carries the patch. Every other Tdarr probe asks over
  loopback, which a wildcard listener also answers, so a revert stayed green
  until someone ran smoke by hand. Ships with the next 240 deploy.
- **Installer verify polls the bind** for up to 180s instead of sampling once
  ~15s after the restart (starts here have taken 52-124s), and says "not
  listening" apart from "listening on the wrong address".

Loopback is shared with other tenants on this slot: see residual
R-TDARR-COTENANT-LOOPBACK.

## 2026-10-10 - Postgres goes native by dump/restore; the upgrade child is retired (QFLX-37)

**UCC divorce A13.** `scripts/configure/312-native-postgres-install.sh` moves
listmonk's database off the container onto `qflix-postgres.service`: the PGDG
trixie debs of exactly the container's build (`17.11-1.pgdg13+2`, read from the
container postmaster's `PG_VERSION` env because `app-postgres` has no `version`
verb), both sha256-pinned, `dpkg-deb -x` into `~/.apps/pg-native/bin/<ver>`, a
fresh C.UTF-8 cluster in `~/.apps/pg-native/data`. Inert without `--execute`.

- **Data is copied, never used in place.** `pg_dumpall --globals-only` (roles +
  SCRAM verifiers; the bootstrap `CREATE ROLE` is filtered) + `pg_dump -Fc` of
  every database, per-table row counts and sequence values before and after the
  dump (equal = no writer left) and after the restore (equal = nothing lost).
  The UCC data dir is never opened: rollback restores nothing.
- **The writers stop first:** listmonk.service, plus the heartbeat-listmonk and
  listmonk-sync crontab lines (held with a marker, released verbatim). Refused
  within 24h of the Monday 15:00 UTC newsletter or while a campaign runs.
- Restore runs socket-only; the unit then binds exactly the recorded listen set
  (all three addresses; a wildcard is refused). Every TCP client, loopback
  included, needs the password (shared slot).
- `--prove`: the same restore into a scratch cluster on a free loopback port,
  its listmonk db sanitized (SMTP, messengers, bounce mailboxes off; nothing
  running/scheduled; zero asserted), a scratch listmonk reads `/api/campaigns`.
- `--rollback` keeps any post-cutover native writes as `-Fc` dumps before it
  stops the unit, then returns to UCC.
- `native.sh`: db-family units stop with `KillSignal=SIGINT` + `KillMode=mixed`
  (postgres FAST shutdown; SIGTERM is SMART and waits for listmonk's pool).
- `appctl version` reads the manifest `native_dir` (postgres: `pg-native`).
- lifecycle `tarball_swap` unpacks a `.deb` with `dpkg-deb -x`; the postgres
  upgrade block is minor-only (`version_pin.max: 17.999`).
- **`scripts/maint/ucc-postgres-upgrade.sh` is retired** (it passed the listmonk
  DB password in argv, F-23). `app-upgrade-all.sh` never upgrades postgres
  through `app-postgres` again, whatever the manifest, `--include` or `--only`
  say; 240 deletes a deployed copy.

## 2026-10-10 - unpackerr.conf [[general]] trap guard + log-behind-journal detector (QFLX-46)

**unpackerr.log sat dark 5 days (2026-10-05) because a panel regenerate wrapped
the general keys in `[[general]]`, which unpackerr ignores (log_file included).**

- `lib/unpackerr_conf.py check`: rejects a `[[general]]`/`[general]` header, a
  non-top-level or missing `log_file`, a surviving `{{X}}`, invalid TOML.
  `31-unpackerr.sh` runs it on the rendered config and refuses to push on failure.
- `unpackerr.conf.tmpl` updated to the live shape: `protocols = "torrent,usenet"`
  and the SABnzbd complete-dir paths (`{{SAB_COMPLETE}}`, secret `sabnzbd.complete`).
  No secrets in the file. journald keeps its copy (unpackerr logs to both).
- `stale-log-watchdog.sh` unpackerr leg (no new timer): reds when unpackerr.log
  mtime is > 2h behind the newest journald unpackerr line, or the conf carries a
  `[[general]]` header. No journal line (UCC era) passes.
- Note: the UCC divorce spec 5.x row 1 says "keeping the `[[general]]` TOML
  shape"; that is wrong, the shape is what silences the log.

## 2026-10-09 - Runtime parity detector + swap state (QFLX-20, UCC divorce F5)

**A woken dormant container (or a second runtime) would have run up to 6h
before the audit-live timer saw it, and "deploy-drift green" held even if a
manifest flip was never deployed.** Ships before swap #1; nothing is converted
yet, so every new check is a no-op on the live stack.

- `lib/runtime_parity.py`, called from the per-minute pusher (no new timer or
  monitor): woken-container (cgroup-scoped), two process trees (`pgrep -u
  <uid>` on the unit ExecStart), port owner != unit MainPID. A violation pushes
  DOWN and never auto-restarts the unit. Fails open if a predicate cannot run.
- `health.require_unit_active: true`: a probe that answers 200 while the unit is
  inactive is red. `swap_state: pending-swap` (manifest) switches it off and
  makes `appctl` dispatch the app as the UCC app it still is.
- `lib/swapstate.py` + `scripts/ops/qflix-listen-set.sh`: per-slug listen set,
  ucc version, swap date, soak_until, rollback_window under flock.
- audit-live leg L-08: only the listen-set diff vs the recorded set.
- `deploy-drift` also compares the deployed `apps.yaml`, `jobs.yaml`,
  `~/bin/appctl` and owned user units with the commit (`lib/deploy_parity.py`).

## 2026-10-09 - Nothing wakes a dormant UCC app (QFLX-17, UCC divorce F2)

**A converted app keeps its `~/.apps/<slug>` dir and its dormant `app-<slug>`
wrapper, so three things would have restarted the old container next to the
native unit:** the Monday sweep (it walks `~/.apps`), the 5-minute UCC gate
probe (`app-<probe_app> start`, falling back to `sonarr` on any secret read
error), and `31-unpackerr.sh` (`restart || start`).

- New `scripts/maint/lib/ucc_skip.py` derives, from the deployed manifest,
  every slug whose class is not `ucc` or that has `ucc_dormant` (fails closed
  on any non-false value). Never restated by hand.
- `app-upgrade-all.sh` generates that list every run, checks it before
  touching `app-<slug>`, ignores `--include`/`--only` for it, prints it as
  `generated_skip=` (dry-run too), and fails closed (exit 2 + warning) when it
  cannot be generated. 240 stages the module and prints the list at deploy.
- `lib/ucc.py`: `_DEFAULT_PROBE_APP` is now `plex`; the probe refuses
  (probe-error, no subprocess) any slug that is not an active ucc app.
- `lib/lifecycle.py`: a `ucc_dormant` app refuses start/restart/ucc_update;
  only `stop` reaches it. `31-unpackerr.sh` asks the manifest first.

## 2026-10-02 - Postgres was skipped until UCC locked it out

**`app-upgrade-all.sh` had `postgres` in `DEFAULT_SKIP`, so the weekly
in-window sweep never upgraded it.** It aged until UCC gated `app-postgres
start/restart` behind "older build ... Upgrade & Repair" (exit 2). On
2026-10-01 postgres stopped, could not be restarted, and listmonk crash-looped
for two days. The skip list was the root gap; the recovery pager (#4) only
made the symptom legible.

**Postgres now upgrades every window, FIRST, through a dedicated child:
`scripts/maint/ucc-postgres-upgrade.sh`.** It reads the password from
listmonk's `config.toml` `[db]` table (pure bash; a single-line basic or
literal string, nothing else), tarballs `~/.apps/postgres` to
`~/.apps/backup/qflix-postgres-<UTC>.tar.gz` (0600, newest 2 kept, UCC `*.zip`
untouched), runs `app-postgres upgrade -p <pw>` so the password is NOT rotated
(never `-n`: UCC's own pre-upgrade backup is always kept, even under
`--no-backup`), then proves health after every attempt: checkpointer process +
TCP on the `[db]` port, then listmonk HTTP 200 with at most ONE
`systemctl --user restart listmonk.service`. Postgres itself is never
stopped or restarted - that is the verb UCC gates.

**A skip is a failure.** An unreadable/ambiguous password or a failed backup
fails closed (app-postgres is never invoked) and reports
`postgres: skipped: fail-closed <reason>`, counts as failed, pages at warning
and exits 1. A silent skip is exactly the gap being closed.

**The password never leaves the child.** UCC's CLI echoes it in plaintext
JSON; raw output is never printed, only an rc/older-build classifier leaves,
and the last 20 redacted lines go to `~/.opt/maint/postgres-upgrade.log`
(0600). `app-upgrade-all.sh` also redacts JSON `"password"` values from every
app's failure line before stdout, notify and RESULTS. The postgres child
itself never notifies in dry-run.

**One run at a time (round 2).** The child takes `flock -n` on fd 9 over
`~/.opt/maint/ucc-postgres-upgrade.lock` (0600, never deleted) BEFORE it reads
the password, live and dry-run, and holds it through the health checks. Held
elsewhere is `skipped:locked`, no flock binary or unopenable lockfile is
`skipped:no_lock`; both fail closed (exit 3, loud in the sweep). fd 9 is
deliberately inherited by `app-postgres`, so an orphaned upgrade keeps the
lock. Archives are `mktemp`-named
(`qflix-postgres-<UTC>-<pid>-<rand>.tar.gz`, 0600 from creation) so two runs in
the same second cannot clobber each other; retention runs only under the lock,
only after this run's own backup succeeded, never touches the current archive
or any file whose mtime is not older than the run's start (in-flight or
clock-skewed), and keeps `PG_BACKUP_KEEP` (default 2) including the new one.

**Budgets and kill semantics.** The tar runs under `timeout -k 10
$PG_BACKUP_TIMEOUT` (default 10m; timeout or failure removes the run's own
archive, `skipped:backup_failed`, no upgrade). The upgrade runs under
`timeout -k 30 $PG_UPGRADE_TIMEOUT` (default 8m). The parent wraps the child in
`timeout -k $PG_OUTER_KILL_GRACE_S` (default 90) of OUTER = backup + upgrade +
`PG_HEALTH_TIMEOUT_S` + `LISTMONK_HEALTH_TIMEOUT_S` + 60 (about 24 min at
defaults); `PG_OUTER_TIMEOUT_S` and `PG_OUTER_KILL_GRACE_S` are test seams. The
child traps TERM/INT/HUP and runs tar and the upgrade as background jobs +
`wait` so the trap fires promptly: it TERMs the inner `timeout` (forwarded to
app-postgres's process group, KILL after 30 s), waits up to 35 s, probes
postgres, sends an error notify naming its state, and ends with
`RESULT=error:interrupted`. After any outer 124/137 the parent runs its OWN
uid-scoped postgres probe (checkpointer + TCP on the `[db]` port parsed from
config.toml, never the password) and prints `postgres probe after outer
timeout: ok|down`; down forces `error: postgres_unhealthy_after_timeout` and an
error-level summary. **Bounded residual:** a child SIGKILLed by the outer `-k`
can leave `app-postgres` orphaned; it is in its own process group under the
inner `timeout -k 30`, so it cannot outlive `PG_UPGRADE_TIMEOUT` + 30 s, and it
holds the lock meanwhile.

**Contracts hardened.** Every child invocation except `--help` ends with a
`RESULT=` line (an EXIT trap emits `error:internal`; never exit 2, never
`FATAL`); the parent only believes tokens on a strict whitelist, anything else
is `error: postgres_no_result`. All env knobs (both scripts, including
`MANITOBA_UPGRADE_BUDGET_S`) are regex-validated before any arithmetic and fall
back to their defaults, so `a[$(cmd)]`-style values can never execute. `PW` is
unset on entry and never exported (not in `app-postgres`'s environment).
Redaction also masks the JSON-escaped and slash-escaped forms of the password.
Health pgreps are scoped to our uid. The dry-run summary notify is unchanged
from master.

**Known residual:** `app-postgres` accepts the password only as an argv flag,
so it is visible in `/proc/<pid>/cmdline` (`ps`) to other tenants of the shared
host for the upgrade's duration (<= `PG_UPGRADE_TIMEOUT` + 30 s). UCC offers no
stdin/env alternative. The QFlix tarball of a live data dir is not
crash-atomic; UCC's own backup is the primary restore point. Restore is an
operator step: stop nothing, untar over `~/.apps/postgres` per UCC docs
(`tar -xzf ~/.apps/backup/qflix-postgres-<ts>-<pid>-<rand>.tar.gz -C ~/.apps`).

## 2026-09-17 - The re-grab loop, and the second destructive actor nobody was counting

**200 blocklist adds across 54 episodes in seven days. Worst single episode:
13. Top eight episodes: 81 of the 200.** `arr-housekeeping.py --unstick` ran
hourly, found a stuck release, deleted and blocklisted it, and the *arr grabbed
the next one - which stalled the same way. The sweep could not see the loop
because its only memory was keyed by the **qBittorrent download hash**, and
every re-grab is a new hash. It was, by construction, incapable of noticing it
had done this before.

**`scripts/maint/lib/regrab_ledger.py`** is the missing memory, keyed on the
thing that does *not* change across re-grabs: `(instance, series, episodes)` /
`(instance, movie)`. At **3 blocklist adds in 24 h** (both env knobs) the item
is **PARKED**.

**A park is an UNMONITOR WRITE, not a query parameter.** The obvious fix -
`skipRedownload=true` on the DELETE - was *measured not to work on this box*:
`autoRedownloadFailed=true` is set on all four instances, and the 2026-08-20
remediation recorded a replacement grab **sixteen seconds** after the failure
event, with `skipRedownload=true` sent. So the park is `PUT /episode/monitor`
or `PUT /movie/editor` with `monitored:false`, issued **before** the DELETE and
**gated on its return code** - an unmonitored episode cannot be auto-searched
by `autoRedownloadFailed`, by RSS, or by `MissingEpisodeSearch`. A failed
unmonitor means no delete and no blocklist at all that sweep. Parks clear
themselves when the episode/movie has a file or is monitored again, and each
one pages **exactly once**.

**New stall mode `poison-executable-payload`**, a *strict subset* of
`completed-not-imported` with a **0 h** grace: a `statusMessages` line naming
both an executable-file rejection and an executable extension, both **in the
same string**. The release title is not an input, so a release literally named
`*.exe.1080p` cannot match. The importer has already made a terminal decision;
six more hours cannot change it. The notification names the mode, so the
operator reads *why*.

**And the canary that was named after the action was watching one actor.**
`unstick-rate.sh` counted `qflix-collect.py -> unstick.py` via its events
JSONL. `arr-housekeeping.py --unstick` makes the **identical** destructive call,
**hourly**, up to ten per run, and writes no events file - completely invisible
to it. Closed with an **additive sub-check on the same script, the same timer
and the same "Canary Unstick Rate" monitor**: no new timer, no new canary, no
new monitor, no `manifest/jobs.yaml` change. It counts the **parked
population** and fails at 10; it is **deliberately not blended** into the
existing WARN=3/FAIL=5 daily counters, which were calibrated for one
daily-capped actor and would red permanently - and a permanently red monitor
gets muted, which is worse than the blind spot. An **absent ledger passes**
(cold start is the normal state, possibly for months); a ledger that **exists
and will not parse** exits 2.

The ledger **fails open** on every path - missing, empty, truncated, non-JSON,
non-dict, unwritable state dir - each proven by its own test. A corrupt ledger
degrades this build to exactly the pre-guard sweep; the only thing it can do is
decline to park. `--dry-run` now issues zero PUTs, zero DELETEs, **zero Discord
posts** (it used to post the "DRY ..." summary to the live channel) and never
writes the ledger.

## 2026-09-15 - Per-file retention, English-default audio, and the pings that were not alerts

Three deliverables, each built, adversarially reviewed for three rounds (every
finding fixed with a regression test, never argued away), merged through
green CI and promoted to the box the same night. Plus the noise the operator
had been paged with while they waited.

### 1. The reaper grades FILES now (PRs #24, #27)

`qflix-reaper` deleted Futurama seventy minutes after it was requested
(2026-09-12) because it graded the Plex *container* `addedAt` - a clock the
metadata agent can back-date - and on 2026-09-14 it did the same to Mob
Psycho 100 and two anime films. The unit of retention is now the **episode
file / movie file**: 45 days from the Plex **leaf** `addedAt`, corroborated by
the *arr's `dateAdded` (the newer wins; container clock and mtime are rejected).
Deleting a file unmonitors every episode on it in the same step (a monitored
episode with no file is in `wanted/missing` and gets re-grabbed within the
hour - proven live, not assumed). A series *record* is removed only when the
show has ended AND holds zero files AND is not `permanent`-tagged, sharing the
`--max-items` budget with file deletes and recorded in the manifest's
`series_removals[]`; the Plex show item is then deleted directly, because a
folder Sonarr removed is never re-scanned and refresh+emptyTrash left a ghost
with five leaves. Any `/tag` doubt refuses every record removal for that
instance (fail closed, loud, partial). `MIN_FILE_AGE_FLOOR_DAYS = 45` is a
raise-only clamp - the exact defect the previous attempt shipped with a test
that only pinned `0.0`. Seerr reconciliation now sweeps every status and clears
stuck DELETED seasons, which is why Law & Order S3/S4 became requestable
again. `qflix-permanent.py` manages the tag (`--auto` = every continuing
series) and is finally staged by the installer.

### 2. English is the default audio (PRs #25, #29)

`audio-disposition-janitor` gained the `foreign_default` class (every default
tagged non-English while an English track exists - Futurama S1 shipped
German-first) and a mixed-defaults leg (English and foreign both flagged, as
Akira imported tonight; Plex tie-breaks to the lower index and played
Japanese). Anime and Anime Movies are excluded structurally, untagged defaults
and commentary tracks are never chosen, `dual_default` became language-aware,
and `-disposition` is rebuilt from each stream's existing flags because ffmpeg
replaces the whole bitmask - the old bare `default`/`0` literal silently
stripped `original`/`comment` on every touched stream. Refusals are named in
the JSON and log; hardlink detaches are counted. No track stripping (deferred).

### 3. A canary that asserts what the reaper acts on (PR #26)

`seerr-arr-parity` (hourly, `:46`, report-only): a Seerr season at
AVAILABLE/DELETED while Sonarr holds zero files is STRANDED, an id absent from
every *arr is ORPHAN; two-run gate, 26 h grace, every skip counted and named,
CANNOT-ASSERT on unreachable sources, persistent per-title lookup failures,
persistent tvdbId collisions or an untrackable corrupt state - but a confirmed
finding always outranks an escalation. Its live run found sonarr2 legitimately
empty, so one empty instance is a counted skip, not a page. A new wiring test
ratchets OnCalendar minute collisions across the fleet.

### 4. Only actual alerts (PRs #23, #28)

Three REA noise classes for lines censused across every retained PMS rotation
(the `downloadContainer ... found html` vanished-item burst paged six times in
a day under three signatures). The cross-run page ledger now merges a
differently-trimmed excerpt of an already-paged line, but only when the
shorter key is most of the longer one - a different fault that quotes an old
one still pages - and a multi-line excerpt is noise only if every line is
claimed. The hourly `Snapshot NN.json ... 0 actions` Discord message is gone;
Discord hears a cycle that acted or a fired SAB breaker. REA's task limit is
30 min (runs measured at ~22). And the flaky `test_webhook_in_flight_cap`
was a real race: `state.record()` is a whole-file read-modify-write called
from the webhook's handler threads and the pusher at once - now locked.

Live proof: The Simpsons S37 requested through Seerr at 00:40Z had 13/15
episodes in Plex by 00:55Z; Akira (1988) was in Plex by 00:52Z.

### 5. Same night, after the operator's phone (PRs #31-#35)

- **Seerr has no base-path support.** Reproduced with Playwright at a 390px
  viewport: under `/seerr/` the app pushes `/search?query=...` and `/` WITHOUT
  the prefix (Ultra.cc's stock nginx `sub_filter` shim patches ~30 strings in
  the bundle and misses those plus `/sw.js`), so any phone reload or PWA
  update lands on the QFlix 404 page. `/seerr/…` now 301s to Seerr's own vhost
  where everything is at `/`; the FAQ links there directly.
- **The FAQ document had never been deployed** (`~/www/qflix-faq/index.html`
  dated Jul 25). `60-www-images.sh` now deploys it with the real host
  substituted and smoke-asserts the Seerr link, with a retry for the edge cache.
- **Plex-watchlist auto-request is off for everyone.** Seerr's Watchlist Sync
  retried a 23-season show against a 4-season quota every 3 minutes, forever.
  The three auto-request permission bits are `PERMISSIONS_NEVER` in
  `lib/seerrusers.py`, masked out of every value the entitlement gate writes
  (baseline, remembered prior, override); the exempt/unknown accounts the gate
  never touches were stripped once by hand. `qflix-permanent.py` is finally
  staged by the installer (a `cp` step referenced a file the tarball never
  carried, which aborted a deploy).
- **A stuck-season clear preserves live requests.** The Seerr media-row DELETE
  that clears DELETED seasons cascades every request on the row; a member's
  fresh S4 request on a show whose S1-3 had expired would have vanished. The
  reaper now reads `mediaInfo.requests` from the same response, re-creates
  every PENDING/APPROVED request whose seasons are not all stuck on the
  member's behalf (once per member/seasons across duplicate media rows), and
  withholds the delete when the request list cannot be read.

## 2026-09-02 - 78 pings from one fault, and the 4% signal rate underneath it

Plex went down at 07:45Z. Over the following 24h the stack sent **78 Discord
messages** about it: 33 from the box, 45 from REA. Two of the 45 were the real
fault. The operator's verdict is the whole of this entry:

> *"if I'm getting pinged 40+ times that's just noise, not a useful alert,
> therefore it's not fulfilling its function."*

Correct. A 4% signal rate is not an alerting system. Four defects, in the order
they were found, each measured before it was fixed.

### 1. Nothing dedupped ACROSS runs, on either half

Both halves deduplicated *within* one invocation and nothing deduplicated
across invocations, so the ping count was a function of the **timer cadence**,
not of how much was wrong.

`lib/recovery.py`: the permanent-failure latch re-arms every 900s so a
transient root cause can still recover unattended - correct, unchanged. But
each re-arm re-ran the 3-attempt loop and ended it with a fresh `error`-level
page: 900s latch + ~180s loop = one identical ping every ~18 minutes, forever.
**Retrying is not the bug. Re-paging is.** The loop keeps its cadence; the page
gets its own 24h clock in `~/.opt/maint/escalation-pages.json`. The state record
always lands - only the ping is rate-limited - and the pusher clears the stamp
on any successful probe, so the cooldown is per-**outage**, not per wall-clock
day.

`qflix-rea.ps1`: `Get-Consensus` already merged model-invented signature
variants onto a collector-anchored *excerpt* key, but that key died with the
run. Hourly timer x `FreshDays=3` => one log line could page **72 times**. The
listmonk "connection refused" was ONE transient postgres blip at 12:25 that
happened to be the last line of a 52-line log, so it sat in the tail re-paging
every hour after. The excerpt key is now persisted as `page_key` with the same
24h cooldown. **Never key on `signature`** - models re-invent it every run
(`bazarr-connection-refused` / `bazarr:connection-refused` /
`bazarr:sonarr-api-connection-refused` all named one line), which is exactly why
the intra-run merge already avoided it.

Both ledgers **fail open**: unreadable, unparseable or unwritable => page anyway.
A bug in a noise suppressor must never be able to swallow "the media server is
down". Wall-clock in a file, not monotonic in memory, because the daemon
restarts and a reset cooldown would bring the storm back at the worst moment.

### 2. An EOF-relative freshness window shipped a 15-day-old traceback

The bazarr and config_sync collector legs ran the date-inheritance awk over a
fixed tail window (360 and 180 lines) and trimmed afterwards. Both sized the
window from EOF, but **what governs a line is the last dated line above THAT
LINE**, and no EOF-relative window can be guaranteed to contain it.

Measured: `bazarr2.err` is 36,400 lines. A SignalR `Connection refused`
traceback sits at line 36,111. Its governing dated header - `2026-08-18` - is at
35,960: only 151 lines above the traceback, but **81 lines above the start of
the `tail -n 360` window**. awk opened at `keep=1` (fail open), never saw a date,
and shipped a fifteen-day-old traceback as a live fault every hour for fifteen
days. The old comment named this residual and called it *accepted*; it was not
theoretical.

Fixing it by reading whole then trimming introduced the mirror bug in the same
session: `freshlines` passes undated lines *above the first dated line* (a
deliberate law), which in a tail window are recent but in a whole-file read are
the oldest lines there are. `buildarr.err` is 1,383 lines with ~40 dated, so
`freshlines < file | tail -n 60` returned a long undated traceback from the
**head** of the file whose ~100-char lines ate the entire 3000-byte section
budget - the "one class eats the section" pathology, reintroduced from the other
end. `freshtail <file> <window>` does both correctly: two passes, inheritance
carried from line 1, printing only inside the window.

Both defects were invisible to 439 passing tests and obvious in one real
collector run against the box.

### 3. REA was paging about things a monitor already owned

The ledger capped **repetition**. It did not touch *what REA chooses to page
about*, which is the actual defect. REA reads LOGS, which are history; Kuma and
the 36 canaries measure LIVE STATE. "Connection refused at 14:55" is a true
statement about 14:55 and says nothing about now.

**REA's job is the RESIDUE: faults that no monitor and no canary can see.**
Anything already owned is a duplicate in BOTH directions - owner green means the
blip already resolved and there is nothing to do; owner red means the owner
already paged and now two alerts have to be correlated by a human at 3am.

Three families were 35 of the 45:

| Family | n | Owner |
|---|---|---|
| app->app connection failures | 15 | that target's own Kuma monitor |
| Plex 404 for a reaper-deleted part | 16 | `arr-plex-parity`, `hardlink-integrity` |
| Torznab "rss sync didn't cover the period" | 4 | `prowlarr-indexer-health`, green throughout |

The **ownership gate** keys on the target **port**, not the app name:
model-authored `app` fields are unreliable and app names appear in prose, but a
port in a connection error is emitted by the failing client library and cannot
be hallucinated onto a different service. `secrets/*.port` IS the stack's port
registry. Excerpt-scoped, so a speculative summary cannot mute a finding whose
real evidence is something else.

### 4. A gate that keys on evidence is blind to findings that lack it

Watching the FIRST run under the gate - rather than declaring victory at the
merge - showed 0 pages and 17 suppressions, and named two findings the gate
structurally cannot judge. **0 of 3,904 `Tautulli WebSocket ::` lines carry a
port**, so that whole channel fails open; it was held on that run only by the
consensus floor, which is luck, not design. Tautulli's *other* Plex failure
shape, `/status/sessions`, does carry `port=17025` and was already gated - the
same fault reported through a channel the gate cannot see. Both it and Plex's
new post-1.43.3 HDHomeRun tuner probe (one WARN at boot; `curl` confirms the
docker gateway answers 301 and no tuner exists) became named classes.
**When a gate fails open, the class still needs a named rule.**

### Accepted residual, stated out loud

A broken **link** between two apps that are both individually green - the
`bazarr2 -> sonarr2` SignalR negotiate path is the real example - is now held and
will not page. Deliberate: per the compartmentalize law a link that matters gets
its OWN canary with its own timer and Kuma check, not an LLM re-reading a
traceback hourly. Registered as R7 in `docs/audit-residual-risk.md`. Held
findings are audit-logged by rule id and counted on the daily heartbeat, which
no longer titles itself "clean" when its only findings were already-paged
repeats - still-broken is not clean, it is already-reported.

### Also corrected: a wrong diagnosis, on the record

I reported the Plex Docker container as **removed**. It was not. `app-plex
version` returns *"re-check if it's installed or not"* for a merely **down** app
- the subcommand queries the running app's API - and `install --dry-run` only
prints what install *would* run, it never probes for the container. Neither was
evidence. The Ultra.cc control panel had Plex present with an update pending;
applying it restored the server. **The CP app list is the authority; from SSH
there is no read-only probe that distinguishes down-from-removed.**

### Result

| | Before | After |
|---|---|---|
| Box "operator needed" | 3-4/hr, indefinitely | 1, then 24h cooldown |
| REA pages / 24h | 45 (2 real) | 0 across the first two runs |
| REA suppressions / run | 2 | 17 |
| Noise classes | 35 | 39 |

Verified against the 2026-09-02 excerpts **verbatim**, with controls that must
survive and do: `plex could not be started after 3 attempts`, a Tautulli
websocket **authentication** failure, an `EDQUOT` quota failure, a bare
`Failed to transcode file (8)`, an HTTP 500 from a **live** Plex, an external
API on `:443`, an unregistered local port, and a certificate failure against a
real hostname.

The honest limit: a quiet alerting system on a healthy stack does not prove the
gate would let a real fault through. That is covered by tests and controls, not
by production evidence. The next genuine fault is the real test.

### One more, found the same night from the operator's own Discord

`2026-09-03T00:10Z` REA paged CRITICAL, 2/3 models, on:

    INFO lib.notify: alert sent: [error] plex could not be started after 3
    attempts - operator needed

That notify line was written at `18:24Z` - **six hours earlier** - for an outage
that ended at `18:33Z`, and its text is the message the box itself had already
posted to Discord. `lib/notify.py` emits `alert sent:` **only** on the success
branch, after a Discord POST returns ok, so the line's existence is proof the
operator already had it. The operator was paged twice for one fault, hours
apart, by two systems, the second time about a condition that no longer existed.

None of the four floors could see it, and each was checked rather than assumed:
the ownership gate keys on a target port and this line has none; the vlogs
`_msg` carries no embedded timestamp so the staleness check correctly fails
open; the ledger correctly allows a key its first page. Class
`maint-notify-echo`. Safe by construction - notify()'s two failure branches log
`alert NOT sent (` and `alert send FAILED:`, neither containing `alert sent:`,
so the case where the operator genuinely was *not* told still pages.

Verified in the same investigation, no action needed: Plex `/identity` 200 with
**both machine identifiers unchanged** across the 1.43.3 upgrade, and the
entitlement gate's 15-minute Discord down/up was ONE transient plex.tv
`GET /api/servers/<id> -> HTTP 404`, recovered next run. 43 of the 44
entitlement failures in 24h were the Plex outage itself; the gate failed safe
and changed nothing, which is the designed behaviour.

### Shipped

PRs #10, #11, #12, #13 (alerting), #14 (docs), #15 (notify echo).
Tagged **`release-0.2.0`** @ `61d9fb5` and **`release-0.2.1`** @ `138d242` -
0.2.1 cut with `QFLIX_RELEASE_FORCE=1` on operator instruction, 0-day soak,
because #15 landed hours after 0.2.0 and the operator wanted the fix inside a
revertable point rather than dangling past one.
2690 pytest, 484 pwsh, 40 noise classes.

## 2026-08-24 - The codec was never the policy

Verification of yesterday's Tdarr work turned up the gap underneath it. The
operator directive is that **every file must direct-play on every TV, phone and
tablet**. The implementation answered a narrower question: *is this file the
wrong codec?*

`qflix-direct-play-fix` gated on the video codec alone - vc1, mpeg2video, hevc,
av1. The **Force 8-bit node**, which is the part that actually pins
`high` / `yuv420p` / level 4.1, only ever runs on files that entered that codec
branch. So a file that **arrived** as h264 was stamped `Not required` no matter
what its profile, bit depth or level was.

An audit of all 465 library records found **28 files already h264 and already
out of policy**:

| Count | Violation | Series |
|---|---|---|
| 12 | `High 10` / `yuv420p10le` | Mob Psycho 100 S01 |
| 15 | level 4.2 | The Graham Norton Show S33 |
| 1 | level 5.0 | Colony (2026) |

**The twelve are the ones that matter.** Samsung Tizen and most smart-TV
decoders cannot decode 10-bit H.264 *at all* - it is precisely the failure the
2026-08-20 directive was written about, arriving through a door the directive's
own implementation left open. Tdarr had been reporting the library 100 %
compliant the whole time, because it was measuring the thing it knew how to
measure.

### The fix, in both places it had to go

Two `checkStreamProperty` gates now sit between *Check av1* and *Check primary
audio aac*, routing into the same re-encode branch:

- **`qfxCheckHighBitDepth`** - `pix_fmt` includes `10le,10be,12le,12be`
- **`qfxCheckLevelAbove41`** - `level` equals `42,50,51,52,60,61,62`, the
  complete set of H.264 levels above 4.1. The spec defines none beyond 6.2, so
  the enumeration cannot go stale.

Both are wired so **handle 1 means re-encode and handle 2 means compliant**,
because `checkStreamProperty` hard-returns output 2 when a file has no stream of
the requested type. The degenerate case - missing or unreadable `ffProbeData` -
therefore falls through to the compliant path and is never re-encoded on an
absence of evidence. The same law as yesterday's ghost-record guard: a decision
made from "I could not look" must fail toward doing nothing.

`50b-tdarr-config.py::requeue_noncompliant_video()` had the identical codec-only
blind spot and was widened to the same three predicates. It had to be: Tdarr
caches a per-file verdict and never revisits it on a flow change, so a widened
flow alone leaves the 28 existing files untouched forever, and a widened requeue
against an un-widened flow just returns each file to `Not required`. A test pins
the two surfaces to the same values so the next person to widen one is told
about the other.

Dry-run against the live DB first: **exactly 28**, matching the audit, so there
was no chance of a mass re-encode from a mistaken predicate. Verified live -
Mob Psycho S01E04 went `High 10 / yuv420p10le` to `h264 (High) / yuv420p` with
both subtitle tracks, all font attachments and the original Opus audio intact,
plus the added AAC stereo track.

**Not in scope, deliberately:** bitrate. 62 files sit above 20 Mbps, and a
35 Mbps h264 file is perfectly *compatible* - it is merely too large for a slow
link, which is Plex's transcoder's job. No codec policy can make 1080p
direct-play at 1.9 Mbps, and conflating "incompatible" with "large" would
re-encode 62 healthy files for nothing.

### Third time for the same deploy hole, so it gets a test this time

Yesterday's sweep found `unknown-codec-stream-janitor.py` running nightly with no
installer shipping it. Cross-referencing **every** scheduled script (25 systemd
`ExecStart` targets plus crontab) against **every** installer in the repo found
two more: `arr-housekeeping.py`, which runs `--unstick` hourly from cron and is
the autonomous stuck-download repair, and `flaresolverr-unsuppress-watch.sh`.

Both happened to be byte-identical to git, so nothing was broken - and that is
the point. `deploy-drift` compares deployed bytes against `origin/master`, so an
unstaged script reads perfectly green until someone pushes a fix to it, at which
point the canary reports drift no installer can resolve and the fix silently does
not apply. Drift detection is the wrong half of the problem.
`tests/unit/test_scheduled_scripts_are_staged.py` is the other half: every
unattended script must be named by an installer, and an exemption must carry a
reason.

## 2026-08-23 - Two red canaries, one ghost record, and a poster nobody could encode

Both Tdarr canaries had been red. `Canary Tdarr Healthcheck` since **2026-08-12**
(59 down beats in the last 7 days alone); `Canary Tdarr Transcode Error` since
**2026-08-21**. The pipeline behind them was healthy the whole time, which is the
part worth remembering: both reds were reporting on records, not on work.

### The transcode red: `-profile:v` is not "the video stream", it is "every video stream"

`Pressure (2026)` and `A Minecraft Movie (2025)` both aborted three seconds into
their re-encode with `Error initializing output stream 0:9`. Neither file is
unusual - both carry an **mjpeg cover-art stream** (a poster, `2000x3000` and
`640x360`), and every Bluray-sourced release from some groups does.

The Force 8-bit node emitted `-profile:v high`. `:v` is a stream specifier that
matches **all** output video streams, and the poster is one of them: it is
stream-copied, has no libx264 constant table, and `profile=high` therefore fails
to bind. ffmpeg does not skip that stream and carry on - it exits 1 and writes
nothing, so Tdarr stamps the file `Transcode error`, which is terminal and never
retried. Two 1080p HEVC films sat unconvertible for 67 hours while every other
file in the same flow encoded normally.

Fix is one token: `-profile:v:0` (and `-level:v:0`, `-pix_fmt:v:0`) pins the
arguments to the first video stream. Verified live on the real file, untruncated:
exit 0, `0,h264,High,yuv420p,41`, and the poster survives as `9,mjpeg,Baseline`
with all seven subtitle tracks intact. `tests/unit/test_tdarr_flow_cover_art_stream_specifiers.py`
pins the mechanism - a codec-private symbolic value on an unpinned stream
specifier - across every flow JSON, not just this one line.

### The healthcheck red: a file that existed for ninety seconds, remembered for eleven days

One `FileJSONDB` record, `HealthCheck: Queued`, for
`.Interstellar (2014) Bluray-1080p Proper.dispfix.tmp.mkv`. That path had not
existed since 2026-08-21.

`audio-disposition-janitor.py` writes its remux to a temp beside the original and
`os.replace()`s it into place. The temp kept the media extension, and Tdarr's
scanner admits files by `path.extname()` against the library container filter - so
the 30-second watcher indexed a file that was mid-write and about to be renamed
away. The record it created can never complete, because there is nothing to open.
`queued` therefore stays above zero forever and `completed` never moves, which is
precisely the input the stall predicate reads as **PIPELINE-WEDGED**. The canary
was not wrong about its inputs; the inputs described a file, not a pipeline.

Three fixes, deliberately separate:

- **Both janitors stop minting them.** Temps are now `.<stem>.dispfix.tmp` /
  `.<stem>.unkcodecfix.tmp` - no media extension, so the scanner never admits
  them. Dropping the extension means ffmpeg can no longer infer the muxer, so an
  explicit `-f <muxer>` went in on the same edit; the unknown-codec temp gained
  the leading dot it had been missing, which had also been showing it to Plex and
  the *arrs.
- **Both canaries stop believing them.** A record whose file is gone is a stale
  record, not a wedge and not a parked file. It is excluded from the verdict and
  **named** on every exit line (`-ghosts=N-first=...`) - suppressed, never hidden.
- **The suppression has to be earned.** "The file is absent" and "I could not
  look" are the same `os.path.exists()` answer and want opposite verdicts. Unmount
  the media tree, lose `+x` on a parent, or migrate the slot, and an
  absence-only rule would reclassify *every* queued record as a ghost, collapse
  `queued` to zero, and hold the canary permanently **green** on a genuinely dead
  pipeline - strictly worse than the false red it replaced. A ghost now requires
  a readable directory that does not contain the file; anything unreadable stays
  counted and is reported as `-unreachable=N`. Both negative controls are pinned:
  30 unreachable records must still red.

That third point exists because an adversarial refuter found it in the first
implementation and reproduced it, red-to-green, against both canary bodies.

### The deploy path had forgotten a script that rewrites media

`unknown-codec-stream-janitor.py` runs nightly from its own timer and was never
staged by `240-maintenance-install.sh` - so the box ran whatever copy had landed
in `~/scripts` by hand. Second time this exact hole has been found. Now staged
and copied like every other maint script.

### `dark` did not mean dark

`listmonk`, `tdarr-server` and `tdarr-node` sat in the journal routing table
while their units all set `StandardOutput=append:<file>`, so `journalctl` only
ever returned systemd's own Started/Stopped lines. The log-coverage ledger had
been calling all three dark for 85 hours and was right for the wrong reason:
their real logs - about 2.5 MB/day for Tdarr - were never collected at all.

Re-routing them to the file reader would have been a downgrade on its own.
`collect_for`'s file branch ignored `--since` entirely, and the ledger grades an
app on `len(lines)`, so any file-routed app read **live** for as long as its log
file existed and was non-empty - which, for an append-only file systemd never
truncates and logrotate only touches at 50 MB, is forever. That would have traded
a permanent false DARK for a permanent false LIVE on the exact signal used as
evidence for the move. The file branch now honours the window
(`logs._file_is_dormant`), so `dark` means what it says.

### And then the restart killed transcoding outright, and nothing said so

Verifying the two fixes above meant restarting `tdarr-server` and `tdarr-node`.
Every transcode worker then died the instant it was handed a job:

```
[FATAL] Tdarr_Node - Error: EACCES: permission denied, mkdir
'/tdarr-workDir-node-YjouEnw6d-worker-lame-loris-ts-1787514583085'
Worker lame-loris exited with code 1 and signal null
Worker lame-loris disconnected. Pruning.
```

Three of the five libraries carried `cache: ""`. Tdarr concatenates that with
`/tdarr-workDir-node-…`, producing an **absolute path at the filesystem root**,
which a rootless Ultra.cc slot can never create. The node pruned the worker and
never retried. Two libraries carried `"."` instead and were fine, which is
exactly why this had looked intermittent and library-dependent rather than
broken.

`LIBRARY_DEFAULTS` in `50b-tdarr-config.py` now pins an explicit absolute
`cache` (`~/.apps/tdarr/cache`, created by the installer) on every library, so
the string can never degrade into a root path whatever Tdarr does with it.
`output` is deliberately left alone — empty there means "write back to the
source folder", which is the in-place replacement this library wants.

**The part that matters more than the bug: nothing reported it.** Not one of the
five Tdarr surfaces could see it.

| Surface | Why it stayed green |
|---|---|
| `Tdarr`, `Tdarr Node` | server up, node registered — it is the *worker child* that dies |
| `tdarr-healthcheck` | health checks use a different code path and kept completing |
| `tdarr-transcode-error` | a file whose worker dies never reaches `Error` — it stays `Queued`, so 0 parked was **correct** |
| `tdarr-throttle-integrity` | the cap was intact; two allowed-and-unused slots look like two slots at rest |

76/76 green, transcoding stone dead, backlog in front of it. Same
green-while-dead shape as the HandBrake health-check bug that ran 68 days.

So there is a new canary, `tdarr-transcode-stall` (hourly, Kuma **Canary Tdarr
Transcode Stall**), kept separate from the error canary per the one-concern-per-
module law. It reds when the backlog is non-empty **and** a node is registered,
unpaused and has transcode capacity **and** zero transcode workers are busy
**and** nothing has reached a terminal transcode verdict in 3h. That third
condition is what makes it armable: a 5 GB feature can hold a worker for hours
without moving the completion count, and a canary that reds on long jobs gets
muted inside a week. In-flight work is proof of life; idle workers with a queue
and no completions is not slow, it is stopped. Both controls are pinned in
tests — the incident must red, the busy-worker case must not.

Verified end to end: after the fix both previously-terminal films picked up
immediately and ran to ~30% within minutes, with their work directories under
the new cache path and no further EACCES.

### Also

- `The Furious` (2026) had been stranded UNRESOLVED in the reaper for 48 hours.
  Not a ghost item: the file and the Radarr record were both healthy, and Plex
  *had* a tmdb guid - `tmdb://1510055`, the wrong film. Re-matched to
  `tmdb://1280738`; the reaper now resolves it as an ordinary candidate. The
  documented discriminator ("the guid lacks a tmdb id") does not catch this shape
  and has been corrected in place, with all three orphan causes named.
- `docs/incidents.md` recorded 2 `discord_post_failed` REA runs all-time. A
  re-count found **7**, five of them landing the day after that entry was
  written - 145 findings that never reached Discord, not 42. The mechanism
  reading was right; the scale was not.
- A member was added to the Plex share on 2026-08-22 and exempted. Welcome removed - an
  exempt household is not being asked to subscribe - and their Seerr account, which
  the newPlexLogin path had created at `permissions=0`, was granted the standard
  member set.

Verified live after deploy: both canaries exit 0 from their deployed copies,
0 ghost records in 465, 0 parked, and an armed one-file janitor run remuxed
`Soul (2020)` through the new temp name and explicit muxer with 0 failures and
0 leftovers. 2471 unit tests green.

## 2026-08-20 (II) — The arbiter audit, and the flow that would have made things worse

A Fable-arbitrated end-to-end audit followed the 15-hour session above:
eleven read-only finders (live box, Kuma, 35 canaries, every self-healer,
logs, apps, and four code-plus-deploy-parity reviewers over c71a557..63f62f2),
every non-trivial finding handed to an adversarial refuter that had to
reproduce the evidence itself. 13 agents, 1.1M subagent tokens, eleven
minutes. Verdict: **healthy** — 2402 tests green, 76/76 Kuma monitors green,
0 failed units, deployed code byte-identical to the repo, and the three new
canaries genuinely exercise what they claim (plex-playback hits the real
transcode-decision endpoint; container-sanity scanned 548 files; the hardlink
ledger tracks linkcounts). Zero findings were refuted; one was corrected
upward by its refuter after a timezone slip (journald is CEST, the reaper log
and Kuma are UTC — finders double-counted runs).

What was actually wrong, and what changed (`e560693`, `6406b2f`, `5054751`,
`fe0d6ba`):

- **A red canary left nothing in journald.** `lib/cli.py` ran canaries with
  `capture_output=True`, so deploy-drift's nine red runs that day showed only
  `status=2/INVALIDARGUMENT`; the *what drifted* lived solely in the Kuma
  heartbeat message. (The canary was right, incidentally: three files had
  been hand-edited on the box for ~7.5 h before the commit landed. That is the
  signal working as designed, and it stays that way — no deploy lock.) The
  failure line is now mirrored to stderr. It caught a stale file of the
  auditor's own within the hour.
- **`DELETE FAILED 'Greyhound'` with no reason anywhere** — the exact event
  `dc061de` fixed — now logs the HTTP status and the re-read outcome into the
  durable reaper logfile. `qflix-audit-live` likewise emits one `FINDING`
  line per finding, so a transient nonzero run survives the next run
  overwriting `last-audit.json`.
- **radarr2 health error** `RemotePathMappingCheck`: the qBittorrent category
  directory `downloads/qbittorrent/radarr-anime` had simply never been
  created. Created; health is `[]`.
- **smoke-test false FAIL every evening:** `tdarr-node-registered` asked
  `get-nodes` during the 18:00–23:00 UTC quiet-hours pause. It now asks the
  box's own `suppression.in_pause_window` and reports *paused*.
- **Tdarr covered 3 of 5 member-visible roots.** Anime Movies and Welcome were
  outside every Tdarr door the disc-media work had closed. Both added
  (`50b-tdarr-config.py REAL_LIBRARY_NAMES`, smoke-test asserts 5/5).
- **The flow was surgical; the directive is universal.** `qflix-direct-play-fix`
  re-encoded only vc1/mpeg2 and let 27 HEVC + 12 AV1 files (107 GB, all
  1080p 10-bit SDR) through — AV1 is undecodable on most TVs before ~2021 and
  on every Apple device. The flow now sends hevc and av1 down the h264 branch
  too, through a **Force 8-bit node** (`-pix_fmt:v yuv420p -profile:v:0 high
  -level:v:0 4.1` — the `:0` was added 2026-08-23, see below). That node is the
  whole point: the box's libx264 accepts
  `yuv420p10le` and, unpinned, would have emitted **High 10** H.264 — less
  compatible than the HEVC it replaced. Verified on a 10 s sample:
  `h264 / High / yuv420p / 41`. Tdarr never revisits a file after a flow
  change, so `requeue_noncompliant_video()` flips `Not required` /
  `Transcode success` non-h264 records back to `Queued` (idempotent;
  `Transcode error` excluded so a flow bug cannot loop). 39 files queued; the
  node works them after quiet hours.
- **C-08 advisories evaluated, not waived.** Of 96 live references to retired
  components, ~85 were comments and changelog sentences — history, not debt.
  The real remnants went: four dead Maintainerr install scripts, a logrotate
  stanza for a directory that no longer exists, a bootstrap prompt for a
  Maintainerr API key, two unit/comment descriptions claiming Maintainerr
  still reclaims quota, `Tuesday.md` and `WARN.md` from the repo root, and six
  on-box leftovers. Advisory count 166 → 135; enforced stays 0.

Accepted as-is: the empty `first-run.log` for the container-sanity canary,
`~/media/Music` living outside every scanner (not *arr-managed), and the
deploy-drift canary paging during uncommitted on-box edits.

## 2026-08-20 — Every movie was unplayable for 26 days and every light was green

One member's Plex client played no MOVIE at all from 2026-07-25 onward while TV
on that same client kept working the entire time. (Identity stays out of this
repo by operator directive; the affected account is named only in the box-side
roster.) The cause was a quality policy, not a fault, which is why nothing
alerted: Radarr main profile 6 "HD 720p/1080p" — **112 of 114 movies** — had
**Remux-1080p allowed, at the top of its `items[]` list**, with `cutoff=6`
(Bluray-720p) and `upgradeAllowed=false`. That last flag is the trap: it stops
UPGRADES, it does not stop the INITIAL grab from taking the best allowed
release. Layer qflix-reaper's add-date retention on top (`DEFAULT_THRESHOLD_DAYS
= 45`; the on-box drop-in adds only `--execute --max-pct 100`, so the repo
constant is what runs) and the whole movie library churns through re-grabs that
each land on the top allowed tier. Measured on the live stack 2026-08-19: **23
of the 46 movies-with-a-file were Remux-1080p** — 20-37 Mbps video with TrueHD /
DTS-HD MA 6-8 channel audio, 572 GB across 23 files, every one added between
2026-07-05 and 2026-08-16. The client negotiates `targetBitrate` **1927 kbps**
with `videoDecision=transcode` and `HardwareAcceleratedCodecs=0`, on a shared
seedbox with no GPU. So every movie became a full software downscale from ~30
Mbps to ~1.9 Mbps **plus** an EasyAudioEncoder downmix from lossless
multichannel to 2-channel AAC, simultaneously; TV episodes (WEB-DL 1080p,
roughly 4-8 Mbps, already AAC) needed neither leg and played fine. The library
was converging on 100% unplayable-for-that-client by construction.

**An earlier audit agent blamed profile 7 "HD Bluray + WEB" and was wrong.**
Re-read against the live API: profile 7 allows **no** Remux quality and holds
exactly **1** movie. The error comes from walking `profile.items[]`
non-recursively — Radarr's items list is a NESTED tree where a group entry
("WEB 1080p", id 1002) carries its own `allowed` flag AND its own `items[]` of
real qualities, so a flat read attributes the wrong allowed-set to the wrong
profile. Every walker in the new tooling is recursive for that reason, and the
correction cost a cycle that a live re-read would have saved.

**The canary was green on every single tick, and correctly so.**
`plex-transcoder.sh` curls `/identity`, `/transcode/sessions` and `/:/prefs` for
HTTP 200 under 10s. All three were genuinely healthy for all 26 days. It is not
mistuned — it is structurally incapable of seeing this, because nothing it does
decodes a frame, spawns Plex Transcoder, runs EasyAudioEncoder, or moves one
byte of transcoded output. Third time for this exact shape: tdarr-healthcheck
watched transcodes while 100% of health checks failed for 68 days, and
dash-asset-integrity's `/healthz` answered while the served shell could not
hydrate. So `plex-playback.sh` now performs the failing action instead. It picks
the library's worst-case item AT RUN TIME (highest bitrate carrying lossless
multichannel audio — never a hardcoded ratingKey, because the reaper would turn
a pinned item into a permanent red the day it ages out, and a canary that reds
for an unrelated reason gets muted), forces both heavy legs with
`directPlay=0&directStream=0&directStreamAudio=0`, and asserts nine legs ending
in the only one with teeth: the first HLS segment must return 200, at least
`MIN_BYTES`, and begin with the MPEG-TS sync byte `0x47`. Then it stops the
session and confirms it gone — a canary that leaks a transcode every 30 minutes
on a shared slot becomes the outage it watches for. `plex-transcoder.sh` is kept
and its header now says out loud what it cannot see; the two are different
signals, not redundant ones.

**Both remedies are written; neither has been run.** `58-remux-cap-enforce.py`
disables every Remux-* quality on Radarr main's profiles — scoped there
deliberately, not by oversight: sonarr2's "[Anime] Remux-1080p" is recyclarr's
own TRaSH template and capping it here would be silently reverted on the next
sync, while radarr2's factory-default profiles are left alone on blast radius.
`qflix-remux-regrab.py` deletes the 23 existing remux FILES and re-searches at
the capped tier, because nothing in the stack ever replaces a file with a worse
one — and its own header tells you not to run it: the reaper ages all 23 out
between roughly 2026-08-19 and 2026-09-30 anyway, so `--execute` buys days
instead of six weeks at a cost of ~572 GB of re-download and the quota that
burns. **Deferred and stated plainly: as of this writing profile 6 still allows
Remux-1080p on the live box (verified 2026-08-20). The cap has not been
applied.** *Later the same day:* `58-remux-cap-enforce.py` landed on the box at
06:22 CEST and removed Remux-1080p from profile 6 — see the
[incidents appendix](docs/incidents.md); the deferral above is history, not
current state.

**The board's only red that week was a false one.** Kuma monitor #90
(hardlink-integrity) went red every 30 minutes from 20:01Z for six hours with
`STAGE=qbit-no-completed` while nothing was wrong: the completed pool held
exactly one torrent, a BDMV disc rip whose lone video-bearing file is
`BDMV/STREAM/00000.m2ts` (19,307,427,840 bytes; the rest of the tree is
`.bdmv`/`.mpls`/`.clpi` index metadata). `VIDEO_EXTS` did not list `.m2ts`, so
the walk found no target, `resolved` stayed 0, and `resolved == 0` was wired
straight to a red. Two separate defects, fixed separately: the extension list
gained `.m2ts` and `.ts`, and — the real bug — the predicate was split.
`present` (the content path exists on disk) is the STORAGE fact that stage was
always documented to be about and still reds; `resolved` (present AND holding a
recognised video) merely says whether this run had anything classifiable to
contribute, and `present > 0, resolved == 0` now falls through to the
accumulated ledger and is counted by the vacuity clock as
`no-classifiable-torrents`. Converting a tiny denominator into an alarm was this
canary's founding mistake, for the third time.

**REA noise policy, all three surfaces.** Two classes added —
`prowlarr-cardigann-retry-5xx` and `plex-orphaned-webhook-delivery` — with the
matching `prompt_segments` and ps1-side rule text, because a class that lands on
one of the three policy surfaces and not the others is the default failure mode
here (2026-07-29, again 2026-08-06). The prowlarr rule was wrong twice before it
was right, and both corrections came from replaying the regex over the live
logs rather than reasoning about them: anchoring `\|Warn\|Cardigann\|` missed
130 Knaben lines because Prowlarr names the logger after the indexer
implementation, and matching the status token as `5\d\d` was blind to 571 lines
(17% of the class) because .NET renders `HttpStatusCode` by NAME wherever an
enum member exists and leaves the bare number only for Cloudflare's 520/522/525.
The retry line is suppressed and the TERMINAL "Indexer's server is unavailable"
line is not — verified by replay: 2,016 retry lines matched, 0 of 306 terminal
lines matched.

**Entitlement.** The audit-manifest directory had grown to 1,259
`manifest-*.json` (14 MB, 1,275 dirents in one directory) because the run writes
one per run, 96 a day, and nothing pruned them. Retention is now by COUNT —
`MANIFEST_RETENTION_RUNS = 672`, i.e. 7 days x 96 runs — the house pattern for a
per-run artefact, and the prune is ordered so an interrupted run always leaves a
strictly smaller VALID set. Separately, a payer lookup that returns "no record
of this address at all" (HTTP 200, `entitled:false`, `reason:"unknown"`) is now
its own frozen state `unknown-payer` rather than being graded as a NO. It rides
the run summary, `--json` and the audit manifest as an APPENDIX and never
triggers a page — the gate's asymmetric law again: a lookup MISS is not a
verdict, and spelling one NO is how a data-quality gap turns into a revoke.

**The collector could not tell "quiet" from "gone".** listmonk stopped appearing
in the collected payload and nothing noticed, because `logs.py` emits nothing at
all for an app whose `lines` list is empty — so a renamed unit, a rotated-away
path, and a healthy silent Tuesday were byte-identical absences. There is now a
log-coverage ledger of who has ever produced lines, graded per cycle:
`roster-drop` and `source-error` are RED, `dark` is reported in the Kuma message
and journald but deliberately never red (quiet-healthy and gone are genuinely
indistinguishable, and monitor 79 sits on the PUBLIC status page, so an
unclearable red would show customer-side and get muted). Tolerance for `dark`
self-calibrates from each app's own longest observed gap rather than one global
threshold, so maint-window does not page every non-Monday. Retiring an app is an
explicit act with a written path — `QFLIX_COLLECT_LOG_ROSTER_IGNORE`, now
documented in `manifest/jobs.yaml` — because an exemption that expires on its
own is a hiding place, and the books-stack purge is the shape of change that
needs one.

**The public stack had no HTTP access log at all.** `~/.apps/nginx/logs/access.log`
was 0 bytes with an mtime of 2026-05-08, its provisioning day; `error.log`'s last
line was 2026-06-27. Reproduced live: a probe of a nonexistent path returned 404
and produced zero log lines anywhere on the box. Root cause established rather
than guessed — the single server block (`sites-available/default`, `listen
17040`) carries `access_log off; error_log /dev/null;` at SERVER level, which
beats the http-level directive in `nginx.conf` and inherits into every location.
The override therefore lives in the one block QFlix owns and re-templates,
`location /`, not in the panel-templated file (same rule as never hand-editing
the panel-templated `qbittorrent.service`), and the log format name is resolved
against the live `nginx.conf` at render time so a future panel edit cannot make
`nginx -t` fail and take the public stack down on the next reload. Honest about
scope: this covers the catch-all only. The panel-owned `^~` prefixes (seerr,
tautulli, the four *arrs, prowlarr, bazarr, qbittorrent, tdarr, listmonk) stay
unlogged and only the operator can change them; `/faq` and `/images/` are
QFlix-owned but belong to their own confs; and logrotate coverage for the two
new files is phase 250's job and is not done.

**A one-off remediation script, and the review that cut a third of it.**
`scripts/ops/remediate-2026-08-20.py` is dry-run-default and reads every write
back, because both the *arr and Bazarr APIs return success for writes that did
not land. Adversarial review before shipping removed more than it added. Task B
originally re-monitored three Radarr records that appear in
`MonitoredMovieSpecification` rejections; two of them — Avatar (tmdb 19995) and
M3GAN 2.0 (1071585) — are FILELESS TMDB collection siblings that Radarr
unmonitors by design (57 of 114 movies are unmonitored for exactly that reason),
so the rejection is the decision engine WORKING and "it appears in the log" is a
refuted premise. Worse, both sit on profile 6, so re-monitoring them would have
queued two fresh grabs at the top allowed tier and rebuilt the remux outage by
hand. Both were deleted and a `hasFile` guard added in CODE, so putting them
back in the target list is no longer sufficient to act on them. Three more
review fixes: the exit code accumulated with `max()`, which let a benign
precondition skip (2) mask a genuinely failed write (1) and made the script
contradict its own documented contract — 1 outranks 2 now; every POST/PUT is
routed through a wrapper that grades a mid-request transport death as
failure-with-unknown-outcome instead of "nothing was written", which is a claim
the script cannot make; and the Bazarr write's "this never re-enables a
provider" promise is now an asserted subset invariant, because the thing it must
never turn back on is tvsubtitles (disabled on both instances 2026-08-14 for a
domain SERVFAIL) and prose does not stop a later edit. The Bazarr POST was
already correct on the point that burned us on 2026-08-14 — repeated form keys,
one `settings-general-enabled_providers=<name>` pair per provider, never a JSON
array, which stores a nested `[[...]]` and breaks the list. Dry-run executed
read-only against the live box: drop greeksubtitles + hosszupuska on both
instances (22 providers -> 20), re-monitor one standalone movie, create one
indexer-scoped Sonarr release profile on LimeTorrents (id 33) blocking the
space-form MeGusta fake family, skip sonarr2 (no LimeTorrents among its 7
indexers). Exit 0, nothing written — confirmed by re-reading Bazarr afterwards:
still 22 providers. **Not executed.**

**Deferred, so it is written down instead of implied.** REA delivered no
findings on two runs (2026-08-19T02:09Z and 2026-08-20T01:06Z, 42 findings lost)
and the liveness canary stayed UP with `discord_post_failed` printed inside a
GREEN message; the P6 delivery clock that would page on it is designed in
`docs/incidents.md` and not built. `notify.py` is still a single fire-and-forget
`requests.post` — the 71 pages lost in the 2026-08-18 brownout are gone, with no
spool and no replay. There is still no out-of-band dead-man rail: subject, judge
and courier all live on the one host, and the only reason that outage paged at
all is that auto-heal posts to Discord directly, a bypass nobody designed as a
safety feature. unpackerr has now written no log for 87 days, and its
`stale-log-watchdog.sh` entry is deliberately WITHHELD until the writer is
proven fixed, because landing a canary against a known-unfixed condition just
manufactures a red that gets muted. And the Jellyseerr `media.ratingKey` repair
(row 47, a merged anthology whose null ratingKey collides the nightly Plex scan
on a UNIQUE constraint, every night since 2026-08-14) stays an operator-by-hand
sqlite UPDATE against a stopped service — the remediation script reports it and
refuses to touch it.

## 2026-08-18 (III) — The council audits the auditors

An adversarial council (v2: blind generation, five verification lenses, Fable
arbitration; ~2.3M tokens, every finding backed by an executed artifact) was
turned on this session's own work and the live box. Verdict on the day's
changes: no session-caused live regression anywhere. But the council earned
its keep — its findings, each arbiter-verified at source, and each now fixed:

- **The grant rail had a second hole, pre-existing and sharper than the one
  d1d1b9d fixed.** The guard tested `set(full_ids) < held_content` — strict
  subset. A truncated poll that BOTH drops held sections AND carries one the
  member does not hold (a library created in the same 15-minute window as the
  short read) is not a subset of anything, so it sailed through and silently
  reduced an entitled member with `alert=None`. Quadruple-confirmed by
  candidates, reproduced by the boundaries reviewer, verified by the arbiter
  at `qflix-entitlement.py:500`. The question was never "is the target
  smaller" — it is "does the target REMOVE any held content section". Now it
  asks exactly that.
- **The entitlement run lock was check-then-act.** No `O_CREAT|O_EXCL`, so
  the 15-minute timer racing a manual run could both take the lock and both
  mutate state (the concurrency reviewer double-acquired it 200/200).
  Acquisition is atomic now; stale-takeover retries exclusively and stands
  down if it loses the race.
- **The bazarr2 heal could fail silently — the exact class it was built to
  close.** A failed frontend install still pushed Kuma "up: in sync", and
  nothing else observes the UI. A missing UI is now a DOWN with a reason on
  the sync monitor, self-clearing on the next hourly heal.
- **REA's parser anchored on the FIRST `[` in the model's text**, so a prose
  bracket or decorative `[]` prefix discarded real findings; the salvage cut
  was not quote-aware; and the 10-finding cap was prompt text enforced
  nowhere. Every `[` is a candidate now (object arrays preferred), salvage
  cuts at the last complete element outside strings, the cap is enforced in
  code, and both lossy paths write audit-log lines — suppression was already
  counted; truncation now is too.
- **L-07 could be silenced by one bad row**: a TEXT-typed interval raised
  TypeError past the ValueError-only guard and aborted the whole live audit;
  an offset-carrying timestamp would have been overwritten to UTC rather than
  converted. Per-row fail-open now, with conversion. And the live-drift Kuma
  page read `f["class"]` where every emitter writes `class_id`, so every page
  ever sent rendered "?" — L-07's only outbound path, now correct and pinned.
- **The installer still wrote the `.opt` orphan** that f72910f retired — a
  reinstall would have re-created the drift-invisible copy. It installs to
  the drift-audited `~/scripts` path now. The wider lesson is recorded as an
  accepted residual: deployed systemd unit CONTENT drift is visible to no
  auditor (deploy-drift globs `*.py`/`*.sh`; L-01/L-02 compare name sets).
- **The SignalR noise rule promised a carve-out it cannot express** ("a loss
  with no reconnect still pages" — no rule over raw text can see the absence
  of a later line). The promise is withdrawn on all three policy surfaces;
  the blindness is documented as accepted and bounded instead of denied.

Also confirmed by the council, for the record: L-07 cannot false-page on a
healthy system (Kuma's own DOWN threshold sits strictly below L-07's for
every live monitor), and the day's entitlement/REA/bazarr2 changes behave as
designed on the live box. Council process defects and eight unresolved
dissents are logged in `.claude/council-ledger.jsonl`.

## 2026-08-18 (II) — The reboot, the 113 alerts, and the three silences

The Ultra.cc host crashed and rebooted (down 06:17-06:22 UTC; Kuma itself was
gone 04:38-07:36). The 113-alert Discord storm was the fleet dying and coming
back: every "could not be started after 3 attempts" page landed while the box
was still assembling itself, and by 08:03 UTC everything had self-healed —
auto-heal fixed the qBittorrent WebUI bind race on cue, listmonk crash-looped
36 times until postgres was up and then settled, and Ultra's own app-manager
was throwing the flaresolverr traceback, not our code. A 15-agent audit
afterwards verified 20/20 services answering, 61/61 timers armed, 74/74
monitors accounted for, deploy parity intact, and the entitlement gate frozen
(not draining) throughout — the fail-closed design doing exactly what it
promises. The interesting failures were the three things that stayed QUIET:

**REA went blind for 10.5 hours and said so once.** The storm maxed every blob
section cap (~45KB vs ~15KB on a quiet day), and `Invoke-Model` set no
`num_ctx` — so Ollama silently truncated the prompt FROM THE TOP, amputating
the JSON-format instructions, and all 3 models answered prose. 22 consecutive
hourly runs graded `all_models_noop`; the box-side liveness canary caught it
(the one dead-man that worked, red all day). Fixed with an explicit
`num_ctx=24576`, `num_predict` 2048 → 3072, a prompt-level cap of 10 findings,
a truncation-salvage pass in `Extract-JsonArray` that recovers the complete
leading elements of a budget-cut array, and a 420s model timeout (at the
bigger window the larger models need longer prefill; 240s graded storm runs
`models=1/3`). Verified live against the still-storm-fat blob:
`ok findings=18 models=3/3`.

**Kuma restart swallowed three missed runs — the new L-07 class.** The reaper,
torrent-janitor and audit-regime all ran into dead services pre-reboot and
their failure-pushes were refused too. Kuma's push-timeout timers are
in-process state that RESETS on restart: all three deadlines were re-armed
from Kuma boot, landing past each job's next scheduled run, so all three sat
GREEN on 36-38h-old beats and the lost day could never page. (The REA canary
alone paged because its 70-minute window expired before its next beat — the
window/cadence ratio decided who got caught.) All three jobs were re-run
manually (reaper: 0 candidates, 1 Seerr orphan reconciled; janitor: 0 reaps;
audit: clean) and the gap is now a detector: `qflix-audit-live.py` L-07 flags
any active push monitor that is green on a beat older than 1.25x its own
window, every 6 hours, from `kuma.db` — the only place the silence is visible.

**bazarr2 has had no web UI since July 6 and nobody noticed** — surfaced by the
audit's port sweep, unrelated to the reboot. `bazarr2-sync` pins bazarr2 by
GIT TAG checkout, but upstream ships the built Vite frontend only in the
release zip: a tag checkout leaves `bin/frontend/` as unbuilt source, so every
UI request 500s with `TemplateNotFound` while the API — the only part the
stack actually uses — stays perfectly healthy. Six weeks of a dead UI, zero
alerts, because all automation is API-driven. `bazarr2-sync` now installs the
prebuilt `frontend/build/` from the matching release asset on every version
change, heals a missing build on its hourly no-op path, and treats a failed
frontend fetch as degraded-not-fatal (a GitHub hiccup must not abort a
version sync).

Also from the audit: the entitlement runbook's manual-inspection example now
passes `--no-kuma` (`--no-notify` silences Discord only; the heartbeat is a
separate flag, and a manual run was quietly feeding the gate's dead-man).

## 2026-08-18 — An alert about code that no longer exists

REA paged on eight findings. All eight were noise, and the most instructive one
was a Gemini API quota failure — from a code path that had been deleted.

**The stale-log leak.** `qflix-newsletter.err` is append-only and written once a
week. The `app_extra` collector gates it with `find -mtime`, which asks "was
this file touched recently" — it was, every Monday — and then reads `tail -n
120`, which on a file that grows two lines a week reaches back **63 days**. So a
`Gemini call failed: 429` line dated **2026-06-22** was shipped to the models as
current, and they correctly reported what they were shown. There is no `ai.py`
anywhere in the deployed tree; the Gemini path was retired weeks ago.

The irony is that `Test-IsStaleFinding` names this exact file in its own
docstring as the case it exists to catch. It fails open when a model omits the
`time` field, which is precisely what happened. Six collectors already carried a
deterministic bash-side line-date filter for this reason; `app_extra` — eight
files, two loops, the only section reading weekly-cadence logs — had none. It
now shares a `freshlines` helper instead of a seventh copy of the awk, with
inheritance so a stale traceback goes with its dated header rather than
surviving headless. Verified by running the real generated collector against the
box: the newsletter section comes back empty and the blob carries zero Gemini
lines.

**The other seven were one story told twice.** Five findings — a Plex
"Network Service: Error in advertiser handle read: 125 (Operation canceled)" and
four Bazarr "SignalR connection as been lost" lines — were **the Monday
maintenance window restarting services**, seen from two logs in two timezones.
The Plex line appears exactly once in each of the five rotated logs, always as
the last error in the file, always immediately before "Killing process: Plex EAE
Service": it is the shutdown sequence. Every Bazarr disconnect is followed by a
matching "is connected" within 20-35 seconds, and they cluster at 11:04-11:12
UTC on consecutive Mondays.

The last two were one external outage: Tokyo Toshokan behind Cloudflare returned
522, and Prowlarr's own 429 backoff for it propagated to Sonarr. Suppressed
rather than removed, because unlike tvsubtitles — disabled outright on
2026-08-14 once its domain went permanently SERVFAIL — this indexer works ~88% of
the time and has done so since May. **Dead gets removed, flaky gets suppressed.**

**One finding was the file's own defect class, self-inflicted.** The prompt
clause for the Cloudflare rule already said "Cloudflare 5xx (52x)" in so many
words — but the enforcing regex required a ray id or a `<center>nginx</center>`
tag, and Cloudflare's minimal error body is the single line `error code: 522`
with neither. Prompt asking, rule not enforcing: exactly the C-07 shape
`rea-noise-classes.yaml` was created to make impossible. Now line-anchored, so
our own services quoting an error code mid-line still page.

Twenty-two noise classes became twenty-five. Every one carries measured evidence
rather than an assumption, and every one is pinned by a near-miss test asserting
the sibling shape that *is* a real fault still pages.

## 2026-08-17 — Two alerts that were describing the past

Two entitlement-gate signals were firing every day about conditions that were
either normal or self-inflicted, and both were fixed by changing what the code
believes rather than by muting a channel.

**Welcome is the floor, not content.** `QFlix - Welcome` holds one video that
says "go to Patreon and activate your subscription", so `full_access_ids()`
subtracts it: the two access levels are disjoint by construction, and an
entitled member must never be able to see the pitch for something they already
pay for. But the grant branch's short-catalogue rail — the guard that refuses to
reduce an entitled member when plex.tv returns a truncated section list —
compared `full_ids` against the member's **entire** share. A member who lapsed
and came back holds full + Welcome, which is full + 1, which the rail read as
"plex.tv returned fewer sections than this person holds" and refused. The write
it cancelled was the write that would have dropped Welcome. So the state was
**self-sealing**: the member sat entitled and pitched forever, and the alert
re-fired daily. The comparison now subtracts the floor from both sides —
truncated polls are still refused, and dropping Welcome from an entitled member
is correctly not a reduction at all.

**`NEVER SEEN` was demoted from a page to a field.** It means the entitlement
service has no record of a household's `billing.holder` *at all*, and it used to
page because the service's universe and the QFlix roster were the same set of
people, so never-seen was almost always a typo. That premise is gone — the
Patreon behind the service now carries non-QFlix members, and QFlix carries
households paying on rails the service cannot see. Never-seen became an ordinary
steady state for a growing slice of the roster, and because `expired` is
terminal, it was a permanent daily page per household about a fact that was not
going to change. The fact is kept (`Plan.never_seen`, the `--json` plan, and the
`reason` string) and the page is dropped. The rare actionable form of the signal
still pages: an **ever-entitled** declared payer going never-seen means the sync
projection died, and that is `payer_oracle.judge()` row 3, unchanged.

Both alerts had been added deliberately, nine days apart, for reasons that were
correct when written. Neither was wrong about what mattered — they were wrong
about the base rate.

## 2026-08-16 — Four apps nobody opened

Kavita, Komga, Calibre-Web and Audiobookshelf are gone. All four were
bulk-installed on 2026-05-08 and never used: at retirement every backing
directory was still empty — `~/media/{Books,Audiobooks,Comics,Manga,Podcasts}`
totalled **24 KB between them**. That is four services being patched, probed
every 60 s, monitored by four Kuma push monitors, auto-healed on failure and
capable of paging the operator at 3am, in service of zero readers.

**The ordering was the whole job.** Homarr's decommission in July went
uninstall-first and produced a 31-alert storm: the app died, its port stopped
answering, and the pusher — which had no idea the app was meant to be gone —
kept probing and reporting DOWN. So this ran strictly backwards from that.
Manifest entries were removed and `manitoba-maint-pusher` restarted **first**
(it loads `apps.yaml` once at startup, so a restart is mandatory, not
cosmetic); only then were the four Kuma monitors deleted; only then
`app-<name> uninstall`. The paging window between "pusher stopped pushing" and
"monitors deleted" was **about three minutes**, and the four push monitors did
fire once inside it.

**The trap this could have walked into.** `lib/ucc.py`'s UCC maintenance-gate
detector probes `app-<probe_app> start` every five minutes to decide whether
Ultra.cc has the slot in maintenance — and its probe app was **kavita**, with
no `ucc.probe_app` secret ever written to override it. Uninstalling kavita
would have pinned that detector at `probe-error` permanently, and every
window-aware job in the fleet reads its verdict. Repointed to `sonarr` (secret
+ `_DEFAULT_PROBE_APP`) and verified live before anything was removed.

Also removed: the nightly `prune-text-libraries.sh` cron and its `jobs.yaml`
entry, the whole `library-rescan*` family (their only callers, Readarr and
Mylar3, were purged back in May — confirmed by checking that no surviving *arr
has a single `CustomScript` notification), the four apps' secrets from **both**
`~/secrets/` and `~/.opt/secrets/`, their push-token keys, and three orphaned
nginx `proxy.d` fragments that survived the uninstall still pointing at dead
ports — one of which had been squatting a global `location /assets/`.
`deploy-drift.sh` lost its `is_generated` exemption too: it excused a file that
no longer exists, and an exemption outliving its file is just a hiding place.

Media files were left on disk. If anyone ever asks for the shelves back, it is
a fresh install, not an excavation.

## 2026-08-16 — The twelve-finding morning

A REA page arrived carrying twelve fields that boiled down to four root
causes, and the triage fixed all four plus the auditor that mis-told the
story. Kometa had been throwing twelve error lines every night since May
because its generated config referenced blank `metadata: {}` stubs — the
stubs and their `metadata_path` keys are gone, libraries run
operations-only, and the nightly run now finishes with zero errors. Seerr's
`UNIQUE constraint failed: media.tvdbId` turned out to be a Plex anthology
item carrying three tmdb guids that resolve to one tvdbId (benign, upstream,
no local lever) and Tdarr's daily `handbrakePath not working` self-test is
permanent on a slot where HandBrakeCLI cannot exist — both became
enforcement-layer noise classes, each excerpt-scoped with a sibling negative
lookahead so the REAL siblings (an `ffmpegPath` failure, a different
constraint column) still page even when bundled into the same excerpt. And
the Plex EAE-timeout finding was 3.5 days stale: PMS rotates weekly and
month-name dates defeat lexical comparison, so plex_errors now enumerates
the fresh window as a literal-date alternation (fail-open guard included) —
measured live, 1012 ERROR lines to 482 fresh, the stale burst gone.

The same audit widened REA's reach and the new reach paid immediately:
kavita, komga, calibre-web, listmonk, upgradinatorr and stream-stats logged
to files no source ever read, and the first collection from listmonk's
sync.log exposed that plex.tv had retired `/api/v2/friends` (HTTP 410) —
the nightly subscriber sync had been silently one-legged for weeks, riding
on Seerr alone. Switched to the legacy `/api/users` XML endpoint: eleven
Plex accounts back in the sync, zero errors. A same-day follow-up taught
journal_errors that a `Failed to start` line whose unit systemd no longer
holds failed is history, not news — every maintenance action used to echo
for 24 hours. Two hardening lessons rode along: one apostrophe in a
`bash -c` comment killed the entire remote fetch (a real `bash -n` parse of
the generated heredoc now gates the suite), and a UTF-8 console made the
stdin writer prepend a BOM that remote bash read as a command (explicit
BOM-less bytes now).

## 2026-08-07 — A gate that freezes instead of draining

QFlix is now tied to the Starhold entitlement API. The operator invites friends
by hand off the form at `qflix.starhold.dev`; a 15-minute reconciler watches the
Plex share flip to accepted, provisions a Seerr account with **permissions 0**,
and thereafter grants or withdraws access to match
`entitlements.starhold.app`. It ships **inert** — timer running, Kuma monitor
green, roster `armed: false`, no `--execute` drop-in, zero mutations.

Access is an **AND**: *invited by the operator* **and** *currently entitled*.
That is why it gates on the bare `entitled` boolean and not on a pledge amount —
the roster is already the allowlist, so a supporter nobody invited still has no
Plex share. No `qflix` reward was added; tier policy stays a human judgement.

**The load-bearing decision.** The integration guide says *fail closed, never
grant on error*. That law is correct for a system that only grants, and it is a
**mass-eviction button** in one that also revokes — a DNS blip becomes "every
member cancelled at once". So `lib/entitlement.py` returns **YES / NO /
UNKNOWN**, never a bool, and exposes `grants` and `revokes` which are
deliberately *not* complements. Both are false for UNKNOWN. An entitlement API
outage **freezes** the system rather than draining it. Eighteen injected faults
— refused connection, DNS, TLS, 401/403/429/500/502, HTML error page, truncated
JSON, missing field, wrong type, stale-no — each assert `revokes is False`.

**Three live facts the design got wrong until the APIs were actually read.**
`library_section_ids` takes `Section@id`, not `Section@key` — passing keys
shares *nothing*, silently. An **empty** list is not "share nothing"; plex.tv
reads it as *unshare this server*, which deletes the share and **evicts** the
person, so `set_sections()` refuses `[]` unconditionally. And Seerr ran
`newPlexLogin: true` with a full-member `defaultPermissions`, so a friend who
signed in before the cron fired **self-provisioned a fully enabled account** —
a race no polling interval can win, closed structurally by setting
`defaultPermissions` to 0 so accounts are born disabled.

**Then a 46-agent adversarial review found the bug the 97 passing tests were
hiding.** Anchoring the arrival clock to Plex's real `acceptedAt` was a genuine
improvement that quietly turned the launch-cohort fallback into a deadline in
the **past**: with `amnesty_until` missing or mistyped, it computed
`acceptedAt + 30d`, and `acceptedAt` is months ago for every existing member.
One typo in one roster key would have reduced the entire membership on the first
armed run. The test passed because it seeded the bare-email form (anchors at
*now*); production seeds the pair form (anchors *historically*). Forty-one
findings, twenty-three refuted, **eighteen fixed** — including a lapse grace
that was never granted on the run that started it, roster errors quoting member
emails into Kuma, and a run lock the spec promised but nobody wrote.

Live end-to-end on the crash-test account: **15/15**, restored to its exact
before-state. `manifest 73 / kuma 73 / matched 73, no drift`.

## 2026-08-07 — Seventeen scheduled things the dead-man could not even describe

A fleet audit across four dimensions — stable, reporting, monitored, logged —
found no broken components. It found something more durable: a **vocabulary
bug**. Three of its confirmed gaps were not oversights but consequences of one
enumeration boundary that could not express what was actually running.

**The boundary.** `manifest/jobs.yaml` is the timer↔dead-man ledger, and its
`timer:` field had to resolve to a **repo-tracked path**. Anything scheduled by
another mechanism was therefore not merely unmonitored — it was *inexpressible*.
Declaring an installer-generated unit raised `orphan-job-entry`, so the ledger
actively punished honesty about it.

Diffing `systemctl --user list-timers` (53 live) against the ledger (47
declared) — the diff nobody had run — surfaced **seven**: `buildarr`, `kometa`,
`logrotate`, `recyclarr`, `tdarr-node-pause`, `tdarr-node-resume`,
`upgradinatorr`. All written by configure-script heredocs, none in git. And
because `timer-liveness.sh` derives its unit list from those same `timer:`
paths, the same seven were outside the **live** check too. Plus **ten crontab
entries** in a scheduling plane the ledger does not model at all.

**Fix.** Entries may now declare a bare `unit:` instead of `timer:` — adjudicated
to the identical standard through a helper extracted from the inline block
rather than a second copy of it, never cross-checked against the tracked-file
set, and declaring *both* or *neither* is itself a finding so the new vocabulary
cannot be used to evade the path check. `timer-liveness.sh` consumes it too, so
declaring a unit causes something to actually watch it. Live: **46/46 → 53/53**
timers loaded, active and scheduled.

**The sharpest find.** `tdarr-node` is deliberately stopped 18:00–23:00 UTC so
transcoding does not compete with the streaming peak. Every surface that could
notice that pause *failing* is blinded during exactly that window, correctly:
`pusher.py` pushes "Tdarr Node" **up** and skips probe and recovery inside it
(without which it auto-healed the node ~2 min into every pause), and
`tdarr-healthcheck.sh` holds its stall threshold above the 5 h pause. So a
disabled or rebuilt-away `tdarr-node-pause.timer` let the node grind through the
busiest streaming hours with **every monitor green**, and the pause half had no
dead-man: a stuck-*paused* node reds when the window closes, a stuck-*running*
one never does.

`canary-tdarr-pause-integrity` asserts the missing direction — inside the
window, the node must be INACTIVE. Deliberately its own module rather than an
inverted predicate inside `pusher.py`: that file is the alerting hot path for all
35 app monitors, and a bug in a new branch there pages falsely on every app,
every cycle. The window is read from `manifest/apps.yaml`, never restated — that
number already lives in three places. First hour is grace, reported as a named
skip. Mutation-proved against real state: forcing the enforced hour while the
node was genuinely running fired exit 1.

**Also closed.** `upgradinatorr` was the only cron-class app in `apps.yaml`
missing from `stale-log-watchdog.sh`, and its own monitor cannot cover the gap —
`_probe_systemd_oneshot` reads the unit's `Result`, and `Result=success` from
three months ago is indistinguishable from five minutes ago, so a timer that
stopped being scheduled reads green forever.

**Corrections the audit's own critic earned.** `listmonk.service NRestarts=80`
looked like the one stability defect; it is cumulative and the unit has been up
since 2026-07-08 with no restart events in 7 days. The fleet has zero current
stability defects. And `recyclarr`/`maint-window` reading zero in vlogs are not
routing breaks — one is weekly, the other Monday-only. Alert delivery is clean:
zero of 70 active monitors lack a notification channel.

## 2026-08-06 — The anime Bazarr held zero series for twelve days, green the whole way

Anime and Anime Movies got no subtitles between 2026-07-25 and 2026-08-06.
bazarr2 was up, answering its web UI with a 200, pushing a healthy heartbeat,
and storing nothing at all.

**Mechanism.** One row went missing. `table_languages_profiles` was emptied on
2026-07-25 while `config.yaml` kept naming profile 1 as both
`serie_default_profile` and `movie_default_profile`. Every series Bazarr synced
from Sonarr2 was stamped `profileId=1`, that FK pointed into an empty table, and
the insert failed:

```
ERROR (series:227) - BAZARR cannot insert series /home/.../Anime/Cowboy Bebop
  because of (sqlite3.IntegrityError) FOREIGN KEY constraint failed
```

`table_shows` therefore stayed at **0** — and because `table_episodes` carries
its own FK to `table_shows`, every episode insert then failed against the empty
parent, at which point the sync job died on `'NoneType' object has no attribute
'episode_file_id'`. Three failures deep, one missing row. It ran hourly for
twelve days and logged **8,485** `FOREIGN KEY constraint failed` errors. The
same event also cleared every enabled language, so even a surviving profile
would have subtitled nothing.

**Why nothing caught it.** bazarr2's app monitor probes the web UI. The web UI
was genuinely fine — Flask was serving, the API answered, `/system/status`
returned a version. Nothing in the monitoring set asked the only question that
mattered: *does this subtitle daemon actually hold any content?* An HTTP 200
from a service that stores nothing is indistinguishable from health at the
transport layer, which is the entire blind spot.

What eventually surfaced it was the Random Error Audit flagging one FK line at
**1 of 3** model confidence — twelve days late, and by luck rather than by
design. That is not a monitoring system; that is a lottery ticket that happened
to win.

**Fix.** Profile 1 (`English`, mirroring bazarr-1) recreated through Bazarr's
own settings API rather than a raw SQLite INSERT — Bazarr caches the profile id
list in memory and a direct write would have diverged from the running process.
`en` re-enabled in the same call. A forced `update_series` + `update_movies`
brought in 3/3 series (75 episodes) and 3/3 movies-with-files, all carrying
`profileId=1`, with zero errors logged afterward.

**Guard.** `canary-bazarr-ingest`, hourly, over **both** instances. Three
predicates: a **dangling default profile**, **zero enabled languages**, and
**ingest stalled** (the *arr holds items, Bazarr holds none). The profile
predicate is written as a dangling *reference* rather than "the profiles table
is empty", because deleting and recreating a profile in the UI assigns a fresh
id and leaves the config pointing at the old one — a state an emptiness test
reads as perfectly healthy. Mutation-proved on arrival: wiping the profiles
table fires it, renumbering 1→7 fires it (at `profiles-in-db-1`, which is what
an emptiness check would have waved through), disabling all languages fires it,
emptying `table_shows` fires it, an unreadable DB exits 2 rather than passing
clean, and an unmutated scratch copy still passes.

Bazarr's `Error trying to get releases from Github` rate-limit line, flagged in
the same alert, was classified as noise across all three REA policy surfaces.
It is the unauthenticated GitHub API's 60-requests-per-hour **per-IP** quota
being spent by other tenants of this shared seedbox, and it is cosmetic by
proof rather than assertion: every Bazarr here runs `--no-update`, so the
release list is display-only. Authentication is not available as a fix —
`check_update.py` passes no headers and has no token setting, and
`bazarr2-sync.timer` would revert a patched call site within the hour. The rule
is anchored to the Bazarr repo URL, so a rate-limit against any other GitHub
endpoint still pages.

## 2026-07-29 — The dashboard served a dead app shell for 22 hours, green the whole way

The public board at `/` looked fine. It was not fine: for roughly 22 hours it
served an HTML shell that could not hydrate. No Support modal, no live refresh,
no client-side navigation. Some people saw a working dashboard and some saw
nothing, which is the tell — browsers with a warm cache kept running off the
stale-but-*consistent* June-28 shell, and only a cold load exposed the break.

**Mechanism.** `build/` on the box was rewritten at 01:33 and again at
03:31–03:32. The node process serving it — PID 15178 — had been running since
2026-07-08 21:14 and was never restarted. SvelteKit's adapter-node hands static
assets to **sirv, which snapshots its file manifest exactly once, at process
start**. Files created after that moment do not exist as far as the running
server is concerned. So 6 of the 10 `/_app/immutable/*` modules the freshly
rendered shell referenced returned **404** while sitting on disk at mode 644:

```
app.CGGeqWLt.js   2830 bytes, present on disk   ->  HTTP 404
```

sirv also precomputes `Content-Length`, `ETag` and `Last-Modified` at boot, so
the four assets it *had* indexed — and the HTML document itself — advertised
their old byte counts while streaming the new bytes. Chrome aborted the document
with `net::ERR_CONTENT_LENGTH_MISMATCH` and navigation never reached
`domcontentloaded` (60 s timeout). Two distinct symptoms, one cause.

**Why nothing caught it** — the part worth internalizing. Three independent
guards pointed at this exact surface and all three were structurally incapable
of seeing it:

1. **The app monitor probes `/healthz`.** `qflix-dash`'s manifest health kind is
   `http_root` with `path_override: /healthz`. The stale in-memory server
   answers that forever, so the pusher's probe never failed, `recovery.trigger_async`
   never ran, and "QFlix Dashboard" stayed green.
2. **The canary and the smoke grepped a marker that outlives hydration.**
   `scripts/canaries/mobile-ux.sh:29` and `scripts/smoke-test.sh:120` counted
   occurrences of `data-qflix-dash`. That string is emitted by the *server-side*
   render, so a dashboard with zero working JavaScript scores a perfect green.
3. **The installer shipped the build and then asked the old process how it was
   doing.** `scripts/configure/90-qflix-dash-install.sh` used
   `systemctl --user enable --now qflix-dash.service`. `enable --now` **starts a
   stopped unit but does not restart a running one** — so step 2's `scp` of the
   new `build/` landed under a process that would never read it. The verify step
   then probed `/healthz` and `/api/status`, both answered happily by that same
   stale process, and the installer reported success.

Every layer was honest about what it measured. None of them measured whether the
bytes the page asks for are bytes the server will hand over.

**Fixes:**

- **The deploy path now restarts, and its verify asserts the real invariant.**
  `enable --now` became `enable` + `restart` — `restart` also starts a stopped
  unit, so it is a strict superset and just as idempotent (the same reasoning
  `lib/recovery.py` already records for using restart over start: a process that
  is alive but degraded is a no-op under `start`). The verify step now fetches
  the loopback root, extracts **every** `/_app/immutable/*` reference from the
  served HTML, requires all of them to return 200, and compares the document's
  advertised `Content-Length` against the bytes delivered. A deploy that leaves a
  dead shell now **fails the install** instead of printing `healthz=ok`.
- **New `dash-asset-integrity` canary** (every 15 min, `Canary Dash Asset
  Integrity`) — the durable half, because the next stale-manifest cause will not
  necessarily be the installer. Two predicates, deliberately independent:
  *asset resolvability* (every referenced `/_app/immutable/*` must resolve 200
  from the process that served the shell) and *Content-Length agreement*. The
  second is **not** implied by the first: sirv *did* index the files it knew
  about at boot, so a file rewritten in place at the same path still returns 200
  — just under a stale length. The 404 sweep can be entirely clean while browsers
  still refuse to parse the document.
- **A narrow self-heal, and an explicit refusal.** A 404 whose file **exists**
  under `~/.apps/qflix-dash/build/client/` is diagnostic of a stale in-process
  sirv manifest and of nothing else, so the canary fires one
  `systemctl --user restart qflix-dash` — capped at one per 24 h by a durable
  epoch latch, suppressed inside the Monday 11:00–15:00 UTC maintenance window
  (lockfile *and* wall-clock legs, as in `qflix-torrent-janitor.py`), stamping the
  latch only when a restart was actually issued, and **re-fetching afterwards** so
  it never reports a heal it did not verify. A 404 whose file is **absent** is a
  partial deploy: it alerts and does not restart, because a restart cannot fix
  it. Same refuse-on-the-wrong-signature discipline as `flaresolverr-canary.py`.
- **Wired at all five points, not four.** Manifest entry with the full rationale,
  both systemd units, installer staging + unit install + `enable --now` on the
  timer, and — the line that makes "committed but inert" impossible — the name
  appended to the installer's canary-timer smoke loop, so a missing timer fails
  the install gate. Kuma provisioning needed no code: `bootstrap-kuma-monitors.py`
  iterates `manifest.canaries()`, derives the 1500 s heartbeat from the
  `every-15min` schedule, captures the push token as `canary-dash-asset-integrity`
  (the exact key `cli.py` reads), and `_ensure_notifications_attached()` runs last
  on every invocation, so the new monitor cannot be born mute.
- **Corrected two count sites that were already stale.** The operator-visibility
  mermaid diagram still said 54 push monitors (the 2026-07-29 pass fixed the
  high-level diagram and missed this one) and labelled the remainder `+ 9 more
  canaries` against a real remainder of 14. The timer count in the at-a-glance
  table was understated by one for the same reason.

> Diagnostic note: `enable --now` is correct and idempotent on a **timer** — a
> timer has no long-running in-memory state to go stale. It is only dangerous on
> a **service** whose process caches something at start. The distinction is what
> made this bug survive dozens of clean-looking installer runs.

Doc counts were not hand-chased: `tests/unit/test_doc_counts.py` derives them
from the manifest and named all six stale sites (README table + prose + repo
layout, inventory, FAQ deck-sub + count + canary table, `canaries/README`).
Canaries **19 → 20**, manitoba Kuma monitors **61 → 62**. Suite **1113 passed,
5 skipped** with the wiring in place; `kuma audit` will declare manifest 62 =
matched 62 once `bootstrap-kuma-monitors.py` has created the new monitor.

### Adversarial review of the above, same day — seven more defects, five of them in the fix itself

The change above was put through a hostile review before it shipped. It found
seven real defects, every one reproduced by running the shipped artifacts rather
than reading them. Two reviewer findings were duplicates of others, and two
proposed mutants turned out to be behaviourally equivalent to the code they were
attacking — those are called out below rather than papered over.

**1. The installer would have aborted before installing the new timer.** This is
the one that mattered most, because it would have shipped the guard *inert* —
the precise failure the five-point wiring exists to prevent. Step 7's unit-copy
loop iterates 60 unit filenames and `cp -f`s each out of `~/scripts/maint/systemd/`
under `set -euo pipefail`. Four of those names —
`manitoba-maint-canary-tdarr-{scanner,healthcheck}.{service,timer}` — were in
the loop, in the `enable` list and in the smoke gate, but had never been added to
the **tar staging list**, so they do not exist on the box. Confirmed read-only:
`~/scripts/maint/systemd/` holds 61 files and not one of them is a tdarr,
sab-stall, ucc-gate or dash-asset unit. Replaying the heredoc verbatim under a
fake `$HOME` pre-populated with exactly what the staging list names:

```
cp: cannot stat '.../manitoba-maint-canary-tdarr-scanner.service'
--- heredoc exit code: 1 ---
units installed: 49        dash-asset-integrity.timer MISSING
```

Entry #50 of 60 kills the remote shell, so `daemon-reload`, all 20 `enable --now`
lines and the smoke gate never run. Worse than "no coverage": Step 4.5 runs
*before* Step 7 and had already created the `Canary Dash Asset Integrity` monitor
with both notification channels attached, so a deploy would have left a live
monitor with a 1500 s heartbeat and nothing pushing to it — a permanent Discord
page, plus zero coverage. After the fix the same replay installs all 62 units and
exits 0.

While in there, `sab-stall` was wired too. It had shipped on 2026-07-19 with a
manifest entry, a script and both units and **zero** installer wiring — never
staged, never installed, never enabled, and the repo read as though usenet stalls
were covered.

**2. Every counting smoke gate was dead code.** `CT=$(sshm "... | grep -c ...")`
is a bare assignment, so it inherits the command substitution's exit status — and
`grep -c` exits **1** when it counts zero. Under the installer's `set -euo
pipefail` the exact condition each gate exists to catch (a timer that is *not*
scheduled) terminated the installer **at the assignment**, so the
`gate ... fail` branch below it was unreachable. With `2>/dev/null` also
swallowing ssh's stderr, the operator got a bare `rc=1` and no clue which check
failed. Demonstrated against the live box using the genuinely-undeployed timer as
the natural zero case:

```
BEFORE:  replay exit=1        (nothing printed at all)
AFTER:   GATE canary-timer-dash-asset-integrity  fail  timer not in list-timers
         GATE canary-timer-movie                 pass  scheduled
         LOOP COMPLETED
```

Seven sites shared the pattern; all now route through a `remote_count` helper
that always yields an integer.

**3. The 24-hour breaker deleted itself whenever the state dir was unwritable.**
`stamp_latch()` swallowed its write error and returned `False`; the caller only
*logged* that. `heal_cooldown_active()` then failed **open** on the absent latch,
so a repairable fault produced an unattended `systemctl --user restart qflix-dash`
on every 15-minute tick — 96 a day — and left no record, because the narrative log
and `events/*.jsonl` die on the same `ENOSPC`. Not hypothetical on this slot:
`quota.sh` exists because the disk reaches 90 %. Two-arm proof, one variable
changed:

```
latch unwritable:  3 ticks -> 3 restarts
latch writable:    3 ticks -> 1 restart
```

The stated backstop did not exist either: `MIN_UPTIME_S` was 120 s against an
`OnCalendar=*:0/15` timer, so measured uptime at the next tick is always ~900 s
and the cold-start guard could never fire. Both fixed. The latch is now
**reserved before the mutation** — written atomically (tmp + fsync + `os.replace`)
and read back — and the restart is *refused* with `dash-heal-latch-unwritable` if
it will not persist, because a breaker that is not durable is not a breaker.
Every path that turns out not to have issued the restart **releases** the
reservation, so council defect D1 (a breaker spending its whole budget on a
no-op) stays fixed. `MIN_UPTIME_S` is now derived as two timer ticks, and a test
pins the tick literal against the unit's own `OnCalendar`.

**4. One dropped response restarted a healthy dashboard.** `record()` promoted
any single `IncompleteRead` straight to the repairable bucket with no
corroboration. A fixture that over-declared `Content-Length` on exactly the first
request produced `STAGE=dash-healed ... restarted-and-RE-VERIFIED-healthy` — it
restarted a fine dashboard, claimed to have repaired a fault that never existed,
and burned the 24 h latch, so a *real* incident in the next 24 h would have needed
a human. The 404 leg's licence for single-cycle escalation is sirv's manifest
being immutable for the process lifetime; that argument does not extend to body
delivery, which one cycling nginx worker can break transiently. A mismatch is now
**re-probed once** before it is believed. A genuine stale sirv stat tuple lies
identically forever, so the re-probe confirms it and the real fault still heals on
the first cycle; noise resolves to inconclusive and never touches the breaker.

**5. A 200 whose body never arrived was reported as `PASS`.** When the mid-body
read raised anything other than `IncompleteRead`, `received` stayed `None`, so the
probe matched neither the transport bucket (status was 200, not 0) nor the length
predicate (which needs a number) — it fell through **every** bucket and counted as
healthy. Against a fixture answering `200`, `Content-Length: 5000`, ten bytes and
then a stall, the shipped canary printed:

```
PASS: dash-asset-integrity refs=3-probes=4-enc=identity-all-200-and-length-consistent
```

for an asset no browser can execute — the exact false-green class this canary was
built to eliminate, inside the canary. It now has its own bucket and stage
(`dash-asset-unread`), is retried once because body delivery *is* transient, and
alerts without restarting: headers-then-stall is a wedged worker, not stale
in-process state.

**6. The hardened verify raced node's readiness.** `qflix-dash.service` is
`Type=exec`, so `systemctl --user restart` returns at `execve`, not at `listen()`
— confirmed on the box, where `ExecMainStartTimestamp` and `ActiveEnterTimestamp`
are the same instant while "Listening on 127.0.0.1:*" lands in `app.log` later.
The new gate curled `/healthz` immediately afterwards with no settle and no retry,
so a deploy that had in fact succeeded would `FATAL` on connection-refused. Every
sibling installer settles first; this one now polls, which costs nothing on a
healthy deploy:

```
BEFORE:  FATAL: /healthz returned HTTP 000        exit=1  elapsed=1s
AFTER:   healthz=ok ... assets=3/3 resolve 200    exit=0  elapsed=6s
```

**7. Found while testing the fix, not reported by the review.**
`CODE=$(curl ... -w '%{http_code}' || echo 000)` **concatenates** on a
mid-transfer failure: curl prints the status it did receive *and* the fallback
appends, so a truncated 200 came out as `200000`. The root gate then aborted with
`loopback root returned HTTP 200000` — the wrong diagnosis, and it aborted
*before* the Content-Length predicate that exists specifically to name that fault.
Now:

```
FATAL: document Content-Length=328 but 288 bytes delivered (curl rc=18)
       - stale sirv metadata; the running process predates this build
```

The same pattern was fixed in the smoke test's landing-page gate, where a 200
with no `Content-Length` and a broken transfer had been a free pass.

**8. Three contradictory unit counts, all stamped with the same date.** The
at-a-glance table said 45 timers while the repo-layout comment nine lines of prose
later and the public FAQ both said 43. Git history shows those figures have moved
in lockstep through every commit that touched them (36/30 → 55/43), so they are
one measurement, not three populations — and the derivation offered for the bump
does not survive checking. Measured read-only instead:
`~/.config/systemd/user/` holds **56 services + 44 timers** today (57 + 45 once
this canary deploys). All three sites now say 44, the re-count instruction names
the exact command, and a new `test_doc_counts` anchor asserts the three agree —
the mechanism RULE 4 exists for, applied to a number the manifest cannot derive.

**The durable fix for the class, not just the instance.** `tests/unit/test_canary_wiring.py`
derives the required wiring from `manifest/apps.yaml` and asserts, for **every**
canary: both units exist, the service unit's `ExecStart` names the canary by its
manifest key, the script is tar-staged, both units are tar-staged, the unit is in
the cp loop, the timer is enabled, and the name is in the smoke gate — plus the
closure property that actually caused the abort, *every unit the installer copies
or enables must be tar-staged*. Seven mutants restoring each historical omission
are all caught. That is what makes the three-time-repeated "committed but not
scheduled" failure a test failure from now on instead of a reading exercise.

**Two reviewer claims rejected, with evidence.** A proposed mutant that removed
the sweep's `status == 200 and body is None` branch survived the suite — because
it is behaviourally equivalent: `main()` checks the `unread` bucket *before*
`inconclusive`, so that branch was dead code. It was deleted rather than tested
around, and replaced with a comment pinning the ordering that makes the deletion
safe. Separately, two pairs of findings (installer abort; breaker fail-open) were
the same root cause reported twice from different angles, and are fixed once.

Suite **1180 → 1209 passed, 6 skipped**. 10/10 canary mutants and 7/7 wiring
mutants caught. Nothing was written to the box: `qflix-dash` is still
`MainPID=237679`, `NRestarts=0`.

### Completeness pass, same day — the *fix* was the unguarded half

Everything above was verified by re-deriving it from the working tree. The five
wiring points hold for all 20 canaries, the units are byte-identical to the
`ucc-gate-stuck` precedent, the self-heal genuinely gates on the window before
the breaker and reserves the latch before mutating, the live box confirms the
documented **56 services + 44 timers**, and the canary passes against the healthy
dashboard. One thing did not hold.

**The deploy-path fix — the root cause, the half that actually stops this
recurring — had zero test coverage.** Proven by mutation against the full suite:

```
revert `restart` -> `enable --now`      (the literal root cause)  1209 passed
delete the installer's asset sweep                                1209 passed
neuter the smoke landing-page predicates back to a marker count   1209 passed
```

Three separate reversions of the incident fix, and the suite never blinked. That
is the same defect the canary exists to prevent, aimed at the repair instead of
the guard: the repo *reads* as though the deploy path is fixed, and nothing would
notice if it stopped being. RULE 3's "committed but not scheduled is worse than
no guard" applies verbatim to "committed but not pinned" — the canary half was
mutation-verified to death while the half that removes the fault was held in
place by nothing but the diff.

`tests/unit/test_deploy_path.py` closes it in two tiers. **Structural** pins the
properties whose deletion was invisible: `restart` not `enable --now`, the verify
extracting *and probing* `/_app/immutable` references, the Content-Length
predicate, the exists-vs-absent discrimination, the readiness poll, and the smoke
gate actually *consuming* the predicates it computes (computing one and not
gating on it is indistinguishable from not computing it). **Behavioural**
extracts the installer's remote verify heredoc verbatim — located by content, so
restructuring the installer fails loudly rather than silently exercising the
wrong block — and runs it under a fake `$HOME` against a real loopback server
that reproduces the incident signature: shell renders, marker present,
`/healthz` 200, and a referenced module 404s while the file sits on disk. The old
verify reported success on exactly that fixture. 9/9 mutants caught.

**One live defect found by the new guard on its first run.** The readiness poll
added in finding 6 above still carried the `|| echo 000` concatenation that
finding 7 claims to have eliminated:

```
HZ=$(curl -s -m 5 -o /dev/null -w '%{http_code}' "$BASE/healthz" || echo 000)
  -> HZ=[000000] on a refused connection, verified by running it
```

The poll still behaves (neither value equals `200`), but the `FATAL` below it
then reports a nonsense status and sends the operator after the wrong fault —
the same wrong-diagnosis class, in the fix for that class. Normalised the same
way as its two siblings.

Suite **1209 → 1222 passed, 6 skipped**. The box remains untouched:
`MainPID=237679`, `NRestarts=0`, public root 200, and no
`~/.opt/maint/dash-asset-integrity/` or canary timer exists there yet — this
change is **not deployed**, and the guard is inert until it is.

## 2026-07-28 — 32 of 60 Kuma monitors could go red in total silence

Found while answering a simple question: *can I close this window?* Verifying
that the new `tdarr-healthcheck` canary could actually reach the operator —
rather than assuming it — turned up two more silent-failure layers stacked
underneath it. Neither would have announced itself.

**1. The canary pushed nowhere, and exited 0 doing it.** `manitoba-maint canary
push` reads `~/secrets/kuma-push-tokens.json`; the token had been deployed to
`~/.opt/maint/kuma-push-tokens.json`. When a token is missing the CLI returns
the canary's own exit code and simply doesn't push — no warning, no non-zero.
Monitor 108 had **zero heartbeats** across three successful-looking `exit=0`
invocations. Same shape as the 2026-07-19 reaper token gap. Token deployed to
the path the CLI actually reads; verified a real beat now lands carrying the
canary's message.

**2. `_ensure_autoheal_webhook` only ever attached itself once.** It creates the
webhook with `applyExisting=True`, but every subsequent run hits `[skip]` — so
every monitor created *after* that first run was born with **no notifications at
all**. Not just no Discord: no auto-heal webhook either, which is precisely what
that function's own docstring warns about (*"Kuma down events never reach
manitoba-maint-webhook, so lib.recovery never fires"*).

By today that was **32 of 60 active monitors** — 15 of 18 canaries, the
`QFlix Fleet` storm aggregate, the `Manitoba Pusher` self-heartbeat, all four
self-pushing janitors, plus real apps (SABnzbd, VictoriaLogs, QFlix Dashboard,
Bazarr 2, Upgradinatorr). Every one of them could have gone red without pinging
anyone or triggering recovery.

**Fix:** new `_ensure_notifications_attached()` reconciles the default channel
set onto every active monitor and runs **last on every invocation**, after all
monitors exist — so a monitor added later can never again be born mute. The
channel set is derived from Kuma's `isDefault` flags rather than hardcoded.
Applied via the socket.io API, not SQL, because Kuma 2.x caches monitors in
memory and direct DB writes diverge from that cache.

Repaired 32/32; re-run reports 0 (idempotent); DB confirms **0 of 60 active
monitors without notifications**.

> Diagnostic note: reading `kuma.db` with `mode=ro` does **not** see the
> write-ahead log, so recent heartbeats are invisible and every monitor looks
> stale. Copy `kuma.db` + `-wal` + `-shm` and read the copy.

## 2026-07-28 — Tdarr health checks: 100% dead and silent for 68 days

A full Tdarr audit. Transcoding was healthy; the **health-check pipeline had
never once succeeded** since the libraries were built on 2026-05-21 — **2,866
failures across 54 days, 0 successes, `healthCheckScore` 0.000**, 242 files
parked at `HealthCheck=Error`, and not one alert in 68 days.

**Root cause.** The libraries carried Tdarr's stock `handbrakescan=true`, so
every check spawned `HandBrakeCLI -i <file> --scan`. HandBrakeCLI does not exist
on this rootless Ultra.cc slot, and never did:

```
Subworker:a.Error executing binary: HandBrakeCLI Error: spawn HandBrakeCLI ENOENT
```

`add_library()` copies Tdarr's own `libraryDefaults` dict wholesale, so all three
libraries inherited a HandBrake health check onto a box with no HandBrake.

**Why it stayed invisible for 68 days** — the part worth internalizing. The
failure is *orthogonal* to transcoding: transcodes use the bundled
`ffmpeg-static` and were succeeding the entire time (1,168 successes over the
same window). So every surface an operator would glance at read healthy — unit
states, the dashboard, the Kuma app monitors, even the `tdarr-scanner` canary
(which watches the startup FFprobe/Exiftool probes, and those genuinely were
fine). Nothing in the fleet was watching the one number that was wrong. A
subsystem can be 100% dead while every adjacent signal is green.

**Fixes:**

- **Engine switched to ffmpeg** on all three libraries (`ffmpegscan=true`).
  Verified against Tdarr's own `worker1.js`: `handbrakescan` / `ffmpegscan` are
  the two mutually exclusive health-check engine branches. `ffmpeg-static` is
  present, already carries every transcode, and full-decodes at ~20x realtime
  here (~2.5 min for a 50-min episode), bounded by the 2 health-check workers.
  HandBrake was never an option — no root, no package, and Tdarr would wipe any
  hand-patched binary on upgrade.
- **242 stale `Error` verdicts re-queued.** A verdict written by an engine that
  could not spawn is evidence about the missing binary, not about the file, and
  Tdarr never retries on its own. All 459 files now queued; backfill clears in
  about a day of node uptime. First successes confirmed live
  (`verdict: healthcheckSuccess`) — 0% error rate.
- **Codified in `50b-tdarr-config.py`** so it cannot regress: `HEALTHCHECK_ENGINE`
  + `ensure_healthcheck_engine()` (idempotent), plus an overlay in `add_library()`
  so a freshly created library never inherits the HandBrake default again.
  Re-queue fires *only* when the engine actually changes — a genuine
  ffmpeg-found error must stick and surface as a real corrupt file.
- **New `tdarr-healthcheck` canary** (hourly, `Canary Tdarr Healthcheck`) — the
  durable half. Two predicates, because a ratio alone lags:
  **engine sanity** resolves each library's configured engine binary and FAILs on
  tick one if it's missing (the exact 2026-05-21 bug, caught before a single file
  is mis-verdicted); **error ratio** of *completed* checks at 20% WARN / 50% FAIL,
  judged only after 20 completed so a fresh library can't trip on noise. Stays UP
  when tdarr-server is down — `tdarr-scanner` owns that red, and two reds for one
  cause is the correlated noise this repo keeps removing. All six branches
  verified against fixtures, including a reproduction of the original bug.
- **CCExtractor was misdiagnosed in our own canary.** `tdarr-scanner.sh` reported
  it as `ccextractor-wasm-oom`; it is not WASM at all —
  `libtesseract.so.4: cannot open shared object file`, a dynamic-link failure
  needing root we don't have. Corrected in the message and the header. Mediainfo
  remains genuine WASM OOM and genuinely unfixable (unchanged).

Suite **1089 passed, 5 skipped** (was 1086 + 3 doc-count failures from the
17→18 canary bump; README / inventory / FAQ all updated, `kuma audit` no drift
at manifest 59 = matched 59).

## 2026-07-28 — REA noise enforcement + the Plex source that was still dead

The 2026-07-28 REA alert paged the operator with two findings. **Both were
noise**, and one of them was a class the system prompt *already* forbade —
`qwen3-coder:30b` reported it anyway at 1/3 consensus, which is enough to page.
Evaluated against live logs, then fixed at the layer that can actually enforce it
(`scripts/local-llm/qflix-rea.ps1`, gitignored — tests here carry the contract).

**The two alerted findings, adjudicated:**

- `plex:ssl-protocol-shutdown` — **benign**. `Caught exception trying to stream
  file …: write: protocol is shutdown (SSL routines)` is a viewer closing or
  seeking mid-transcode. The identical error fires on PhotoTranscoder *poster
  JPEGs*, which have no transcode pipeline at all — proof it is the client
  leaving, not a media fault.
- `tdarr:undefined-includes-error` — **benign**, and already on the prompt's
  never-report list. Unhandled express-route error from
  `Tdarr_Server/srcug/api/servers.js`; server was at `NRestarts=0` with 20 days'
  uptime while these fired. The prompt's *stated reason* was wrong, though (it
  blamed the node's quiet-hours shutdown; the node was up) — corrected.

**Fixes:**

- **Deterministic noise suppression** (`$Script:NoiseFindingRules` +
  `Test-IsNoiseFinding`). Prompt text is advisory and consensus has no floor, so
  one over-eager model could page alone. Four narrow rules now drop known-benign
  classes *before* consensus. Rules match exact phrasing, never a subsystem, and
  every suppression is written to the audit log (`suppressed n=… rules=…`) —
  never silent.
- **`plex_errors` was still a dead source.** The 2026-07-25 audit fixed its
  *path* but not its *pattern*: PMS logs `<ts> [<thread-id>] ERROR - <msg>`, so
  the brackets hold the thread id and `grep '\[ERROR\]'` matched **zero** lines
  in every Plex log (measured: 0 hits vs 2021/3351/1328/… for `" ERROR - "`).
  The finding in this very alert reached REA through VictoriaLogs, not through
  the Plex source. Pattern fixed, plus three high-volume benign classes dropped
  so real faults fit the cap — **1204 fresh ERROR lines → 22**.
- **Byte cap kept the wrong end.** `collect()` caps with `head -c`, which keeps
  the *oldest* bytes; a rotated PMS log holds a week, so the section filled with
  day-7 lines that the models' own 3-day staleness rule then discarded — a
  section that looks full but is 100% ignorable. `plex_errors` now caps from the
  tail; verified it ends on today's date instead of seven days back.
- **`tdarr` source rebuilt.** The `.err` files are ~90% express stack-trace
  continuations the prompt already ignores, so the section spent its whole budget
  on noise. Continuations stripped and deduped; the *timestamped* app logs added
  with ERROR lines date-collapsed and `uniq -c`'d, so a fault repeating hundreds
  of times costs one line instead of drowning the cap.

**What that last fix immediately exposed** — a real, ongoing fault REA had never
once surfaced: `WebAssembly.instantiate(): Out of memory: wasm memory` →
`Error running MediaInfo 3`, **858 hits across 2026-07-24…28**. This is the known
`node-ultracc-wasm-fix` class (slot `ulimit -v` 10 GB vs WASM's ~8 GB trap-guard
reservation) — `tdarr-server.service` carries no `NODE_OPTIONS`, and the process
was confirmed running at `Max address space 10240000000`. The prompt now names
WASM/MediaInfo OOM and quota/`EDQUOT` write failures as explicitly **reportable**,
so this suppression layer can never grow over them.

REA test suite **90 → 117 assertions**, all green; both rebuilt sources verified
by running the regenerated heredoc live against the box.

**Tdarr Mediainfo: diagnosed, unfixable at our layer, now monitored.** Two fix
attempts were tried and both falsified — recorded here so nobody burns the
afternoon again:

- `NODE_OPTIONS=--disable-wasm-trap-handler` (the `node-ultracc-wasm-fix` that
  `qflix-dash` carries) is **rejected outright** by Tdarr's bundled Node v18
  runtime — `"--disable-wasm-trap-handler is not allowed in NODE_OPTIONS"`. It's
  a CLI-only flag and the launcher spawns the runtime itself. Deploying it
  crash-looped `tdarr-server` (exit 9, 2 restarts); rolled back within the
  minute and the server confirmed healthy again at `NRestarts=0`.
- `--max-old-space-size=512` *is* accepted but doesn't help. Capping the heap
  frees nothing: on this box even `new WebAssembly.Memory({initial:1})` — one
  64 KB page — fails, because Node reserves a ~8 GB trap-guard region per wasm
  memory and the slot's `ulimit -v` is 10 GB. `LimitAS` can't be raised
  (soft == hard). `/usr/bin/mediainfo` v24.12 exists natively, but Tdarr's
  scanner is obfuscated (`srcug/`) with no path knob, and any patch dies at the
  next Tdarr update.

Impact is bounded — FFprobe and Exiftool carry the pipeline and scans complete
normally — so the answer is monitoring, not a fix. New **`tdarr-scanner` canary**
(hourly, `Canary Tdarr Scanner`) reads Tdarr's own four startup self-tests and
reds **only on regression**: FFprobe or Exiftool going down (pipeline-blocking)
or the server not running. The known-dead pair stays green-with-WARN rather than
parking a permanent red over an accepted condition — the same disease this entry
started by curing. If Mediainfo ever recovers the canary says so and asks to be
dropped from the baseline, so a later relapse reds properly; an indeterminate
read (log rotated away) stays UP rather than false-redding. All five branches
exercised live against fixtures.

`bootstrap-kuma-monitors.py` did **not** return a `pushToken` for the freshly
created monitor — the `reaper-kuma-token-gap` failure mode, which would have left
the canary silently never pushing — so the token was read from `kuma.db` and
persisted to both stores. Verified end to end: real heartbeat `status=1`,
`kuma audit` reports no drift (manifest 58 = matched 58). Counts moved
**16 → 17 canaries**, **57 → 58** manitoba monitors; unit suite **1089 green**.

## 2026-07-25 — Anime-library janitor (ships dry-run) + REA completeness overhaul

**Anime-library janitor** (`scripts/maint/qflix-anime-janitor.py`, spec
`docs/superpowers/specs/2026-07-24-anime-library-janitor-design.md`) — a daily
box-side corrector, reaper-parity. It classifies titles in the Anime / Anime
Movies libraries (Sonarr2 / Radarr2) via a 4-quadrant genre + origin tier and,
when armed, re-homes confirmed non-anime OUT to the main Sonarr/Radarr; it flags
the reverse (real anime sitting in the main libraries). Ships **DRY-RUN** (timer
`manitoba-maint-anime-janitor`, 03:00 UTC) — `--execute` stays disarmed pending
Phase-0 live validation + a re-council of the execute path.

- **Council (arch tier)** route_back'd the first cut *and* its four generated
  fixes over a shared path-traversal blocker. Every confirmed finding is
  implemented + covered by **30 unit tests**: a containment invariant under
  `to_root` before any `os.rename`; import verification before the source
  delete (no async-rescan orphan); created-vs-adopted rollback (never delete an
  adopted record); valid-id guard (rejects the 0/None sentinel); empty-stub
  reclaim; `fcntl` run-lock; `EXIT_FATAL` on an arr enumeration failure;
  Plex-optional (Plex not load-bearing); id-match adoption guard.
- **Phase-0 live validation** caught real misroutes immediately: the live-action
  *Cowboy Bebop (2021)* in the Anime TV library (auto-move OUT), and *Chainsaw
  Man* + three anime movies sitting in the main libraries (flagged).
  `originalLanguage` confirmed populated on live records.

**REA completeness overhaul** (`scripts/local-llm/qflix-rea.ps1`, gitignored) —
a live-state audit found REA had **never actually worked**: it fed the models
the base64-encoded blob instead of the decoded logs, so every model no-op'd.
Fixed the decode; fixed two silently-dead sources (bazarr's `log/` dir + Plex's
docker `~/.config/plex` path); added seven sources (SABnzbd, Tdarr, Kometa,
config-sync, dash/newsletter/unpackerr, reaper daily log, and a VictoriaLogs
aggregate) — **7 → 14 sources**; per-section cap 16384 → 3000 for output
headroom; 90 REA unit tests green. Re-fired: **4 real findings** posted to
Discord.

## 2026-07-20 — SAB stuck-handling FULL parity: detection, autonomous unstick, restart_repair breaker, usenet on every *arr

Usenet is now a first-class citizen of the stuck-download pipeline
(spec: `docs/superpowers/specs/2026-07-19-sab-stuck-parity-design.md`;
operator scope: "absolutely nothing left behind"). Delivered + deployed:

- **Detection**: hourly snapshots now carry a `sab` section (new
  `lib/sab_client.py`); the stale-state loop tracks SAB slots with the same
  3-snapshot zero-movement engine, `kind`-tagged entries, SAB rules
  `sab-paused-pinned` (SAB's `object.py` force-pause wedge — research proved
  the *arrs NEVER self-heal it), `sab-zero-movement`, `sab-pp-hung`
  (tracked, never auto-unstuck). Ghost prune is union-aware per kind.
- **Autonomous unstick**: `unstick.py` dispatches by id shape
  (`SABnzbd_nzo…` vs 40-hex), auto-detects the *arr from the SAB slot
  category, and gains a SAB orphan-cleanup twin (`del_files=1`). Core
  DELETE+blocklist+re-search flow unchanged — proven live 2026-07-19.
  Shared 10/day cap, shared events log, armed from day 1.
- **Circuit-breaker**: if an unstick no-ops (wedged queue object survives
  ≥1h) or post-processing hangs ≥4h, the collector fires SAB
  `restart_repair` (restart + queue rebuild — the only documented remedy),
  latched to 1/24h, Discord-warned, event-logged, verified by re-poll.
- **Usenet everywhere** (`90b-usenet-all-arrs.py`, executed live): radarr,
  sonarr2, radarr2 each got the SABnzbd download client (own category),
  NZBgeek wired DIRECT, delay-profile usenet enabled, FDH confirmed on.
  SAB `history_limit` 10→0 (documented unsafe with *arr FDH — could prune
  a Failed row before the *arr reconciled it).
- **Heartbeat doc**: stuck rows carry `kind` (torrent|usenet) with
  collision-free labels; SAB stuck rows join the name-map (no longer
  ghost-dropped); new crit alert for SAB's FDH blind spot ("Unpacking
  failed, write error or disk is full" → *arr Warning, FDH skips it).
  Phone app needs no rebuild.
- Built by a 5-agent parallel fleet + suite reconciler + adversarial
  reviewer (2 crits caught pre-deploy: prod collector wasn't requesting
  the sab section; unconditional sab key would have mass-pruned). Suite:
  1003 green, 139 new tests.

## 2026-07-19 (later) — Usenet monitoring parity: SAB stall canary + failure alerts

The stack went usenet-live 2026-06-22 but monitoring stayed torrent-shaped.
Proven the hard way tonight: **2 SAB jobs sat slot-Paused since 07-16**
(wedged SAB queue objects — resume API silently no-oped, app restart no
help) with every surface green. Cleared via the designed unstick path
(delete + blocklist + auto re-search) → replacements at 215 MB/s.

New: `sab-stall` canary (15th canary, every-15min, Kuma **"Canary SAB
Stall"** #103) with two predicates — queue speed ~0 ≥10 min with active
slots (dead provider/creds) and slot-Paused job pinned ≥24 h (tonight's
class) — plus `downloads.sab.failed_24h` in the heartbeat doc with a
"N Usenet download(s) failed (24h)" warn alert (reaches the phone with no
app rebuild). Counts synced: 15 canaries / 54 manitoba / 55 total.

## 2026-07-19 — Phantom stuck downloads + silent reaper heartbeat, both fixed

**Heartbeat app showed 5 stuck downloads vs 0 real.** Root cause: acted-on
unstick candidates whose torrents were long gone from qBit lingered in
`stale-state.json` forever — the delta-based prune needs 3 snapshot samples,
which a gone torrent never produces. Fixed in two layers: the collector
(`qflix-collect.py`) now prunes tracked hashes absent from the latest
snapshot's torrent list (guarded against a failed qBit collect mass-pruning
legitimate state), and `app_status.py`'s `build_stuck_list` skips candidates
not present in live qBit, keeping the doc honest between hourly collects.
Deployed + verified live: stale-state 5 ghosts → 0, phantom warn alert gone.

**"QFlix Reaper" Kuma monitor red despite clean reaper runs.** The
`qflix-reaper` key had **never** existed in `~/secrets/kuma-push-tokens.json`
(absent from every backup back to 2026-05-22), and `_push_kuma()`'s
missing-token early-return was silent — no journal or logfile trace — so the
monitor red-looped on Kuma's 25h watchdog (3rd recurrence: 07-13..15 were
"fixed" with un-persisted manual pushes). Fixed durably: token persisted into
the secrets file (from the monitor's own DB row), missing-token path now
`warn()`s into the durable logfile, monitor pushed green same day.

**Deploy parity swept** (box vs repo, 58 files): 1 drift closed
(`functional-audit.py` picked up the 07-13 Homarr-decommission edit), rest
match; `bazarr2-sync.py` confirmed in parity at its `~/.opt/maint/` home.

**Tdarr dual-default audio bug — FIXED via new audio-disposition janitor.**
Tdarr's ensure-AAC flow step leaves BOTH audio tracks flagged `default`
(original EAC3 + added AAC — ffmpeg copies the disposition from the source
stream), so Plex tie-breaks to the EAC3 track and live-transcodes audio
despite the compatible AAC track sitting right there. Dry-run showed
**318 of 424** library files affected. The installed
`ffmpegCommandEnsureAudioStream` 1.0.0 plugin has no disposition control, so
the fix is a new standalone janitor (compartmentalization law; portable
as-is to qflix2): `scripts/maint/audio-disposition-janitor.py` +
`manitoba-maint-audio-disposition.{service,timer}` (daily 04:30 UTC, Kuma
push monitor "QFlix Audio Disposition"). Narrow predicate — only the exact
dual-default-with-AAC-compat pattern — disposition-only stream-copy remux,
ffprobe post-verify, mtime preserved, atomic replace, Tautulli
active-session skip, 50/night cap (backlog converges in ~7 nights). First
supervised batch verified live: EAC3 `default=0`, AAC sole default. Video
HEVC→H264 transcodes on Plex Web remain by design (browsers can't decode
HEVC; the flow only targets VC-1/MPEG-2).

## 2026-07-18 — TV fallback v2: Season-0 specials janitor + TV park-only

**New: standalone specials-policy janitor** (`scripts/mcp/specials_policy.py` +
`qflix-specials-policy.{service,timer}`, daily 06:00 UTC, own Kuma monitor
"Qflix Specials Policy"). Enforces **"Season 0 is never monitored"** across
sonarr/sonarr2: unmonitors any monitored S0 episode and clears the Season-0
season flag (the flag clear is what makes it durable — a series refresh
otherwise re-monitors episodes to match the flag). Deliberately a separate unit,
not folded into quality-fallback, so it stays compartmentalized / independently
tunable as QFlix migrates to larger servers. Motivated by a 2026-07-18 stuck-TV
investigation: the `quality_fallback` TV digest was almost entirely Season-0
specials (Ted Lasso promo featurettes, Chainsaw Man recap/chibi shorts) with
**zero obtainable releases at any quality**, plus one queue stall (Graham Norton
S33E12, unstuck). Live remediation swept the specials the same day.

**TV fallback goes park-only** (`quality_fallback.py`): a real (non-specials)
aired+searched episode still missing at day 15 is unmonitored + Discord-warned
(day 5 stays an info heads-up), blast-capped 10/run. No quality-loosening ramp
for TV — Sonarr profiles are per-series, so loosening one stuck episode would
drop the whole series, and release-less items grab nothing at any quality.
Resolves the "TV alert-only, v2 decided from data" deferral from the 2026-06-06
design.

**Confidence: two-round Council (v2) adversarial review.** Round 1 routed back 3
major masked-live-write-failure defects (swallowed episode-fetch failure left S0
monitored under a cleared flag with Kuma green; park recorded before the
unmonitor was confirmed, no retry; exit code ignored TV-park failures) + 2
hardening items; all fixed TDD. Round 2 returned COMMIT (20/20 lens verdicts
pass, each with an executable artifact). The conditional D8 deploy gate was
cleared with a live `PUT /series` round-trip proving Sonarr 4.0.17 accepts the
full-object body with non-S0 flags preserved and no fields dropped. Suite 881
green. Ledger: `.claude/council-ledger.jsonl`.

**Manifest/docs reconciled:** the 3 stale `Quadstronix` externals (removed from
Kuma 2026-07-16 but left in `kuma_external_monitors`) dropped from the manifest,
fixing a `test_doc_counts` red since 07-16. Counts across README / inventory /
wiki / FAQ now match live: **35 apps · 52 manitoba · 53 total Kuma monitors ·
14 canaries**.

## 2026-07-16 — QFlix Heartbeat v2 phone app · reaper token restore · CI time-bomb

**New: QFlix Heartbeat v2** — personal read-only Android dashboard
(`apps/heartbeat-android/`, Kotlin/Compose) fetching one JSON doc from a new
seedbox aggregator (`scripts/mcp/app_status.py`) over a dedicated ed25519 key
locked to `command="python3 …/app_status.py",restrict` in authorized_keys — the
key can only emit health JSON. Sections: quota bars (disk GB+% / bandwidth
%-only — Ultra.cc hides GB from user accounts), Kuma up/down + reds, live
streams/users fraction, top-5 requests + watch time (30 d), downloads/stuck/
unsticks, derived alerts. Installer `scripts/configure/74-heartbeat-status-install.sh`
(idempotent; gate detects unrestricted key duplicates); one-shot
`apps/heartbeat-android/provision.ps1` moves the key to app-private storage and
deletes the box copy. 5 adversarial-review fixes applied (incl. authenticated
host-key pinning — no TOFU). Old `com.qflix.heartbeat.debug` uninstalled; its
source was never retained. Spec + plan under `docs/superpowers/`, both stamped
as-built.

**Reaper Kuma red (07-15 → 07-16) root-caused: missing push token, not a reaper
fault.** The `qflix-reaper` entry had vanished from `secrets/kuma-push-tokens.json`;
`_push_kuma()` silently no-ops on an empty token, so monitor #97 starved while
the daily 05:00 UTC `--execute` runs kept succeeding (07-16 run deleted
"The Pacific" correctly). Token restored from kuma.db (backup
`kuma-push-tokens.json.bak-2026-07-16`). Confidence work: new
`tests/unit/test_reaper_e2e.py` (11 tests driving the real `run()`/`main()` —
age boundary, cap ordering, exclusion rail, dry-run vs execute exact call
lists, manifest-before-delete, Kuma up/down/empty-token regression) + a live
box dry-run with independent before/after API counts across 9 surfaces proving
zero mutation. Known live posture: `--max-pct 100` drop-in disables the
%-tripwire (operator decision 2026-07-13, documented in the on-box drop-in);
exclude file has zero active rules.

**CI red since 07-15 was a fixture time-bomb** — `tests/fixtures/arr-queue/cluster.json`
hardcodes ETA `2026-08-13`; the slow-cluster predicate needs ETA > now+30 d,
which the calendar crossed on 07-15, breaking 2 `test_arr_housekeeping.py` tests
on every push. Tests now inject now-relative ETAs. Suite 862 green.

**Kuma pruned by operator:** `Quadstronix` + `Node 1` + `Node 2` externals
removed (stale DNS, both nodes resolved to one dead IP) — 55 → **52 monitors**.

**Heads-up:** disk quota crossed **80%** (2242/2794 GB) on 2026-07-16 — the new
app's amber warn fired for it.

**A single un-resolvable orphan used to page the reaper twice daily forever.** An
"orphan" is a Plex item aged past the 60-day threshold that resolves to no unique
*arr id (no backing *arr record, or missing external guids) — by design never
deleted. But it set the same `partial` flag as a transient operational failure,
so it fired an ERROR notify + Kuma-down on **every** run until a human cleared it.
Triggered by "Frieren: Beyond Journey's End" (anime series, files removed
out-of-band, `sonarr2` empty → UNRESOLVED) on 2026-07-14.

Fix (`scripts/maint/qflix-reaper.py`): split operational failures from orphans and
put orphans on a **24h time-grace**, tracked in a durable state file
(`~/.opt/maint/reaper/orphan-state.json`). A **fresh** orphan (first seen ≤24h)
still reds the run so you notice newly-stranded media; a **known** orphan (older)
goes **green** and is surfaced via `--json`, the durable log, and a throttled
**weekly WARN** reminder — no more forever-red. Operational failures
(DELETE/Seerr/Plex/arr) page exactly as before. The safety rail (an orphan is
NEVER deleted) is untouched. New flags `--orphan-grace-hours` (24),
`--orphan-remind-days` (7), `--orphan-state` are defaulted so the systemd units
need no edit. The reminder slot is consumed only at the guaranteed emit point, so
a cap-trip / lock-held abort can't silently swallow it. 19 new unit tests (52
total green). Spec:
[`docs/superpowers/specs/2026-07-14-reaper-orphan-grace-design.md`](docs/superpowers/specs/2026-07-14-reaper-orphan-grace-design.md).

## 2026-07-13 — Homarr fully decommissioned (killed a 31-alert restart-storm)

**Homarr is gone.** It was superseded as the public root by the qflix-dash
SvelteKit board on 2026-06-27 and left running only to serve a "QFlix has moved"
notice. On 2026-07-13 its container died and stayed down; the pusher's auto-heal
exhausted its 3 `app-homarr restart` attempts and then paged Discord on every
permanent-failure re-arm — **31 alerts** for an already-retired app.

Full decommission (Maintainerr-decom pattern): Kuma monitor **#39 "Homarr"**
deleted (off the public status page + no more down-notify); `homarr` removed from
`manifest/apps.yaml` and the deployed `~/.opt/maint/apps.yaml`, pusher + webhook
restarted (auto-heal loop stopped); both UCC slots uninstalled (`app-homarr` +
`app-homarr-upstream`, config backed up to `~/.apps/backup/`); `homarr.{host,port}`
secrets and the push token purged. Retired the Homarr-only configure scripts
(`34-nginx-root-to-homarr.sh`, `35-homarr-seed-boards.py`, `46-homarr-add-comms.py`,
`61-homarr-qflix-theme.py`) and `scripts/qflix-dash/homarr-moved-notice.py`. The
`mobile-ux` canary was **kept** — it was repointed to the dashboard on 2026-06-27
and now guards the live homepage. Counts: **34 apps / 51 manitoba Kuma monitors**
(was 35 / 52). The old `homarr-upstream-<host>` subdomain is now dead (expected —
uninstall tears down the outer-nginx route).

## 2026-07-09 — Newsletter digest routine fix + never-silent detection

**The weekly "Behind the scenes" cloud routine had silently stalled.** It fired
every Monday but stopped publishing after 2026-06-29 (the 07-06 run produced no
commit), so the newsletter quietly fell back to the deterministic commit recap
with no alert. Root cause (council-v2 diagnosis): the routine's pinned model
`claude-sonnet-4-6` — a prior generation — most likely went unavailable between
the last success and the failure; the session fired but couldn't do the work.

Fixed: the routine's model updated to `claude-sonnet-5`, and the `qflix-digest`
skill hardened with VERIFY-AFTER-PUSH (re-fetch + assert `week_of`==today; a curl
failure or mismatch is a run failure) + FAIL-LOUD (Gmail alert on any failure).

**New detection canary `newsletter-digest-stale`** — the real fix, so it's never
silent again: it checks the `newsletter-digest` branch's `week_of` against the
newsletter's own `_is_fresh` rule at Monday send time (fires 14:20/14:50/15:20
UTC) and pushes DOWN → Kuma + Discord when the blurb is stale/absent/malformed.
Enforcement is gated to the Monday send window so the rule's +4-day freshness
bound never false-alarms mid-week. Kuma monitor "Canary Newsletter Digest"
bootstrapped (14th canary; 52 manitoba monitors). Monitor counts reconciled
across README/inventory/wiki and the doc-counts test now counts the 3
auto-injected monitors (pusher self-heartbeat, fleet aggregate, QFlix Reaper).

## 2026-07-08 — Self-healing hardening, stream cap, docs reconciled to live

**qBittorrent WebUI auto-heal fixed (d8d82bf).** A host maintenance reboot left
qBit's WebUI unable to bind its port; auto-heal couldn't recover it because
recovery ran `start` (a no-op on a running-but-degraded app) instead of
`restart`, and the permanent-failure latch never re-armed. Recovery now
restarts, and the latch auto-re-arms after a cooldown so a cleared transient
self-heals. Added a boot-time TCP-listener snapshot (`boot-listeners-snapshot.sh`)
to identify a port squatter next reboot, and widened qBittorrent's recovery
backoff (5c5d4de).

**Stream cap raised to 4 per member (4865aba).** The `kill_stream` and
`stream_stats` every-minute crons are now reproducibly provisioned by
`scripts/configure/59a-plex-stream-crons-install.sh` (previously manual crontab
entries the repo couldn't rebuild).

**Documentation reconciled against the live environment** (council-v2 audit +
follow-up). Homarr → qflix-dash (public dashboard cutover is live), Maintainerr →
qflix-reaper, Gemini "AI Picks" retired (the "Behind the scenes" blurb is written
by a scheduled Claude cloud routine, with a deterministic commit-recap fallback;
a "This week's tune-ups" line reads `last-upgrade.json` on blurb-less weeks).
Counts corrected across wiki/FAQ/README/inventory (35 apps, 13 canaries, 51
manitoba Kuma monitors), the FAQ stream-cap prose fixed (per-member, not a global
total), and the deployed newsletter systemd unit's description de-Gemini'd.

## 2026-06-27 — Newsletter "Behind the scenes" + autonomous digest; Gemini retired; repo public

**Newsletter gains a "Behind the scenes" section.** The weekly digest
(`scripts/qflix-newsletter`) now renders a "🔧 Behind the scenes" block between
Coming Soon and Nerd Corner, summarizing what improved for members that week.
Two sources, override-then-fallback, both fail-safe (hide the section, the email
still sends): (a) a Claude-authored, non-technical blurb published to the new
**`newsletter-digest`** branch as `digest/latest.json`, freshness-guarded so a
stale blurb is never shown; (b) a deterministic recap built from the week's
public GitHub commits — grouped feat / fix·perf, scope-stripped, with an opt-in
`Newsletter:` commit-body trailer to override any subject with friendly copy.
New `changelog.py` + 18 unit tests (27 in the package, all green).

**Gemini / "AI Picks" retired.** Confirmed from the seedbox logs: every run since
2026-05-11 hit `HTTP 429 quota exceeded, limit:0` for `gemini-2.0-flash` (free
tier revoked on the deprecated endpoint), so the section never once rendered.
Deleted `ai.py`, the `google-generativeai` dependency, the config field, the
template block, the install copy line, the `gemini.api_key` secret (local +
seedbox), and the stale `secrets-convention` row (replaced with optional
`github.repo`).

**Autonomous weekly digest routine.** A scheduled cloud agent (the `/qflix-digest`
skill, committed at `.claude/skills/qflix-digest/`) runs in Anthropic's cloud
every **Mon 14:00 UTC** — one hour before the 15:00 UTC send — reads the week's
commits from its own checkout, writes the member blurb, and pushes it to the
`newsletter-digest` branch. It runs independently of any workstation; proven
end-to-end (a test-fire pushed `5b4aa20` in ~20 s). If a run is missed, the
deterministic commit recap covers it. Routine `trig_01ARibSXarcy5ddQdDXiV3Dp`.

**Repo made public.** `Quadstronaut/QFlix` flipped to public after verifying the
history is secret-clean (264 commits, root is the deliberate "sanitized public
release" squash, `secrets/` never tracked, no keys/tokens/private keys in any
diff). This removes the need for any GitHub token on the seedbox or in the cloud
routine — both read commits + the digest unauthenticated. Scrubbed the real SSH
host + a stale local path out of the two `buildarr-v4-patch-session-*` docs.

**Reusable single-recipient test send.** `python -m qflix_newsletter --test-to
EMAIL` renders the true production email and fires a single Listmonk test to one
address (recipient must be a subscriber) without mailing the list.

## 2026-06-26 — Maintainerr decom finished, SABnzbd manifested, qui removed

A council audit found the 2026-06-20 Maintainerr decommission left live
references behind — including a broken disk-safety path. A second council (arch
tier, unanimous 5-lens **commit**) produced the code fixes.

**Fixed — broken autonomous disk-reclaim (`scripts/canaries/quota.sh`).** The 90%
CRITICAL branch still read `~/secrets/maintainerr.key` and POSTed to the
decommissioned Maintainerr subdomain (502) — so autonomous space reclaim above
90% disk silently failed and would have marched to the 98% FAIL wall. Repointed
to the deployed replacement `python3 ~/scripts/maint/qflix-reaper.py --execute
--json`, relying on the reaper's built-in `--max-items`/`--max-pct` caps +
run-lock (no `--force`); preserves the `STAGE=quota-critical`/`quota-reclaim-fail`
labels and Kuma-DOWN exit. Verified live: canary runs `PASS` at 63% (reaper
branch correctly dormant).

**Orphan references purged.** `scripts/mcp/logs.py` (dead maintainerr glob route),
`scripts/smoke-test-plex.sh` E18 + `scripts/smoke-test.sh` #11 (maintainerr tests
that false-failed once the key was gone), and `scripts/ops/maintainerr-fix-watch.ps1`
(205-line dead watcher, deleted). Orphan `~/secrets/maintainerr.key`/`.port`
deleted on the seedbox (only stale `apps.yaml` backups still name them). Two
benign historical comments left intentionally.

**SABnzbd manifested (33→34 apps).** The 2026-06-22 usenet buildout left SABnzbd
unmanaged. Added a `sabnzbd` UCC entry (`kuma_monitor: SABnzbd`, http_root
`/sabnzbd/` expect 200 — SAB's form-login redirect resolves to a final 200) and
created the live **SABnzbd** Kuma PUSH monitor + token via
`bootstrap-kuma-monitors.py`. Pusher now reports **34/34 ok**, sabnzbd pushes
`up`, health 200. README/inventory counts reconciled: apps 33→34, manitoba
monitors 47→48, total 51→52.

**qui removed.** Orphaned autobrr qBittorrent web-UI (`app-qui`, port 42010,
installed 2026-05-25, zero references, not in manifest/inventory) uninstalled via
`app-qui uninstall` — service/unit/binary/data gone, port freed.

Repo 715 tests pass / 5 skip; 0 failed systemd units on the box. Council ledger
in `.claude/council-ledger.jsonl`.

## 2026-06-26 — VictoriaLogs crash-loop fixed (thread-cap exhaustion)

**Alert:** `✗ victorialogs could not be started after 3 attempts — operator needed`
— fired 06-23 (×2), 06-24, 06-26 per `~/.opt/maint/notify.log`; `lib/recovery.py`'s
3-attempt loop exhausted every time and marked the app permanently-failed.

**Root cause — `pthread_create: Resource temporarily unavailable` (EAGAIN) → SIGABRT.**
Storage opens cleanly, then the process aborts while spinning up worker/flusher
threads. The shared Ultra.cc seedbox exposes all **128 host cores**, so the Go
runtime defaulted `GOMAXPROCS=128` and burst a ~thread-per-core pool at startup;
combined with the per-partition flusher fan-out over **86 daily partitions** (90d
retention), that pushed the *user's* total OS-thread count past the `ulimit -u` /
`RLIMIT_NPROC` = **2000** cap (the rest of the QFlix stack already holds ~1000
threads — python3 alone 239, Plex 162). `pthread_create` then returns EAGAIN and
the process SIGABRTs in a 10s `Restart=on-failure` loop, never binding
`127.0.0.1:42015`.

**Why now:** hard failures begin **06-23**, the day after the **06-22 usenet
buildout** (SABnzbd/Frugal) raised the baseline thread count over the edge. The
06-11 `recovered after 3 attempt(s)` entries were the early warning.

**Fix:** `Environment=GOMAXPROCS=4` in `scripts/maint/systemd/victorialogs.service`
(deployed to `~/.config/systemd/user/`). vlogs is I/O-bound, not CPU-bound (3s CPU
over a 48s boot), so capping the scheduler bounds the thread high-water mark at no
perf cost.

**Verified:** 2 clean restarts, **0** `pthread_create` aborts, thread count 11–28
(was bursting past 2000); `is-active=active`, **health 200**, ingest cycle **25178
lines / 0 failures**, LogsQL count query returns data. Steady-state clean boot
**47.6 s** (the first post-crash boot took 156 s clearing unclean-shutdown debris —
a one-time cost). `manitoba-maint-pusher` re-probes healthy and clears the
permanent-failure mark.

**Recovery-window hardening (implemented):** the 48 s clean boot fits recovery's
`[10,30,60]` s probe window (3rd probe ≈100 s), but an unclean-shutdown debris boot
(>150 s) would trip a false alert. `lib/recovery.py` now reads `recovery_attempts`
/ `recovery_backoff_s` / `kuma_recheck_delay_s` from the per-app manifest entry
(`App.raw`) before falling back to the global `defaults`; the `victorialogs` entry
sets `recovery_backoff_s: [30, 90, 180]` (probes at ≈30/120/300 s — catches both the
48 s clean boot and a >150 s debris boot). Covered by 3 new `test_recovery.py` cases;
full suite 715 pass / 5 skip.

## 2026-06-24 — Full-stack audit (host · apps · canaries · scripts · 72h logs)

End-to-end audit against the live seedbox. Headline: **33/33 apps UP, 13/13
canaries green, 711 pytest pass, smoke 51/56** (4 fails were non-faults). No
host/perf problems — disk 1.77 TB / 2.79 TB quota (63%), load is shared-box
noise, glibc 2.31 (the documented Tdarr pin reason).

**Fixed this audit:**
- **Prowlarr `prowlarr-indexer-health` canary was red** (true-positive): the dead
  public indexer **`TorrentDownload`** (id=5) had been failing >6h, tripping
  Prowlarr's health warning and the *arr "Indexers unavailable" warnings.
  Disabled it + triggered `CheckHealth` → 0 issues, canary green.
- **`smoke-test.sh` + `scripts/canaries/README.md`** still referenced the retired
  `deletion` canary (its Kuma monitor was deleted 2026-06-20, so smoke false-
  failed every run). Swapped the spot-check to `quota`; README now lists the real
  13 canaries (added `prowlarr-indexer-health` + `quota`, dropped `deletion`).
- **Doc reconciliation** — README/inventory/FAQ still presented **Maintainerr as a
  load-bearing app** and an off-by-one **34→33** app count. Completed the
  2026-06-20 Maintainerr→`qflix-reaper` decommission across all three: required-
  apps table, library-hygiene + monitoring diagrams, timeline (appended 06-20 /
  06-22 / 06-24), FAQ canary table (14→13, swapped `deletion`/`maintainerr-rule-
  sanity` for `tautulli-plex-link`), and the smoke buckets.

**Remediated in the follow-up pass (2026-06-25):**
- **#2 Sonarr↔SABnzbd "Connection refused" → FULLY FIXED.** SAB was never down. The
  SAB download-client was recreated fresh (**id 6 at `172.17.0.1`**) with the real
  API key. The live Sonarr **debug log** shows it polling `http://172.17.0.1:17007/
  sabnzbd/api` (mode=queue/history) every minute and succeeding — **zero `127.0.0.1`
  across 28+ min of debug log**; the last real SAB event in `sonarr.txt` is a Jun-23
  *success*. Correction: `~/.apps/sonarr/sonarr.db` IS host-readable and is **clean
  of `127.0.0.1`** — the earlier "container-private, no lever" claim was wrong (the
  DB was never the source).
- **Plex library-update connection → FULLY FIXED on all four *arr.** They were pinned
  to the dead **`172.17.1.250:32400`** — the pre-re-IP Plex address that only Tautulli
  had been migrated off after the 2026-05-20 Ultra.cc kernel migration (per
  `50-tautulli-pms-url-fix.sh`). Repointed live to the stable bridge gateway
  **`172.17.0.1:<plex.port>`** (all four test 200; verified `172.17.0.1:17025` reaches
  Plex `/identity` 200 and the dead `172.17.1.250:32400` does not). Source fixed:
  `09-phase5-arr-connects-and-sync.sh` `PLEX_HOST` → gateway, not `plex.host`
  (=127.0.0.1). Native Plex refresh-on-import works again (last real failure Jun-23).
- **Observability fix — `scripts/mcp/logs.py` mis-timestamped continuation lines.**
  Multi-line stack-trace lines (no leading timestamp — `---> ...Connection refused
  (127.0.0.1:17007)`, ` -- : Test was aborted`) were assigned the *ingest* time, so
  old pre-fix exception lines resurfaced in VictoriaLogs as phantom "recent" errors.
  This made the SAB/Plex fixes *look* unapplied and fed the council a corrupted error
  signal. Fixed `collect_for()` to carry each timestamped line's ts forward to its
  continuation lines; the real Sonarr logs were clean all along.
- **#3 Maintainerr → fully UNINSTALLED.** `app-maintainerr uninstall` — `~/.apps/
  maintainerr` removed, no process, no UCC auto-restart, subdomain now 502.
- **#4 Orphan cleanup done.** `git rm` of `scripts/canaries/{deletion,maintainerr-
  rule-sanity}.sh` + their 4 systemd units; removed the matching refs in
  `240-maintenance-install.sh`; removed the dead unit files + deployed scripts from
  the box. `functional-audit.py`: dropped the MAINTAINERR section and fixed the
  Tautulli urlbase + Plex `<MediaContainer version>` probe bugs.
- **#5 `QFlix Reaper` registered.** Added to `audit_monitors()`'s expected set
  (alongside `Manitoba Pusher` / `QFlix Fleet`) — `kuma audit` now reports **no
  drift** (49/49 matched), no orphan.

**Deferred:**
- **#1 Sonarr/Sonarr2 4.0.17.2952 → 4.0.18.2971** and **qBittorrent 5.0.3 → 5.2.x**
  — left for the Monday `cp-upgrade` weekly sweep (Radarr pair already latest).

**72h log scan:** 7.40 M lines ingested, **97,454 ERROR-level**; journald `-p err`
clean (0). 97% of ERRORs are benign Plex `Unknown metadata type: folder` spam
(94,930). See the audit report for the full per-app error table.

## 2026-06-22 — Usenet path: SABnzbd + NZBgeek + Frugal (fix dead-swarm back-catalog)

A member flagged Vanderpump Rules S2 present but S1 missing. S1 (2013 Bravo
reality) exists on the stack's public trackers only as **dead-swarm SD** — 8/10
episodes had 0 real seeders (indexers reported fake "100+ seeders"; qBittorrent
showed 0 connected, while an unrelated download pulled fine). The stack was
**public-torrent-only** (qBittorrent + 22 public trackers, no Usenet/private),
so old back-catalog was unsourceable. Built a Usenet path; S1 now live in Plex
as 10/10 1080p.

- **`scripts/configure/90-sabnzbd-usenet-install.sh`** — installs SABnzbd
  (`app-sabnzbd`), adds the Frugal provider + `sonarr` category + docker-bridge
  host_whitelist, wires it into Sonarr as a download client via the bridge
  gateway `172.17.0.1:<port>` (the *arr run in linuxserver Docker — their
  `127.0.0.1` is not the host's), adds **NZBgeek** as a Newznab indexer, and
  flips the Sonarr delay profile to **enableUsenet + prefer usenet**.
- **Delay-profile fix (library-wide):** a fresh Sonarr ships
  `enableUsenet=False`/`preferredProtocol=torrent`, so automatic and
  failed-redownload grabs picked dead torrents over reliable NZBs ("Usenet is
  not enabled for this series" rejections). Now Usenet-preferred everywhere.
- **Prowlarr caveat:** its app-sync skips Usenet indexers that return nothing to
  the empty-term category probe ("No Results in configured categories"), so
  NZBgeek is held directly in Sonarr rather than synced.
- New gitignored secrets: `usenet.{host,port,user,pass,ssl,connections}`,
  `sabnzbd.{key,port}`, `nzbgeek.{key,url}` (see docs/secrets-convention.md).
- Not yet in `manifest/apps.yaml` (no Kuma monitor / lifecycle) — follow-up.

## 2026-06-06 — quality fallback: two-stage loosening for stuck missing movies (PR #66)

A movie missing for 5 continuous attempted days (proof via `lastSearchTime`)
gets swapped to `QFlix Fallback HDTV` (+HDTV-720p/1080p, +WEB 720p); day 10 →
`QFlix Fallback SD` (+SDTV/DVD/WEB 480p/Bluray-480p/REGIONAL); day 15 →
original profile restored, unmonitored, Discord alert. A grab at any fallback
stage restores the original profile so upgradinatorr/RSS can upgrade later.
CAM/TELESYNC/TELECINE/DVDSCR/WORKPRINT hard-banned everywhere; fallback
profiles live outside recyclarr's managed set. TV is alert-only (once-per-
episode Discord digest) — v2 decided from v1 data.

- `scripts/mcp/quality_fallback.py` — pure planners + null-skipping
  `PUT /movie/editor` writes (only `qualityProfileId` + `monitored`, ever);
  25-per-instance blast-radius cap; `--bootstrap-profiles|--cron|--emit-json|--dry-run`.
- `qflix-quality-fallback.timer` daily 07:30 UTC (30 min after missing sweep);
  manifest cron entry (34th app); Kuma monitor pending operator bootstrap
  (docs/operator-deferred.md).
- Verified live post-deploy: profiles on both radarr instances ban all
  pre-retail; dry-run clean; timer armed.
- Plan double-reviewed by 2 independent Opus panels (unanimous approve);
  all API payloads verified against deployed Radarr 6.1.1.10360 + source at
  tag (RTFM section in the plan doc).

## 2026-05-30 — Tdarr Phase 30 go-live: keep transcoding live (PR #65)

The live seedbox had `processLibrary=True` on all 3 libraries (Movies/TV/Anime)
— Tdarr actively transcoding via the `qflix-direct-play-fix` flow (484 files
catalogued, 637 health-checks, 20 transcodes). But the repo disagreed: the only
code touching `processLibrary` was `50b-tdarr-config.py`'s
`set_non_destructive_mode()`, which **forced it to False** ("Phase 30 gate, flip
in 50d") — and no 50d ever existed. **Hazard:** re-running the idempotent 50b
config would have silently flipped every library back to False and halted all
transcoding.

- **`set_non_destructive_mode()` → `ensure_library_processing()`.** Now enforces
  `processLibrary=True` (Phase 30 go-live, operator green-lit 2026-05-30).
  Idempotent: only writes a library that has drifted to False, so it also
  self-heals any library paused out-of-band. Re-running 50b now *preserves* live
  transcoding instead of killing it.
- **Verified live:** re-ran 50b over SSH against the box — reported
  `Libraries enabled for live transcoding: 0` (already True) with no `[lock]`
  output; box re-confirmed `processLibrary=True` on all three after the run.
- Docs: `inventory.md` (tdarr-server row) + `operator-deferred.md` (new Phase 30
  row) record that transcoding is live.

## 2026-05-30 — tdarr-node heartbeat honors fair-use quiet hours (PR #64)

Two auto-heal mechanisms were fighting each other. `50c-tdarr-quiet-hours.sh`
intentionally **stops** `tdarr-node` 18:00–23:00 UTC so its worker threads don't
compete with streamers during peak watch hours. But `heartbeat-tdarr-node.sh`
(cron `*/5`) restarts the node whenever the server reports **0 registered
nodes** — which is exactly what a paused node looks like. The watchdog revived
the node on the next tick, collapsing the 5-hour pause to ~2.5 minutes.

- **Observed 2026-05-30:** node stopped `18:00:01 UTC`, back up `18:02:27 UTC`
  instead of staying down until 23:00. Net effect: the node ran ~24/7 and never
  backed off at peak.
- **Fix:** `heartbeat-tdarr-node.sh` now early-exits during the 18:00–23:00 UTC
  pause window (UTC-hour guard, `10#` base-10 to avoid octal parsing of `08`),
  before any restart path. The watchdog still covers genuine failures outside
  the window. Window kept in sync with `50c`'s `OnCalendar` values.
- **Verified live (in-window):** deployed to seedbox, EOL-normalized SHA-256
  parity confirmed; with the node stopped, the heartbeat exits 0 and leaves it
  inactive (pre-fix it would have revived it). Today's pause restored manually.

## 2026-05-26 — flaresolverr-canary honors push-suppress + alert audit trail (PR #62)

FlareSolverr went into a crash-loop (HTTP listener connection-refused) pending
an Ultra.cc ticket (s6 `cap_setuid`). Its Kuma monitor was correctly muted via
the push-suppress registry (PR #61) — but the operator kept getting paged at
2 AM anyway. Root cause: a **second, independent alert path** that the registry
didn't cover.

- **`flaresolverr-canary.py` now honors the push-suppress registry.** The pusher
  mutes the `FlareSolverr` Kuma monitor and skips recovery when the app is in
  `push-suppress.json`, but the standalone restart-bot canary runs on its **own**
  5-min timer and pages Discord **directly** — it never consulted the registry,
  so it kept firing `restart REFUSED — 3 restarts in last hour ≥ cap 3 …
  crash-loop; operator intervention needed` every cycle. `run()` now checks
  `lib.suppression.push_suppressed(FS_SUPPRESS_KEY)` **first** and short-circuits
  to a clean no-op (no probe, no restart churn, no page). Fail-open: any registry
  read error falls through to normal alerting. The self-destructing unsuppress
  watcher already lifts the entry once FlareSolverr is live, restoring both the
  monitor and this canary in one move. **Lesson:** any standalone alert path
  (not just the pusher) must consult the suppress registry.
- **`lib/notify.py` now writes a full send-audit trail to `notify.log`.**
  Previously only *failed* sends were recorded (`notify-fail.log`); a delivered
  page left no trace. Every attempt — sent or failed — is now appended to a
  capped `notify.log` (token redacted), plus `logging.info`/`warning`. The file
  audit is caller-independent (canary uses `print()`+journal; pusher uses
  `logging`). `notify-fail.log` semantics are unchanged.
- **Deployed + verified live:** seedbox runtime files are byte-identical
  (EOL-normalized) to merged master; the canary journal logs `SUPPRESSED …`
  instead of paging. The suppress entry auto-restores when FlareSolverr is live
  (post-ticket); it can also be removed manually.

## 2026-05-22 — 7-gap triage closure + Kuma self-heal + hardlink-canary rewrite (PR #42)

Sweep across the seedbox that started as a triage of seven known gaps
and ended with two structural improvements: external-monitor push
tokens now self-heal, and the hardlink-integrity canary stopped
firing 20/20 false-positives. Final Kuma state: **50 UP / 2 dormant /
0 DOWN** (52 monitors total).

### Triage closures

- **`tdarr.server_port` + `tdarr.api_key` secrets deployed.** Both
  installer-bootstrapped via `scripts/configure/50-tdarr-install.sh`
  but had never run on the current host. Wrote them manually
  (`42018` and `tapi_…`), 0600 perms; `~/.config/tdarr` now serves
  `/api/v2/status` cleanly. Functional-audit goes green.
- **qBittorrent orphan categories purged.** `mylar` + `readarr` left
  behind from the 2026-05-11 purge sweep. Removed via
  `POST /api/v2/torrents/removeCategories` with a real-newline-
  separated body (URL-encoded `%0A` is treated as one category name
  &mdash; only `--data-binary @-` with a literal newline works). qBit
  category list now reads `[radarr, radarr-anime, sonarr-anime,
  tv-sonarr]`.
- **5 chronically-failing Prowlarr indexers disabled.** BTdirectory,
  0Magnet, TorrentProject2, EZTV, Torrent Downloads &mdash; all sat
  in long-term-failure for &gt; 2 weeks. GET/PUT roundtrip via the
  loopback API (URL bases require the <code>/prowlarr/</code> prefix
  or the proxy returns HTTP 307). Prowlarr health array clears to
  &ldquo;new update available&rdquo; only.
- **Radarr FNAF3 stale stub deleted.** TMDB id 1692507, Radarr id
  366, never had files and pointed at a non-existent TMDB record.
  Radarr health array now empty.
- **Plex log surface wired into VictoriaLogs.** Plex was the only
  managed app without a vlogs ingest route. Added route + non-ISO
  &ldquo;Mon DD, YYYY HH:MM:SS.fff&rdquo; timestamp parser (with
  month-name &rarr; numeric table) to
  <code>scripts/mcp/logs.py</code>; the ingest service auto-
  discovers from <code>_FILE_LOGS</code>, so a 24-hour vlogs query
  for <code>app:plex</code> immediately returned data. Self-test
  coverage 18 &rarr; 21.

### Structural improvements

- **`bootstrap-kuma-monitors.py` no longer wipes operator-placed
  tokens.** Previously the script built its tokens dict from scratch
  &mdash; only entries it re-synced on that run survived. Any
  manually-bootstrapped key (e.g. for an external PUSH monitor)
  vanished on the next run. The fix seeds the dict from the existing
  <code>secrets/kuma-push-tokens.json</code> before merging the
  fresh app/canary/pusher tokens.
- **External PUSH monitor tokens now self-sync.** Added a pass over
  <code>manifest.kuma_external_monitors</code>: for each entry whose
  Kuma type is PUSH (today: just &ldquo;QFlix Collect (workstation)&rdquo;),
  capture its <code>pushToken</code> and write it under the display-
  name key &mdash; that's what <code>Push-Kuma</code> in
  <code>qflix-collect.ps1</code> looks up. HTTP-type externals
  (Quadstronix nodes) are correctly skipped. <em>Net effect:</em>
  regenerating an external monitor in the Kuma UI no longer
  silently breaks its consumer; the next bootstrap sweep re-syncs
  the rotated token automatically. Closes the
  hourly-Discord-WARN failure mode that triggered this session.
- **`hardlink-integrity` canary rewritten qBit-side.** The old
  design sampled the 20 most-recently-modified library video files
  and failed if &gt; 50% had linkcount=1 &mdash; but qBit's
  share-ratio cleanup removes seeds faster than that sample window
  refreshes, so recent library files are almost always
  linkcount=1 not because *arr skipped the hardlink but because qBit
  deleted the source afterward. Fired 20/20 DOWN this morning while
  *arr was at 100% hardlink coverage (verified by inode cross-check:
  60/60 qBit-completed torrents shared an inode with a library
  path). The new design enumerates qBit completed-state torrents,
  stats each <code>content_path</code>'s (dev, inode), and looks up
  the media library for a sibling outside <code>~/downloads</code>.
  Two thresholds (both must trip): <code>MAX_DETACHED</code> count
  and <code>MAX_DETACHED_PCT</code> percent. Live run reports
  <code>qbit_completed=60 hardlinked=60 detached=0</code> in 214 ms.
  Old script preserved at
  <code>~/scripts/canaries/hardlink-integrity.sh.old-pre-rewrite-20260522</code>.
- **`docs/secrets-convention.md` documents two-copy layout.** The
  <code>kuma-push-tokens.json</code> entry now spells out that the
  seedbox copy (read by <code>manitoba-maint-pusher.service</code>
  and the canary push pipeline) and the workstation copy (read by
  <code>scripts/local/qflix-collect.ps1</code>) are independent,
  with the bootstrap script syncing both when run from their
  respective hosts.

### Verified

- Bootstrap deployed + re-run on seedbox: 48 &rarr; 49 keys,
  workstation token captured (<code>15fk3z95Dn</code>),
  0 monitors created (idempotent).
- Hardlink canary deployed + service fired:
  <code>Active: inactive (dead) since &hellip; status=0/SUCCESS</code>
  &mdash; first PASS after several hours of 2/INVALIDARGUMENT
  exits.
- Kuma audit final: **50 UP / 2 ? / 0 DOWN**. The two ? (Canary
  Deletion + Canary Kometa Deploy-Drift) are heartbeat-retention
  artifacts; they re-prime on their daily 04:30 schedule.

## 2026-05-20 — random-audit findings + Kuma-push silent-failure guard (PR #29)

The 2026-05-19 random audit (REA + qflix-mcp + manual log scrub) surfaced
a 5-day-silent regression: the workstation collector's
`"QFlix Collect (workstation)"` push-token went missing from
`secrets/kuma-push-tokens.json` after the 2026-05-14 tokens-file regen.
Every hourly `qflix-collect.ps1` run pushed nothing for five days; the
seedbox-side Kuma monitor stayed red while the workstation-side
`qflix_status` MCP (which reads the local snapshot, not seedbox Kuma)
reported all-green. The two views disagreed and nobody noticed.

- **`Push-Kuma` now fails loudly on missing tokens.** `scripts/local/qflix-collect.ps1`
  used to `return $false` silently when `$tokens.$monitor` lookup missed.
  Now writes a WARN line to the transcript and posts a yellow Discord embed
  (`"Missing Kuma push token for monitor: <name>"`). Any future regression
  surfaces within one collect cycle instead of "until somebody runs an
  audit and reads the raw fetch."
- **Token restored manually.** Local-only secret (`secrets/` is gitignored).
- **Side observation, not actionable.** A single `manitoba-maint-canary-vlogs-stall.service`
  failed-start at `2026-05-19T19:31:09Z` turned out to be a transient — the
  next eight consecutive 15-min fires (`00:46 → 02:16 UTC`) all completed
  cleanly with status=0/SUCCESS.

`WARN.md` (this audit's punch-list) committed at repo root as historical
record.

## post-release-0.0.1 (2026-05-16) — live-verification fixes

End-to-end verification on the live seedbox surfaced five deployment-time
bugs that unit tests couldn't catch. All landed via PR #22.

- **`bootstrap-kuma-monitors.py` manifest resolution.** Hard-coded
  `REPO_ROOT/manifest/apps.yaml` was unreachable on the seedbox (no repo
  checkout there). Now resolves `MANITOBA_MANIFEST` env var → deployed
  `~/.opt/maint/apps.yaml` → repo path, in that order.
- **Pusher pushToken capture.** `get_monitors()` raced behind the create
  and returned the new monitor without its pushToken, so
  `kuma-push-tokens.json` was missing the `manitoba-pusher` entry. Now
  captures the token from `_add_push_monitor`'s return as fallback.
- **Smoke-test K_EXCLUDE manifest path.** Python helper opened
  `manifest/apps.yaml` from cwd, silently dropping the external-monitor
  filter whenever the operator ran the script from `~`. Now tries both
  the local repo and the deployed manifest path.
- **`Manitoba Pusher` auto-included in drift audit.** The daemon's
  self-heartbeat monitor exists outside the manifest's app/canary sets,
  so `manitoba-maint kuma audit` flagged it as orphan drift. Now
  injected into the expected manifest set so it's always matched when
  present and reported as `manifest_only` (bootstrap needed) when absent.
- **Workstation collector declared external.** Added `QFlix Collect
  (workstation)` to `kuma_external_monitors` — it's a Windows scheduled
  task that the seedbox manifest cannot self-heal.

Live smoke-test on seedbox: **51/0/2** (2 skips = pre-existing
`tdarr.server_port` secret gap documented in `todo-after-claude.md`).
Test count 440 → 446 (+5 unit, +1 regression guard for the pusher-
drift case).

## release-0.0.1 (2026-05-16) — audit sweep

First tagged release. Closes ~90 findings from the 2026-05-15 top-to-
bottom audit. Built on top of `pre-release-0.0.1` (tagged at 7861768,
the merge of PR #20 — qbit-stall canary). See the
`release/0.0.1-audit-sweep` branch for the per-commit detail.

### Highest-leverage fixes

- **MCP→SSH shell injection closed.** `qflix_mcp.qflix_get_logs`,
  `qflix_unstick_torrent`, `qflix_diagnose_unstick`,
  `qflix_trigger_missing_search` now `shlex.quote` every caller-supplied
  argument. 5 regression tests against `;`, `|`, `&`, `$(...)`, backtick
  payloads.
- **PGPASSWORD off the command line.** `configure/43-listmonk-install.sh`
  pipes the postgres password via env-on-stdin so it no longer appears
  in `ps -ef` for the lifetime of every psql call during install.
- **Recovery loop unified.** Kuma webhook + pusher now share
  `recovery._RECOVERY_SEMAPHORE` + `_in_flight`. Permanent-failure mark
  prevents the pusher from re-firing `trigger_async` every 60s for the
  duration of an outage that has already exhausted the 3-attempt loop.
  Pusher's Kuma `msg=` annotates strike state for at-a-glance triage.
- **Health probes fail loud.** A missing `auth_secret` /
  `basic_auth_secret` returns `ok=False` instead of silently issuing
  an unauthed request that may 200-without-auth on the wrong target.
  `health.kind` typos now caught at manifest load, not deep in the
  pusher loop. `lib/secrets.py` unifies the prior 6 copy-pasted
  `_secrets_dir()` functions that disagreed on which env var to read.
- **Atomic writes for the stale-state DB.** `qflix-collect.ps1`'s
  `Update-StaleState` + `Stamp-ActedOn` both hit `stale-state.json` in
  the same PS run; the prior non-atomic `WriteAllText` had a crash
  window where the `acted_on_at` stamp could be lost (causing
  double-blocklist on the next hour).
- **Newsletter resilience.** A single arr failure during
  `fetch_all_calendars` no longer drops the entire Coming Soon section
  + everything downstream — degrades that section by 25% instead.
  Listmonk 4xx/5xx + TMDB 429 are now logged with the actual response,
  not just `HTTPError`.

### Stale-reference purge

The seedbox was cleaned 2026-05-11 (Readarr / Mylar3 / Jellyfin /
Jellyseerr / Jellystat / Conjurr / Newsletterr / Ombi all purged),
but the repo still carried install scripts + configure-time references
that would either fail re-install or inject dead artifacts. Resolved
by deleting 5 orphan install scripts + pruning references in 7 more.

### Observability + ergonomics

- **`Manitoba Pusher` self-heartbeat monitor.** Pusher pushes status=up
  to a dedicated Kuma monitor each cycle; a pusher crashloop now
  surfaces as a single dead-man instead of "every app went down at
  once". Bootstrap script provisions the monitor + token.
- **MCP staleness signal.** `qflix_status` returns
  `snapshot_age_minutes` + `stale_warning` so callers detect a
  suspended/offline collector without parsing `captured_at` by hand.
- **`qflix_list_torrents` gains `state` / `category` / `stale_only`
  filters.** Unfiltered call on a 200-torrent farm dumps ~50KB JSON
  into context; filters reduce that to the diagnostic-relevant subset.
- **Smoke + canary correctness.** `smoke-test-plex.sh` no longer
  permafail on the purged Newsletterr/Conjurr probes. New
  `smoke-test.sh:13m` check covers vlogs-ingest timer + last Result.
  `qbit-stall` canary no longer requires `UP_SPEED=0` (partial libtorrent
  wedges seed but don't download). `vlogs-stall` canary now fails on any
  single stale app, not only when all four *arr are stale.

### Doc reconciliation

- README badges + at-a-glance + both Mermaid diagrams updated to the
  real numbers (33 apps, 34 Kuma monitors, 6 canaries).
- `operator-deferred.md` purged of the dead Newsletterr UI section and
  the superseded Listmonk cutover entry. Phase 16 uninstall block
  updated to reflect the 7-day hold ending today (2026-05-16).
- `Tuesday.md` marked SUPERSEDED (the cross-class upgrade sweep was
  replaced by `app-upgrade-all.sh` 2026-05-13).
- `secrets-convention.md` rewritten — documents the actual active
  secret inventory + the purged set.

### Test count

414 → 440 (+26). New regression coverage for shell injection, recovery
permanent-failure mark, health probe fail-loud paths, manifest-load
validation, MCP filters + staleness, fetch_all_calendars per-arr
resilience, and the previously-untested `qflix_newsletter/sync.py`
Listmonk template uploader.

### Known follow-ups (not blocking this release)

- `test_kuma.py` has 6 `time.sleep(0.05–0.1)` waits that are flaky on
  loaded CI runners. Replace with `threading.Event`/`Queue` deterministic
  awaits when the test re-architecture lands.
- Hardlink-integrity canary + Plex transcoder canary not yet
  implemented — flagged in the audit as missing coverage.
- `plex.py` self-test mode (per audit) deferred.
- REA all-models-timeout dead-man alert (PowerShell, requires live
  Ollama integration to validate) deferred.
