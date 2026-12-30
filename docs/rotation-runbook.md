# Secret rotation runbook (QFLX-126)

Operator-run. Nothing here is automated, and no step prints a secret. Every
secret named below is a file under `secrets/` (workstation) and/or `~/secrets/`
(box); this page gives file names only.

## Rules for every rotation

1. **Window.** Never rotate during the Monday maintenance window,
   **Monday 11:00-15:00 UTC**: no box operations of any kind then (the
   maintenance window is a no-op window). Rotate any other day, ideally
   right after a green canary round.
2. **One secret at a time.** Rotate, verify, only then start the next.
3. **Order of operations:** (1) change the secret at its source, (2) write the
   new value to the file on the box, (3) write the same value to the
   workstation `secrets/` copy, (4) run the verify step, (5) record the date.
   Write files with mode `600`; never paste a value into chat, a ticket or a
   commit.
4. **Rollback:** before step 1 keep the old value in a mode-600 scratch file
   (`~/secrets/<name>.prev`). If verify fails, put the old value back at the
   source, restore the file from `.prev`, re-run verify. Delete `.prev` only
   after the next full green canary round.

## Split files (optional; absent = old behaviour)

| File | Consumers | Absent or empty means |
|---|---|---|
| `qbittorrent.password` | `canaries/qbit-stall.sh`, `canaries/hardlink-integrity.sh` | they log in to qBit with `htpasswd.password` |
| `uptimekuma.password` | `maint/bootstrap-kuma-monitors.py`, `configure/72-mcp-workstation-kuma-monitor.py`, `maint/audit-kuma-state.py` (via `maint/lib/kuma_auth.py`), `migrate/kuma_channels.py`, `ops/tautulli-gate-watch.sh` | order stays `htpasswd.password`, then `shared-admin.password` |
| `sabnzbd.password` | `configure/90-sabnzbd-usenet-install.sh` | a new install gets `htpasswd.password` |
| `listmonk.admin_password` | `configure/43-listmonk-install.sh` | a new install gets `htpasswd.password` |

Creating a split file changes nothing until the matching service really has
that password. Set the service first, then create the file.

## Per-secret steps

### qBittorrent WebUI password (`qbittorrent.password`)
1. Set the new WebUI password in qBittorrent (Tools, Options, Web UI).
2. Write it to `~/secrets/qbittorrent.password` on the box (mode 600).
3. Verify: run `canaries/qbit-stall.sh` once; expect `qbit-flowing`, not
   `qbit-auth-fail`.
4. Rollback: restore the old password in qBit and the old file content.

Consumers that still read `htpasswd.password` for qBit: none after this
change for the two canaries; `*arr` download-client entries hold their own copy
inside each app (change them in each app's Settings, Download Clients).

### qbit-stall canary
The canary has no password of its own: it uses `qbittorrent.password`, else
`htpasswd.password`. Rotate by rotating qBit above; nothing else to change.

### Uptime Kuma admin password (`uptimekuma.password`)
1. Change the password in Kuma (Settings, Profile).
2. Write it to workstation `secrets/uptimekuma.password` (the Kuma scripts run
   from the workstation over the tunnel) and to the box copy if a box-side run
   needs it.
3. Verify: `python scripts/maint/audit-kuma-state.py` with the tunnel open
   lists monitors without a login error.
4. Rollback: restore the old password in Kuma; delete or restore the file.

### Web server password (`htpasswd.password`)
Since 2026-12-30 it guards only `/webdav` and is the fallback for a service
with no password file of its own. The Ultra.cc panel is not needed.
1. Make sure the own files exist (`qbittorrent.password`,
   `uptimekuma.password`, `sabnzbd.password`, `listmonk.admin_password`), so
   nothing falls back to the value you change.
2. On the box, build the line with `htpasswd -niB quadstronaut` and give the
   password on standard input. Do not use `app-password www -p`: it puts the
   password in the process list of a shared server. Replace `~/www/.htpasswd`
   with the line and keep the file mode.
3. Write `~/secrets/htpasswd.password` and workstation `secrets/htpasswd.password`.
4. Verify: `/webdav/` answers 401 for the old password and 403 for the new one
   (login accepted, listing not allowed).
5. Rollback: put the old `.htpasswd` line and both files back.

### Listmonk admin password (`listmonk.admin_password`)
1. Change it in the Listmonk admin UI (tunnel to port 42014).
2. Write `~/secrets/listmonk.admin_password` and the workstation copy.
3. Verify: the admin login works. The sync jobs use an API token, not this
   password.

### Web logins of Sonarr, Sonarr2, Radarr, Radarr2 and Prowlarr
Each app holds its own copy (Settings, General, Security). They still had the
old shared password on 2026-12-30. No script logs in with it; scripts use the
API keys.

### SABnzbd (`sabnzbd.key`, web password)
1. Rotate the API key in SABnzbd (Config, General); web password in
   Config, General, then in `sabnzbd.password`.
2. Write `~/secrets/sabnzbd.key` (box) and workstation copy.
3. Verify: `canaries/sab-stall.sh` and the SAB download clients in
   Sonarr/Radarr test green (each *arr stores its own copy of the key).
4. Rollback: old key back in SAB and the file.

### Usenet logins (`usenet.user` / `usenet.pass`)
Changed at the provider, then in SABnzbd Config, Servers. Files
`usenet.*` are only the install-time source; verify with a SABnzbd server
test.

### Plex token (`plex.token`)
Secret file: `~/secrets/plex.token` (mode 600, box) and workstation
`secrets/plex.token`. A box content scan of `~/secrets`, `~/.opt`,
`~/scripts` found the token value only in that one file: all consumers read
the file at run time, so nothing else needs the value pasted.
Box consumers (file names, grep for `plex.token`, 2026-12-09):
`scripts/bootstrap-discover.sh`; canaries `kometa-libraries.sh`,
`plex-intro-markers.sh`, `plex-playback.sh`, `plex-transcoder.sh`,
`plex-unmatched.sh`, `stream-cap-liveness.sh`; `configure/55-kometa-install.sh`,
`configure/59b-plex-welcome-library.py`; `maint/codec-audit.py`,
`functional-audit.py`, `lib/plexshare.py`, `qflix-anime-janitor.py`,
`qflix-entitlement.py`, `qflix-poster-janitor.py`, `qflix-reaper.py`,
`qflix-stats.py`; `mcp/plex.py`; `ops/listmonk-sync.py`; `plex/kill_stream.py`,
`plex/kill_stream.sh`, `plex/stream_stats.sh`; `smoke-test-plex.sh`.
Not scanned, check by hand: the rendered Kometa config and each app's own
settings under `~/.apps` (apps such as Kometa, Tautulli, Seerr and Bazarr may
keep their own Plex token); and the workstation `qflix-rea.ps1`.
1. Get the new token (plex.tv sign-out of all devices, or a fresh token).
2. Write `~/secrets/plex.token` (box) and workstation copy.
3. Update every app found holding its own copy (see the check-by-hand list).
4. Verify: `canaries/plex-playback.sh`, then `kometa-libraries.sh`.
5. Rollback: old token back in the files and apps (only works if plex.tv has
   not invalidated it; otherwise get another new token).

### Prowlarr indexer keys
Per indexer, at the indexer site; then in Prowlarr (Indexers, edit, API key).
Prowlarr pushes to the *arrs on its own. Survey 2026-12-09 (names only): live
Bangumi Moe, Knaben, LimeTorrents, MagnetDownload, NZBgeek, Nipponsei,
Nyaa.si, Shana Project, The Pirate Bay, TorrentsCSV, YTS, nekoBT,
subsplease; disabled (dead, remove rather than rotate) 0Magnet, BTdirectory,
EZTV, Tokyo Toshokan, Torrent Downloads, TorrentDownload, TorrentProject2,
Torrent[CORE], Uindex, kickasstorrents.ws. NZBgeek is the one with a
repo-tracked account key (`nzbgeek.key`, also in Sonarr); check the others in
Prowlarr for a per-indexer key or login.
1. Rotate at NZBgeek, write `~/secrets/nzbgeek.key`, update Prowlarr and Sonarr.
2. Verify: Prowlarr indexer Test green.
3. Rollback: old key back if the site still accepts it.
