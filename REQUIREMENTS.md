# QFlix: requirements

The numbered requirements, and nothing else. A job that needs requirements or tasks reads this file and the change's own `tasks.md`; it does not need [SPECIFICATION.md](SPECIFICATION.md), which holds purpose, architecture, interfaces and decisions. Section numbers are the ones used there.

## Requirements

### FR-APP-01 Manifest is the single source of truth

- Satisfied by: `manifest/apps.yaml`, `scripts/maint/lib/manifest.py`
- Story: As the operator, I want one file to declare every app, so that the daemon, installers, audits and docs never disagree about what runs.
- Acceptance:
  - WHEN the maintenance daemon loads `manifest/apps.yaml` THE SYSTEM SHALL accept only the app classes `ucc`, `systemd`, `cron` and `library`.
  - IF an app has an unknown class, an unknown health probe kind, a duplicate `kuma_monitor`, or `require_unit_active` without a unit THEN THE SYSTEM SHALL refuse to load the manifest.
  - WHEN an app omits a tunable THE SYSTEM SHALL use the manifest defaults: health timeout 5 s, 3 recovery attempts, backoff 10/30/60 s, lifecycle timeout 60 s, Kuma recheck delay 90 s.

### FR-APP-02 Health probes

- Satisfied by: `scripts/maint/lib/health.py` (`probe`, `require_unit_active`)
- Story: As the operator, I want each app probed the way it can actually fail, so that green means serving.
- Acceptance:
  - WHEN an app is probed THE SYSTEM SHALL use its declared kind: `http_api`, `http_root`, `systemd_only`, `systemd_oneshot`, `port_listen`, `import_check` or `process_pattern`.
  - IF a probe raises THEN THE SYSTEM SHALL report it as failed with the exception text, never crash the probe loop.
  - IF an `http_api` probe's credential or URL-base secret is missing THEN THE SYSTEM SHALL fail the probe without sending an unauthenticated request.
  - WHEN a `systemd_oneshot` (cron-class) unit is mid-run or has never run THE SYSTEM SHALL treat it as healthy, and WHEN its last `Result` is anything but success THE SYSTEM SHALL fail it.
  - WHEN `require_unit_active` is set and the probe answers but the app's unit is not active THE SYSTEM SHALL fail the probe as "another runtime is serving".

### FR-APP-03 Pusher cycle

- Satisfied by: `scripts/maint/lib/pusher.py` (cycle, stall breaker, Kuma self-heal)
- Story: As the operator, I want every app's health in Kuma every minute, so that a dashboard and pages reflect the box within minutes.
- Acceptance:
  - WHILE the pusher runs THE SYSTEM SHALL probe every manifest app that has a Kuma monitor and a push token once every 60 s and push status, message and latency.
  - IF a push to Kuma times out after its retry THEN THE SYSTEM SHALL open a breaker, queue the latest push per monitor, re-probe Kuma every 5 s and flush the queue when Kuma answers.
  - IF one cycle raises THEN THE SYSTEM SHALL log it, skip that cycle's self-heartbeat and keep running with its state intact.
  - WHEN Kuma has been unreachable for 180 s THE SYSTEM SHALL restart Kuma at most once per 300 s, never inside the maintenance window.
  - WHEN Kuma has rejected pushes with a statistics-row constraint error for 180 s THE SYSTEM SHALL restart Kuma at most once per 1800 s, never inside the maintenance window.
  - IF Kuma answers a push with any other error (for example an unknown token) THEN THE SYSTEM SHALL NOT restart Kuma.

### FR-HEAL-01 Strike-gated auto-recovery

- Satisfied by: `scripts/maint/lib/pusher.py` (strikes), `scripts/maint/lib/recovery.py` (`trigger_async`, `run`), `scripts/maint/lib/lifecycle.py` (`start_age_s`), `scripts/ops/heartbeat-listmonk.sh`
- Story: As the operator, I want a failing app restarted without me, so that members rarely see an outage.
- Acceptance:
  - WHEN an app fails 3 consecutive probes THE SYSTEM SHALL start recovery: restart, back off per the manifest, re-probe, then confirm through Kuma after the recheck delay.
  - WHILE an app is push-suppressed, in a pause window or inside the maintenance window THE SYSTEM SHALL push it UP with a labelled note and SHALL NOT probe or recover it.
  - THE SYSTEM SHALL run at most 5 recoveries at once and at most one per app.
  - WHEN recovery is exhausted THE SYSTEM SHALL latch the app as failed and re-arm one more recovery after 900 s; a passing probe SHALL clear the latch at once.
  - WHILE an app's systemd unit is active or activating, has no automatic restart since its last start, and is younger than `start_grace_s` (default 600 s, per-app override in the manifest) THE SYSTEM SHALL treat a failed probe as still starting and SHALL NOT restart, latch or page the app. Its Kuma monitor SHALL still be pushed DOWN.
  - WHEN `start_grace_s` has passed and the probe still fails THE SYSTEM SHALL run recovery, even if the process is alive.
  - WHEN recovery waits after its own restart THE SYSTEM SHALL stop that wait at most `start_grace_s` after the restart, whatever the unit age is.
  - IF the unit is failed, inactive or was restarted by systemd since its last start, or its age cannot be read, THEN THE SYSTEM SHALL recover the app without a grace.
  - WHEN the operator runs `manitoba-maint recover <app>` THE SYSTEM SHALL do the first restart at once.
  - WHILE Listmonk is activating THE SYSTEM SHALL NOT restart it from the cron heartbeat.

### FR-HEAL-02 Escalation and rollback

- Satisfied by: `scripts/maint/lib/recovery.py` (auto-downgrade, crash-loop, older-build, wedged, page_once)
- Story: As the operator, I want to be paged once per outage with the right remedy, so that I am not woken repeatedly for the same failure.
- Acceptance:
  - WHEN recovery is exhausted, each restart having had its full start grace or a crash, and the app recorded a `previous_version` THE SYSTEM SHALL try one automatic downgrade before paging.
  - WHEN an app restarts healthy but keeps dying (unit auto-restarts, or a failed re-probe) THE SYSTEM SHALL report it as crash-looping, not as a Kuma problem.
  - IF the provider CLI reports an "older build" or a wedged container THEN THE SYSTEM SHALL stop retrying at once and page with the specific remedy.
  - THE SYSTEM SHALL send each escalation page at most once per 24 h per app, recorded in a ledger that survives restarts and fails open; a healthy probe SHALL clear the ledger entry.

### FR-PAR-01 Runtime parity for converted apps

- Satisfied by: `scripts/maint/lib/runtime_parity.py`
- Story: As the operator, I want to know when two runtimes serve one app, so that two copies never share one config and database.
- Acceptance:
  - WHILE an app is class `systemd` with a `ucc_slug` and is not `pending-swap` THE SYSTEM SHALL check every minute for a woken provider container, more than one process tree on the unit's binary, and a listener on the app's port not owned by the unit.
  - WHEN a container process mounts the app's own `~/.apps/<slug>` at `/config` or `/app/config`, or its command line names the app, THE SYSTEM SHALL report it as a woken dormant container.
  - WHEN any parity violation exists THE SYSTEM SHALL push the app DOWN with the violation text and SHALL NOT auto-restart the native unit.
  - IF a parity predicate cannot run THEN THE SYSTEM SHALL skip that predicate (fail open) and log it.

### FR-PAR-02 Woken container auto-stop

- Satisfied by: `scripts/maint/lib/dormant_stop.py`, `scripts/lib/appctl` (`stop-dormant`, dormant refusal)
- Story: As the operator, I want a reboot-woken provider container stopped automatically, so that the native app can take its port back.
- Acceptance:
  - WHEN a woken dormant container is first seen THE SYSTEM SHALL run `appctl stop-dormant <app>` in the background (one per app), which stops only the provider container and never the native unit.
  - WHEN the container is gone within 90 s THE SYSTEM SHALL send one note per 24 h per app; IF it is still running THEN THE SYSTEM SHALL page with the manual remedy `app-<slug> stop`.
  - IF `appctl` is asked to start, restart or upgrade a dormant provider app THEN THE SYSTEM SHALL refuse with exit 3 and touch nothing.

### FR-WIN-01 Monday maintenance window

- Satisfied by: `scripts/maint/lib/window.py`, `scripts/maint/lib/hostpolicy_ultra.py`, `scripts/maint/lib/listmonk.py`, audit class C-11
- Story: As the operator, I want all upgrades in one announced window, so that members know when to expect blips.
- Acceptance:
  - THE SYSTEM SHALL define the maintenance window once, as Monday 11:00 to 14:59 UTC in the host policy, and SHALL fall back to it if the host profile cannot be resolved.
  - WHEN the window opens THE SYSTEM SHALL take the window lock, send the "Maintenance Window Start" Listmonk campaign, drain the upgrade queue, run the upgrade sweep (budget 9000 s), run a health smoke, wait up to 3600 s for every monitor to turn green, close, send "Maintenance Window Complete", and run a post-window deep check.
  - IF the window run is started outside the window without `--force` THEN THE SYSTEM SHALL skip it with exit 0 and change nothing.
  - WHEN a window lock is older than 4 h, unparseable or held by a dead process THE SYSTEM SHALL let the watchdog remove it and say so.
  - IF a Monday-shaped time literal appears in tracked scripts without a `window-ok:` reason THEN THE SYSTEM SHALL report an enforced audit finding (C-11).

### FR-MON-01 Canary contract

- Satisfied by: `manifest/apps.yaml` `canaries:`, `scripts/maint/lib/cli.py` (canary push), `scripts/canaries/`
- Story: As the operator, I want each failure class watched by its own canary, so that green-while-dead states are caught.
- Acceptance:
  - THE SYSTEM SHALL run 44 canaries, each declared in `manifest/apps.yaml` with a Kuma monitor, a script and a schedule, each on its own timer.
  - WHEN a canary exits 0 THE SYSTEM SHALL push UP with its stdout; WHEN it exits non-zero THE SYSTEM SHALL push DOWN with its `STAGE=<label> msg=<detail>` line.
  - IF a canary cannot assert its predicate (missing, unreadable or empty input) THEN THE SYSTEM SHALL fail it rather than pass it.
  - IF a canary runs longer than 600 s THEN THE SYSTEM SHALL kill its process group and push DOWN `canary-timeout`.
  - WHILE the maintenance window lock is live or a canary is push-suppressed THE SYSTEM SHALL push UP with a labelled note instead of running it.

### FR-MON-02 Kuma monitor set and heartbeats

- Satisfied by: `scripts/maint/bootstrap-kuma-monitors.py`, `scripts/maint/lib/kuma.py`, `manifest/jobs.yaml`, audit class C-01
- Story: As the operator, I want a silent job to go red, so that a dead timer is never mistaken for a healthy one.
- Acceptance:
  - THE SYSTEM SHALL keep one push monitor per manifest app, per canary, and per standalone self-pusher, plus the pusher self-heartbeat and the fleet aggregate (87 monitors on 2026-12-30).
  - THE SYSTEM SHALL size each push monitor's heartbeat window from its schedule (90 s for apps up to 691200 s for the weekly digest) with 2 retries 60 s apart.
  - WHEN `manifest/jobs.yaml` declares a timer without a Kuma monitor or an adjudicated `no_monitor_reason` THE SYSTEM SHALL report an enforced audit finding (C-01).
  - WHEN a canary push is rejected with a daily statistics-row constraint error THE SYSTEM SHALL signal the pusher, and only the pusher SHALL restart Kuma.
  - IF that signal is from before the current UTC day THEN THE SYSTEM SHALL delete it and SHALL NOT restart Kuma.

### FR-MON-03 Tdarr transcode stall canary

- Satisfied by: `scripts/canaries/tdarr-transcode-stall.sh`
- Story: As the operator, I want a dead transcode pipeline caught even when every Tdarr surface is green, without false alarms on fresh work.
- Acceptance:
  - WHEN the backlog is non-empty, a node is registered and unpaused with transcode capacity, no transcode worker is busy, no transcode reached a verdict in `STALL_HOURS` (default 3), and the oldest queued record has waited longer than `QUEUE_GRACE_MIN` (default 60) THE SYSTEM SHALL report `tdarr-transcode-stalled`.
  - WHILE any transcode worker is busy THE SYSTEM SHALL stay green however long the job runs.
  - IF a queued record's file is missing from a readable directory THEN THE SYSTEM SHALL exclude it as a ghost; IF the directory is unreadable THEN THE SYSTEM SHALL keep it in the backlog.

### FR-PAGE-01 Member-facing paging set

- Satisfied by: `manifest/apps.yaml` `paging:`, `scripts/maint/lib/paging.py`, `scripts/maint/lib/notify.py`, `scripts/maint/bootstrap-kuma-monitors.py`
- Story: As the operator, I want Discord pages only for what members feel, so that every page is worth acting on.
- Acceptance:
  - THE SYSTEM SHALL page Discord only for monitors listed in the manifest `paging:` block, each with a non-empty reason (13 monitors on 2026-12-21).
  - WHEN a notify names a monitor outside that set, or names none, THE SYSTEM SHALL record it in `notify.log` with outcome `weekly` and in the weekly roll-up instead of paging.
  - IF the paging block cannot be read THEN THE SYSTEM SHALL page tagged notifies anyway (fail open) and keep untagged ones quiet.
  - WHEN a page is `error` or `critical` THE SYSTEM SHALL mention the operator; `warning` and `info` SHALL NOT.
  - WHEN the Kuma channels are reconciled THE SYSTEM SHALL attach the auto-heal webhook to every monitor and the Discord channel to exactly the paging set, and SHALL fail the reconcile on any mismatch.
  - WHEN a page that opens a job (FR-FIX-01) is posted by notify THE SYSTEM SHALL add the line "Claude has been called." to it; when the fixer is off or at a limit the line SHALL say that instead.
  - THE SYSTEM SHALL put a fixed line on Kuma's own channel messages that says Claude answers DOWN alerts there.

### FR-PAGE-02 Fleet storm

- Satisfied by: `scripts/maint/lib/fleet.py`, `scripts/maint/lib/pusher.py`
- Story: As the operator, I want one message for a correlated outage, so that a reboot is not 20 separate pages.
- Acceptance:
  - WHEN 8 or more app monitors are down in the same cycle THE SYSTEM SHALL mark a fleet storm, push the fleet monitor DOWN with the count, and send one warning naming up to 8 apps.
  - WHEN the storm clears THE SYSTEM SHALL send one info note.

### FR-FIX-01 A page opens one Claude job (added)

- Satisfied by: `scripts/maint/lib/fix_jobs.py`, `scripts/maint/lib/notify.py`, `scripts/maint/page-fixer.py`
- Story: As the operator, I want each page to start a repair by itself, so that I do not have to start it.
- Acceptance:
  - WHEN a monitor of the manifest `paging:` block goes DOWN in Kuma, or a `warning`, `error` or `critical` notify is posted for such a monitor, THE SYSTEM SHALL open a Claude job within 2 minutes.
  - WHILE a job is open THE SYSTEM SHALL add further pages to that job and SHALL NOT start a second one.
  - THE SYSTEM SHALL NOT open a job for a page that is held for the weekly summary, for an `info` post, or for Claude's own posts.
  - WHILE the Monday maintenance window or a provider maintenance is active THE SYSTEM SHALL keep the job waiting and start it afterwards, if the monitor is still DOWN.
  - WHEN every monitor of a job is UP before Claude has started THE SYSTEM SHALL close the job without using the API.

### FR-FIX-02 Claude reports in the alert channel (added)

- Satisfied by: `scripts/maint/page-fixer.py`
- Story: As the operator, I want to see in the channel that Claude has the job and how it ended, so that I know whether I must act.
- Acceptance:
  - WHEN a job is opened THE SYSTEM SHALL post "Claude: job received" with the monitor names to the alert channel, without a mention.
  - WHEN a job ends and every monitor of the job is UP THE SYSTEM SHALL post "Claude: complete" with the cause, what was done and the cost, without a mention.
  - IF a monitor of the job is still DOWN 10 minutes after Claude has finished, or Claude failed, ran out of time or money, or could not start, THEN THE SYSTEM SHALL post "Claude: operator needed" with the reason and mention the operator.
  - THE SYSTEM SHALL decide "complete" from the monitor state, never from Claude's own statement.
  - THE SYSTEM SHALL mask member addresses in these posts and SHALL NOT name a member or what a member watches.

### FR-FIX-03 Claude repairs through a fixed list of actions (added)

- Satisfied by: `scripts/maint/fixer_tools.py`, `scripts/maint/page-fixer.py`
- Story: As the operator, I want an unattended Claude to be unable to do harm, so that a hostile file name in a log cannot steer it into damage.
- Acceptance:
  - THE SYSTEM SHALL give Claude one program with a fixed list of actions, and no other shell command, file access or web access.
  - THE SYSTEM SHALL offer: status, quota, unit state, logs, a canary run, recovery or restart of an app of the manifest, restart of Kuma or of the pusher, a missing search and removal of a stuck download.
  - THE SYSTEM SHALL refuse logs of Plex, Seerr, Tautulli, Listmonk and nginx, because they hold member identity.
  - THE SYSTEM SHALL offer no action that deletes library media, changes member access, changes code or configuration, or shows a secret.
  - WHILE an app is still inside its start grace (FR-HEAL-01) THE SYSTEM SHALL refuse to restart it.
  - WHERE the monitor is QFlix Entitlement Gate, Canary Quota or Canary REA Liveness THE SYSTEM SHALL offer only the reading actions, and Claude reports the cause.
  - WHEN the cause is a defect in the code THE SYSTEM SHALL report it as "operator needed" and SHALL NOT change the code, because code changes need an approved specification.
  - THE SYSTEM SHALL record every action of a job on the box.

### FR-FIX-04 Spending limits and off switch (added)

- Satisfied by: `scripts/maint/lib/fix_jobs.py`, `manifest/apps.yaml` `fixer:`, `scripts/configure/350-claude-fixer-install.sh`
- Story: As the operator, I want the free monthly credit to be enough, so that a bad day never costs money.
- Acceptance:
  - THE SYSTEM SHALL stop a job at 5 US dollars or 25 minutes.
  - IF the jobs of the UTC day have cost 20 dollars, or those of the UTC month 100 dollars, THEN THE SYSTEM SHALL NOT start Claude and SHALL post "operator needed" with that reason.
  - IF a monitor already had 2 jobs in the last 24 hours THEN THE SYSTEM SHALL NOT start a third one and SHALL post "operator needed".
  - IF the cost of a job cannot be read THEN THE SYSTEM SHALL count it as 5 dollars.
  - WHEN the operator switches the fixer off THE SYSTEM SHALL page as before, without a job.
  - THE SYSTEM SHALL use an API key of its own and SHALL NOT use the subscription.

### FR-FIX-05 The fixer is watched (added)

- Satisfied by: `scripts/maint/page-fixer.py`, `scripts/maint/lib/kuma.py`, `scripts/maint/systemd/manitoba-maint-page-fixer.timer`
- Story: As the operator, I want to know when the fixer itself is dead, so that I do not wait for it.
- Acceptance:
  - WHEN the fixer has not run for 10 minutes THE SYSTEM SHALL turn its own Kuma monitor DOWN.
  - WHEN a job is found that was cut off, for example by a restart of the box, THE SYSTEM SHALL close it as "operator needed".

### FR-AUD-01 Offline audit regime

- Satisfied by: `scripts/maint/qflix-audit.py`, `scripts/maint/lib/audit/`, `manifest/defect-classes.yaml`
- Story: As the operator, I want defect classes checked on every commit, so that known failure shapes cannot come back.
- Acceptance:
  - WHEN `scripts/maint/qflix-audit.py` runs THE SYSTEM SHALL enumerate only git-tracked files, exit 0 with no enforced findings, 1 with any enforced finding (C-01, C-07, C-10, C-11, C-12), and 2 on a regime integrity failure or a lapsed residual review.
  - THE SYSTEM SHALL produce the same report digest for the same commit, excluding generation metadata.
  - WHEN the daily audit timer runs THE SYSTEM SHALL push the result to the "QFlix Audit Regime" monitor.

### FR-AUD-02 Live audit

- Satisfied by: `scripts/maint/qflix-audit-live.py`
- Story: As the operator, I want the running box compared with the repo, so that drift that only exists live is found.
- Acceptance:
  - WHEN `qflix-audit-live.py` runs (4 times a day) THE SYSTEM SHALL check L-01 to L-09: undeployed and unrepresented units, the live Kuma monitor set, secret modes, self-pusher tokens, quota headroom, stale-green monitors, swapped-app listen sets and Kuma channel wiring.
  - WHEN it finds drift THE SYSTEM SHALL exit 1 and push DOWN listing the classes; WHEN a class could not be checked THE SYSTEM SHALL push DOWN "PARTIAL".

### FR-AUD-03 Deploy drift

- Satisfied by: `scripts/canaries/deploy-drift.sh`, `scripts/maint/lib/deploy_parity.py`
- Story: As the operator, I want to know the box runs exactly what master holds, so that master is what gets promoted.
- Acceptance:
  - WHEN the hourly deploy-drift canary runs THE SYSTEM SHALL fetch origin and compare every deployed script, the deployed manifests, `appctl` and the unit files byte for byte with `origin/master`.
  - IF a deployed file differs, exists only on the box, or was never shipped by an installer, or the fetch fails THEN THE SYSTEM SHALL report it by stage.

### FR-AUD-04 Workstation audit dead-man

- Satisfied by: `scripts/canaries/rea-liveness.sh`
- Story: As the operator, I want the weekly log audit on my PC watched from the box, so that its failures are never silent.
- Acceptance:
  - WHEN the REA heartbeat is older than 360 h, its verdict has frozen, or its last run failed THE SYSTEM SHALL red the rea-liveness canary.
  - WHEN REA produced no verdict for longer than 192 h, or its weekly summary was undelivered for 12 h THE SYSTEM SHALL red the canary.
  - IF the heartbeat is missing, empty, malformed or carries an unknown outcome THEN THE SYSTEM SHALL exit 2 (cannot assert).

### FR-LIB-01 Per-file retention reaper

- Satisfied by: `scripts/maint/qflix-reaper.py`
- Story: As the operator, I want old media removed by rule within the quota, so that the library never fills up.
- Acceptance:
  - WHEN the reaper runs with `--execute` THE SYSTEM SHALL delete only movie and episode files strictly older than the threshold (default and floor 45 days), dated by the Plex item `addedAt` corroborated by the *arr `dateAdded`.
  - IF a file's age cannot be determined, its Plex item does not resolve to exactly one *arr record, or it matches the exclude file THEN THE SYSTEM SHALL keep it.
  - WHEN candidates exceed `--max-items` (default 50) THE SYSTEM SHALL delete the oldest and defer the rest; WHEN any library's candidates exceed `--max-pct` THE SYSTEM SHALL abort before any delete.
  - THE SYSTEM SHALL write a manifest of planned deletions before the first delete.
  - WHEN an ended series has no files left and no `permanent` tag THE SYSTEM SHALL remove its record, delete the Plex item and reconcile Seerr so it can be requested again.
  - WHEN run without `--execute` THE SYSTEM SHALL change nothing.

### FR-LIB-02 Quota response

- Satisfied by: `scripts/canaries/quota.sh`
- Story: As the operator, I want the slot quota defended automatically, so that downloads never stop for space.
- Acceptance:
  - WHEN home-filesystem quota use reaches 80% THE SYSTEM SHALL warn; at 90% it SHALL run the reaper with `--execute --max-pct 100` and red the canary; at 98% it SHALL red for operator action without running the reaper.
  - THE SYSTEM SHALL read the quota for the filesystem holding the home directory only.

### FR-LIB-03 Torrent janitor

- Satisfied by: `scripts/maint/qflix-torrent-janitor.py`
- Story: As the operator, I want finished torrents cleared once seeded, so that disk goes to the library.
- Acceptance:
  - WHEN a torrent is complete, seeding, in an *arr category, not in any *arr queue, and has ratio of at least 2.0 or is older than 30 days THE SYSTEM SHALL delete it and its download files, leaving hardlinked library files intact.
  - IF any *arr queue cannot be read THEN THE SYSTEM SHALL abort with no deletes.
  - THE SYSTEM SHALL cap deletes at 20 per run, abort above 95% of candidates, and skip during the maintenance window.

### FR-LIB-04 Media janitors

- Satisfied by: `scripts/maint/audio-disposition-janitor.py`, `scripts/maint/unknown-codec-stream-janitor.py`, `scripts/maint/qflix-poster-janitor.py`, `scripts/maint/qflix-anime-janitor.py`
- Story: As a member, I want every file to play with English audio by default, so that playback just works.
- Acceptance:
  - WHEN a non-anime file defaults to a non-English or duplicate default audio while an English track exists THE SYSTEM SHALL make English the sole default by a stream-copy remux, verified with ffprobe and swapped atomically, skipping files in an active session.
  - WHEN a file carries a stream with an unknown codec THE SYSTEM SHALL remux it without that stream, verify the stream count and replace it atomically.
  - WHEN an item's poster is release artwork THE SYSTEM SHALL select the best agent poster and SHALL never touch operator uploads.
  - WHEN a title's genre and original language disagree with its library (anime vs not anime) THE SYSTEM SHALL move it between libraries without deleting files, capped per run.

### FR-LIB-05 Download unstick and re-grab guard

- Satisfied by: `scripts/maint/arr-housekeeping.py` (`--unstick`)
- Story: As a member, I want stuck downloads replaced, so that requests finish without the operator.
- Acceptance:
  - WHEN a queue item is completed but not imported for 6 h, stuck on metadata for 6 h, stalled with no peers for 4 h, part of a stalled slow cluster, or an executable payload THE SYSTEM SHALL remove it from the client, blocklist it and let the *arr search again, at most 10 actions per run and 5 per *arr.
  - WHEN 5 or more downloads on one *arr are stuck on import at once THE SYSTEM SHALL treat it as systemic, take no import-mode action on that *arr and tell the operator.
  - WHEN the same item is blocklisted 3 times within 24 h THE SYSTEM SHALL unmonitor (park) it before deleting, and unpark it once it has a file.

### FR-LIB-06 Missing search and quality fallback

- Satisfied by: `scripts/mcp/missing.py`, `scripts/mcp/quality_fallback.py`, `scripts/mcp/specials_policy.py`
- Story: As a member, I want missing titles found eventually, so that requests are not stuck forever.
- Acceptance:
  - THE SYSTEM SHALL fire a missing-item search on every *arr daily at 07:00 UTC.
  - WHEN a movie has been searched and missing for 5 days THE SYSTEM SHALL switch it to the HDTV fallback profile, at 10 days to the SD fallback profile, and at 15 days restore its profile, unmonitor it and alert; a grab at any stage SHALL restore the original profile.
  - WHEN an episode has been missing for 30 days THE SYSTEM SHALL park it and re-arm it after 14, 28, 56 and then 112 days.
  - THE SYSTEM SHALL keep Season 0 unmonitored on both Sonarr instances.

### FR-LIB-07 Transcode policy

- Satisfied by: `scripts/configure/50b-tdarr-config.py`, `scripts/configure/tdarr-flows/qflix-direct-play-fix.json`
- Story: As a member, I want every file to direct-play, so that low-bandwidth clients work.
- Acceptance:
  - WHEN a video is not h264 8-bit at level 4.1 or below THE SYSTEM SHALL re-encode it to h264 8-bit High@4.1, and WHEN primary audio is not AAC it SHALL add an English 2-channel AAC track, keeping the original.
  - THE SYSTEM SHALL run Tdarr health checks with ffmpeg, never HandBrake, and cap workers at 2 transcode and 1 health check.

### FR-ENT-01 Three-valued entitlement

- Satisfied by: `scripts/maint/qflix-entitlement.py`, `scripts/maint/lib/entitlement.py`, `scripts/maint/lib/plexshare.py`, `scripts/maint/lib/seerrusers.py`
- Story: As the operator, I want access to follow payment without ever cutting someone off on a bad answer, so that the gate is safe to run unattended.
- Acceptance:
  - WHEN the gate looks up a household THE SYSTEM SHALL treat the answer as YES, NO or UNKNOWN; only YES grants and only NO revokes.
  - IF the lookup errors, times out, is malformed, or reports stale not-entitled THEN THE SYSTEM SHALL treat it as UNKNOWN and freeze that household: no grant, no reduction, no clock.
  - WHEN a household is NO THE SYSTEM SHALL keep its access for the roster's `grace_days` (code default 3) and then reduce it to the floor (Welcome plus the test library, Seerr permissions 0), keeping the Plex share.
  - WHEN a household is YES THE SYSTEM SHALL share every library except the floor libraries and restore its Seerr permissions, never shrinking held content.
  - WHILE a household is exempt THE SYSTEM SHALL not look it up, gate it or provision it.

### FR-ENT-02 Gate safety rails

- Satisfied by: `scripts/maint/qflix-entitlement.py`, `scripts/maint/lib/members.py` (`gate_is_armed`)
- Story: As the operator, I want the gate to refuse mass changes, so that one bad run cannot lock out the membership.
- Acceptance:
  - THE SYSTEM SHALL mutate only when the roster is armed with no unresolved households, `--execute` is given (by an on-box drop-in), and the maintenance window is not active.
  - WHEN more than 10 mutations are due THE SYSTEM SHALL defer the rest to the next run.
  - WHEN more than 34% of governed households would be reduced in one run THE SYSTEM SHALL reduce nobody, still apply grants, page and go red.
  - THE SYSTEM SHALL run every 15 minutes and send a masked countdown of pending reductions at 17:00 UTC (daily within 7 days, otherwise Mondays).

### FR-MEM-01 Mailing list follows eligibility

- Satisfied by: `scripts/ops/listmonk-sync.py`, `scripts/maint/lib/mail_members.py`
- Story: As a member, I want newsletters only while I am a member, so that my address is not kept or mailed after I leave.
- Acceptance:
  - WHEN the nightly sync runs THE SYSTEM SHALL add only people in the gate's eligible snapshot, and SHALL abort before any change if the snapshot is missing or older than 48 h.
  - WHEN a member stops being eligible THE SYSTEM SHALL unsubscribe them from the one list only, never delete or blocklist them, back up first, and abort if more than 12 removals are due.
  - WHILE a member is a `plex_only` tagalong THE SYSTEM SHALL give them no Seerr account and no newsletter.

### FR-MEM-02 Weekly newsletter

- Satisfied by: `scripts/qflix-newsletter/`, `scripts/maint/systemd/qflix-newsletter.timer`
- Story: As a member, I want a weekly email of what is new, so that I know what to watch.
- Acceptance:
  - WHEN Monday 15:00 UTC arrives THE SYSTEM SHALL send the newsletter with recent additions, a 14-day upcoming calendar, library counts and a "Behind the scenes" section.
  - WHEN this week's digest blurb exists THE SYSTEM SHALL use it; otherwise it SHALL fall back to a commit recap, and hide the section if there is none.

### FR-DASH-01 Public dashboard

- Satisfied by: `apps/qflix-dash/src/lib/server/` (`status.ts`, `usage.ts`, `ratelimit.ts`)
- Story: As a member, I want one homepage with links and service status, so that I can tell whether QFlix is up.
- Acceptance:
  - WHEN the homepage is requested THE SYSTEM SHALL show the tiles, Plex and Seerr status (cached 30 s) and the stack's own CPU and RAM use (cached 4 s).
  - THE SYSTEM SHALL never show another tenant's processes or any member's viewing activity.
  - WHEN the support form is used THE SYSTEM SHALL accept at most 3 messages per hour.

### FR-PRIV-01 Member privacy

- Satisfied by: `tests/unit/test_no_pii_in_repo.py`, `tests/unit/test_pii_repr_sweep.py`, `tests/unit/test_mcp_dispatch.py`
- Story: As a member, I want what I watch kept private, so that QFlix never exposes my activity.
- Acceptance:
  - THE SYSTEM SHALL not surface any member's viewing activity (who watched what, who is streaming now) in any dashboard, tool, report or log the repo produces; content presence and counts are allowed.
  - THE SYSTEM SHALL keep member emails, usernames and real hostnames out of every tracked file, enforced by tests over `git ls-files`: FR-PRIV-02 and FR-PRIV-03.
  - WHEN a member address must appear in an operator message THE SYSTEM SHALL mask it.
  - Member identity in collected logs: FR-LOG-03 and FR-LOG-04.

### FR-PRIV-02 Member names and public addresses are refused in every tracked text file (added)

- Satisfied by: `tests/unit/test_no_pii_in_repo.py` (`pii_findings`)
- Story: As a member, I want my name kept out of the public code, so that nobody learns from it what I watch.
- Acceptance:
  - WHEN a tracked JSON, JSONL, YAML, TOML, XML or CSV file, a Markdown table, or an object or tag written inside any other text file pairs a member key with a usage key THE SYSTEM SHALL fail unless the name is synthetic (`user-<x>`).
  - WHEN a key that only ever holds a member's name (`friendly_name`, `displayName`, `plexUsername`, `jellyfinUsername`, `requestedBy`) has a literal value THE SYSTEM SHALL fail unless the value is synthetic, with or without a usage key beside it.
  - WHEN a name is the key of an activity row THE SYSTEM SHALL fail unless it is synthetic.
  - WHEN any tracked text file holds a public IPv4 address, dotted or in the dashed `plex.direct` form, THE SYSTEM SHALL fail.
  - IF a structured file cannot be parsed THEN THE SYSTEM SHALL still check it as plain text.
- Known limit: a name in running prose has the shape of any other word, so no test sees it.

### FR-PRIV-03 A finding never repeats what it found (added)

- Satisfied by: `tests/unit/test_no_pii_in_repo.py`
- Story: As a member, I want a failed check to hide what it caught, so that the public test log does not publish it.
- Acceptance:
  - WHEN any check in the file fails THE SYSTEM SHALL print the file and the line or path only, never the name, address or hostname.
  - WHEN part of a path could itself be a name or an address THE SYSTEM SHALL print `*` in its place.

### FR-SEC-01 Secrets

- Satisfied by: `scripts/lib/secrets.sh`, `scripts/maint/lib/secrets.py`, `scripts/maint/qflix-audit-live.py` (L-04)
- Story: As the operator, I want credentials outside the public repo and locked down on the box, so that publishing the repo leaks nothing.
- Acceptance:
  - THE SYSTEM SHALL read secrets only from the untracked secrets directory and write them mode 600.
  - IF a secret file on the box grants any group or world permission THEN THE SYSTEM SHALL report it as a live audit finding (L-04).
  - WHERE a service has a password file of its own THE SYSTEM SHALL use that file first in every script that logs in to or installs the service, and the shared password only when the file is missing or empty.
  - WHEN a new box is prepared THE SYSTEM SHALL copy the password file of every service that has one, and SHALL go on without an error when an optional file is missing.

### FR-DEP-01 Release path

- Satisfied by: GitHub branch protection (per `CLAUDE.md`), `scripts/configure/240-maintenance-install.sh` (install smoke), `scripts/data/qflix-faq.html`, `scripts/canaries/deploy-drift.sh`, `scripts/smoke-test-plex.sh`
- Story: As the operator, I want only tested code on the box, so that master is always safe to deploy.
- Acceptance:
  - THE SYSTEM SHALL accept changes to master only through a pull request with green `pytest`, `audit` and `pwsh` checks.
  - WHEN `240-maintenance-install.sh` deploys THE SYSTEM SHALL ship the maintenance system and fail unless its install smoke passes, including a scheduled timer and a push token for every canary.
  - THE SYSTEM SHALL not run deploys during the maintenance window.
  - THE SYSTEM SHALL give members a FAQ whose status link opens the live status page.
  - WHEN the deployed FAQ differs from the FAQ on master THE SYSTEM SHALL report it as deploy drift.
  - THE SYSTEM SHALL NOT stop a member stream from a smoke test.

### FR-APP-04 App lifecycle commands (added)

- Satisfied by: `scripts/maint/lib/lifecycle.py`, `scripts/maint/lib/cli.py`, `scripts/lib/appctl`
- Story: As the operator, I want one command for every app, so that I do not need to know how each one is hosted.
- Acceptance:
  - WHEN start, stop, restart or status is asked of an app THE SYSTEM SHALL use the user service for a `systemd` app and the provider command for a `ucc` app.
  - WHEN start, stop or restart is asked of a `cron` or `library` app THE SYSTEM SHALL answer "not applicable" and change nothing.

### FR-APP-05 Upgrades and version pins (added)

- Satisfied by: `scripts/maint/lib/lifecycle.py` (`upgrade`), `versions.env`, `scripts/maint/app-upgrade-all.sh`
- Story: As the operator, I want upgrades that undo themselves, so that a bad release does not become an outage.
- Acceptance:
  - WHEN an app is upgraded without a version THE SYSTEM SHALL use its pin, and IF the version is above the declared ceiling THEN THE SYSTEM SHALL refuse.
  - WHEN an upgraded app fails its health check and a previous version is known THE SYSTEM SHALL return to that version and record the result. Provider-managed apps have no rollback, because the provider picks the version.
  - WHILE an app that recently moved to a native service is in its soak period THE SYSTEM SHALL skip its upgrades, and IF the soak date is unreadable THEN THE SYSTEM SHALL also skip them.
  - WHEN the weekly provider sweep runs THE SYSTEM SHALL upgrade one app at a time and never touch a dormant container or Postgres.

### FR-APP-06 Provider maintenance (added)

- Satisfied by: `scripts/maint/lib/ucc.py`, `scripts/maint/lib/ucc_response.py`, `scripts/maint/lib/deep_check.py`
- Story: As a member, I want to be told when the hosting company is doing maintenance, so that I do not think QFlix is broken.
- Acceptance:
  - THE SYSTEM SHALL check every 5 minutes whether the provider blocks app starts.
  - WHEN one check finds the block THE SYSTEM SHALL post an incident on the status page, email subscribers and note it in Discord.
  - WHEN three checks in a row find it gone THE SYSTEM SHALL remove the incident, send the "complete" email and check every app.
  - IF a check cannot get an answer THEN THE SYSTEM SHALL keep the last known state.

### FR-APP-07 Configuration sync (added)

- Satisfied by: `manifest/apps.yaml` (`recyclarr`, `buildarr`, `kometa`, `upgradinatorr`), `scripts/configure/50-buildarr-install.sh`, `scripts/configure/55-kometa-install.sh`, `scripts/configure/56-recyclarr-install.sh`
- Story: As the operator, I want app settings and collections kept in shape by jobs, so that they do not drift by hand.
- Acceptance:
  - THE SYSTEM SHALL sync quality profiles weekly (Recyclarr, Sunday 04:30 UTC), app settings daily (Buildarr, 04:30 UTC) and Plex collections daily (Kometa, 03:30 UTC).
  - WHEN one of these jobs fails THE SYSTEM SHALL turn its own monitor red.

### FR-LOG-01 Central log store (added)

- Satisfied by: `scripts/maint/qflix-vlogs-ingest.py`, `scripts/maint/systemd/victorialogs.service`, `scripts/canaries/vlogs-stall.sh`, `scripts/canaries/vlogs-time-integrity.sh`
- Story: As the operator, I want every app's log in one searchable place, so that I can explain a fault after it happened.
- Acceptance:
  - THE SYSTEM SHALL collect new lines from every managed app log every 5 minutes and keep them for 90 days.
  - THE SYSTEM SHALL remember its position in each log, so that a line is not stored twice in normal running.
  - THE SYSTEM SHALL serve the log store on the box's loopback address only.
  - WHEN no log line arrived for 15 minutes, or a tracked app had none for 30 minutes, THE SYSTEM SHALL red the vlogs-stall canary.

### FR-LOG-02 Hourly collector (added)

- Satisfied by: `scripts/maint/qflix-collect.py`, `scripts/mcp/unstick.py`
- Story: As the operator, I want an hourly record of queues and downloads, so that stuck items are found and replaced while I am away.
- Acceptance:
  - THE SYSTEM SHALL take a snapshot every hour, compare the last three, and replace at most 10 stuck downloads a day.
  - IF the matching Sonarr or Radarr is red THEN THE SYSTEM SHALL refuse to replace anything on it.
  - THE SYSTEM SHALL keep snapshots 30 days, collected logs 7 days and events 365 days.

### FR-LOG-03 Member identity is masked in collected logs (added)

- Satisfied by: `scripts/mcp/log_privacy.py`, `scripts/mcp/logs.py` (`parse_line`), `scripts/local-llm/qflix-rea.ps1` (`collect_cap`), `tests/unit/test_log_privacy.py`
- Story: As a member, I want my name and address kept out of the collected logs, so that nobody who reads them learns who I am.
- Acceptance:
  - WHEN a collected log line contains an email address THE SYSTEM SHALL replace it with `<email>`.
  - WHEN it contains a public internet address, version 4 or 6, THE SYSTEM SHALL replace it with `<ip>`.
  - WHEN it contains the name of a member known to Seerr or Tautulli, in any letter case and as a whole word, THE SYSTEM SHALL replace it with `<member>`.
  - WHERE a member's name is shorter than 5 characters THE SYSTEM SHALL replace it only next to a word that marks a user, such as `user`, `username` or `friendly_name`, so that ordinary words survive.
  - THE SYSTEM SHALL apply this before a line is stored, returned by a workstation tool, or handed to the review agent.
  - THE SYSTEM SHALL keep private addresses, version numbers and the operator's own account name readable.

### FR-LOG-04 No member list, no member-facing logs (added)

- Satisfied by: `scripts/mcp/log_privacy.py` (`load_members`), `scripts/maint/qflix-vlogs-ingest.py`, `scripts/mcp/logs.py` (`collect_for`)
- Story: As a member, I want logs held back when my name cannot be recognized, so that a broken database does not expose me.
- Acceptance:
  - IF the member list cannot be read THEN THE SYSTEM SHALL hold back the logs of Seerr, Tautulli, Plex, Listmonk and nginx, and report an error that names the cause without naming a member.
  - WHEN the list can be read again THE SYSTEM SHALL collect the held-back lines, so that none is lost.
  - WHILE the list cannot be read THE SYSTEM SHALL keep collecting every other app, with emails and public addresses masked.

### FR-WS-01 Workstation tool server (added)

- Satisfied by: `scripts/local/qflix-mcp/qflix_mcp.py`
- Story: As the operator, I want Claude to read QFlix's state through fixed tools, so that questions do not need raw server access.
- Acceptance:
  - THE SYSTEM SHALL offer 14 tools: status, app queues, torrents, torrent history, stale items, recent events, app logs, log search, list of log sources, Plex libraries, refresh, search for missing, diagnose stuck and replace stuck.
  - WHEN an answer comes from an old snapshot THE SYSTEM SHALL say so in the answer.

### FR-WS-02 Weekly log audit on the workstation (added)

- Satisfied by: `scripts/local-llm/qflix-rea.ps1`, `manifest/rea-noise-classes.yaml`
- Story: As the operator, I want a second opinion on the logs each week, so that problems no canary covers still surface.
- Acceptance:
  - THE SYSTEM SHALL read the logs with local models every Monday from 12:00 workstation time and retry hourly until it has a verdict or midnight comes.
  - WHEN fewer than two models agree on a finding THE SYSTEM SHALL record it and SHALL NOT report it as a fault.
  - WHILE the PC has been up for less than 15 minutes THE SYSTEM SHALL keep waiting for the tunnel and SHALL NOT record or page `tunnel_timeout`.
  - WHEN the PC has been up for 15 minutes or more, or its uptime cannot be read, THE SYSTEM SHALL wait 120 s for the tunnel.
  - FR-AUD-04 watches this job from the box.

### FR-WS-03 Workstation tunnel watchdog (added)

- Satisfied by: `scripts/local/tunnel-lib.ps1`, `tests/local-llm/test-tunnel-lib.ps1`
- Story: As the operator, I want the tunnel repaired soon after a boot, so that nothing on my PC pages because it was not up yet.
- Acceptance:
  - WHILE the tunnel watchdog has run for less than 10 minutes THE SYSTEM SHALL check the tunnel every 30 s, and after that every 300 s.
  - WHEN a check finds the tunnel down and its ssh process is older than 45 s, or has ended, THE SYSTEM SHALL restart it.
  - THE SYSTEM SHALL give up a connection attempt after 15 s.
  - THE SYSTEM SHALL keep the error output of ssh in a local log of at most 1 MB, with the time of each start.

### FR-PHONE-01 QFlix Admin app (added)

- Satisfied by: `apps/heartbeat-android/`, `scripts/mcp/dispatch.py`, `scripts/configure/provision-admin-key.sh`
- Story: As the operator, I want to see and restart QFlix from my phone, so that a fault does not wait until I am home.
- Acceptance:
  - WHEN the phone's key signs in THE SYSTEM SHALL run one fixed program that accepts only its own list of actions: status, quota, list apps, start, stop, restart, search for missing, replace a stuck download, library check and logs.
  - THE SYSTEM SHALL offer no action that returns viewing sessions, watch history or any member's name.
  - WHEN logs are asked for THE SYSTEM SHALL allow only apps whose logs hold no member identity, and refuse Plex, Seerr, Tautulli, Listmonk and nginx.
  - WHILE the provider blocks starts THE SYSTEM SHALL say so instead of failing without a reason.

### FR-PHONE-02 Fix from the phone (added)

- Satisfied by: `apps/heartbeat-android/` (`RoutineFire.kt`, `FixScreen.kt`), `docs/superpowers/specs/2026-10-21-phone-fixer-design.md`
- Story: As the operator, I want to describe a fault on my phone and have it fixed with my workstation off.
- Acceptance:
  - WHEN a prompt is sent from the Fix page THE SYSTEM SHALL start a Claude cloud session and return its link.
  - THE SYSTEM SHALL keep the start token in the app's private storage and out of this repo.
  - THE SYSTEM SHALL reach the box only through a private workflow that refuses to run during the Monday window.

### FR-DASH-02 Member sign-in and support (added)

- Satisfied by: `apps/qflix-dash/src/lib/server/` (`session.ts`, `membership.ts`, `support.ts`), `apps/qflix-dash/src/routes/api/`
- Story: As a member, I want to ask for help from the home page, so that I do not need another account.
- Acceptance:
  - WHEN a person signs in with Plex THE SYSTEM SHALL allow support messages only if Plex, or Seerr as fallback, lists them as a member; any lookup error SHALL count as "not a member".
  - THE SYSTEM SHALL keep the sign-in for 30 minutes in a signed cookie and store no session on the server.
  - WHEN a support message is sent THE SYSTEM SHALL deliver it to the operator in Discord.

### FR-PUB-01 Invite page figures (added)

- Satisfied by: `scripts/maint/qflix-stats.py`, `scripts/maint/qflix-stats-serve.sh`
- Story: As an invited person, I want to see what the library holds before I join.
- Acceptance:
  - WHEN the invite page's server connects with its key THE SYSTEM SHALL return library figures and ignore any other command.

### FR-BAK-01 Backups (added)

- Satisfied by: `scripts/maint/prune-app-backups.sh`, `scripts/local-llm/backup-untracked.ps1`
- Story: As the operator, I want old backups trimmed and unversioned files protected, so that a disk fault does not lose the setup.
- Acceptance:
  - THE SYSTEM SHALL keep the newest 3 provider backup archives per app and remove older ones every Sunday at 03:30 UTC.
  - THE SYSTEM SHALL copy and verify the workstation files that this repo leaves out.
  - Known limit: the app database backups stay on the same disk as the apps (SPECIFICATION.md, "Known gaps", item 1).

### FR-AUD-05 Smoke test (added)

- Satisfied by: `scripts/smoke-test.sh`, `scripts/smoke-test-plex.sh`
- Story: As the operator, I want one command that tests the running service, so that I know a deploy worked.
- Acceptance:
  - WHEN `scripts/smoke-test.sh` runs THE SYSTEM SHALL check indexers, app-to-downloader links, disk quota, the home page and the maintenance system, and exit non-zero on a critical failure.

### FR-DEP-02 Seerr build (added)

- Satisfied by: `.github/workflows/seerr-artifact.yml`, `versions.env`
- Story: As the operator, I want Seerr built for this box, so that it runs natively at a pinned version.
- Acceptance:
  - WHEN the Seerr pin changes on master THE SYSTEM SHALL build and start it inside the box's own operating system version, publish it once as release `seerr-v<version>`, and check the published file against the pin.
