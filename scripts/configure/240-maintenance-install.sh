#!/usr/bin/env bash
# Phase 240 — Manitoba maintenance system install. Idempotent.
#  - Deploys scripts/maint/ (Python codebase + manifest + systemd units) to seedbox
#  - Claims a loopback port for the Kuma webhook receiver (127.0.0.1 only)
#  - Migrates 4 version pins into versions.env (one-time, append-only)
#  - Installs the maint user-systemd units + heartbeat and maint cron entries
#  - Runs install-time smoke (webhook /health, manifest validate, timer scheduled,
#    synthetic Kuma POST round-trips)
#
# Pre-Phase-1-of-design: maintenance webhook is loopback-only. NO nginx fragment.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"
source "$HERE/../lib/ssh.sh"
source "$HERE/../lib/log.sh"
source "$HERE/../lib/secrets.sh"
source "$HERE/../lib/ports.sh"
source "$HERE/../lib/cron.sh"

# ── Step 1: pre-flight — required local secrets ─────────────────────────────
log_info "Phase 240: maintenance system install"

secret_exists uptimekuma.key   || die "missing secrets/uptimekuma.key (capture from Kuma UI per spec §8.3)"
secret_exists uptimekuma.port  || die "missing secrets/uptimekuma.port (Kuma's listen port)"
# notifiarr.key check removed 2026-05-20 — Notifiarr was decommissioned
# 2026-05-11 (see inventory.md §L). Tautulli Webhook agent + Discord
# webhook supersede the prior Notifiarr passthrough.
secret_exists discord-webhook.url || die "missing secrets/discord-webhook.url — pre/post-maint Discord pings depend on it"
secret_exists discord-operator.id || die "missing secrets/discord-operator.id — error/critical pings depend on it"
log_info "pre-flight: all required secrets present"

# ── Step 2: claim webhook port ──────────────────────────────────────────────
# app-ports over-reports free ports (allocated-but-unbound ports); lib/ports.py claim()
# filters it against secrets/*.port and the ports bound on the box (ss -tln).
claim_port maintenance.port
WEBHOOK_PORT=$(secret_read maintenance.port)
log_info "webhook port = $WEBHOOK_PORT (loopback only)"

# ── Step 3: migrate version pins into versions.env (append-only) ────────────
VERSIONS_FILE="$REPO_ROOT/versions.env"
[ -f "$VERSIONS_FILE" ] || die "versions.env not found at $VERSIONS_FILE"

migrate_pin() {
  local key="$1" value="$2"
  if grep -qE "^${key}=" "$VERSIONS_FILE"; then
    log_info "versions.env: $key already present, skipping"
  else
    printf '%s=%s\n' "$key" "$value" >> "$VERSIONS_FILE"
    log_info "versions.env: appended $key=$value"
  fi
}

if secret_exists kometa.version; then
  migrate_pin KOMETA_VERSION "$(secret_read kometa.version)"
fi
if secret_exists recyclarr.version; then
  migrate_pin RECYCLARR_VERSION "$(secret_read recyclarr.version)"
fi
if secret_exists python-plexapi.version; then
  migrate_pin PYTHON_PLEXAPI_VERSION "$(secret_read python-plexapi.version)"
fi
# tdarr version pinned per spec §4.3 (auth-gate ceiling at 2.17.01; see versions.env)
migrate_pin TDARR_VERSION "2.17.01"

# ── Step 4: deploy code + manifest to seedbox ──────────────────────────────
log_info "syncing code + manifest to ~/scripts/maint/ and ~/.opt/maint/"

# ~/.opt/maint/dash-asset-integrity/ is the dash-asset-integrity canary's own
# state dir: heal-latch.epoch (the 1-per-24h self-heal breaker), the durable
# per-day heal log, and events/YYYY-MM-DD.jsonl (one JSON object per heal
# attempt). Pre-created here for the same reason the reaper's dir is: the journal
# on this shared slot is permission-restricted and rotation-prone, so a
# self-owned logfile is the only reliable audit trail of an autonomous restart.
sshm 'mkdir -p ~/scripts/maint/lib ~/scripts/maint/systemd ~/scripts/ops ~/.opt/maint ~/.opt/maint/window-log ~/.opt/maint/dash-asset-integrity/events ~/.opt/heartbeat ~/.opt/_maint_stage ~/bin'

# QFLX-139: the page fixer's off switch. The FIRST deploy starts with it SET; the
# operator removes it after a test page. Made before any code lands below, because
# a page through the new notify.py would create the directory without it. A later
# deploy finds the directory and leaves the switch as it is.
sshm 'bash -s' <<'FIXEROFF'
set -euo pipefail
d="$HOME/.opt/maint/page-fixer"
if [ ! -d "$d" ]; then
  mkdir -p "$d.new"
  chmod 700 "$d.new"
  touch "$d.new/off"
  mv -T "$d.new" "$d"
  echo "[+] page fixer: first deploy, off switch SET ($d/off)"
fi
FIXEROFF

# Sync via tar to keep this single-roundtrip. --no-owner because the seedbox
# uses different uid/gid than the local workstation.
( cd "$REPO_ROOT" && tar -cf - \
    scripts/maint/manitoba-maint \
    scripts/maint/lib/manifest.py \
    scripts/maint/lib/kuma_auth.py \
    scripts/maint/lib/state.py \
    scripts/maint/lib/notify.py \
    scripts/maint/lib/paging.py \
    scripts/maint/lib/health.py \
    scripts/maint/lib/lifecycle.py \
    scripts/maint/lib/recovery.py \
    scripts/maint/lib/kuma.py \
    scripts/maint/lib/listmonk.py \
    scripts/maint/lib/window.py \
    scripts/maint/lib/cli.py \
    scripts/maint/lib/pusher.py \
    scripts/maint/lib/secrets.py \
    scripts/maint/lib/hostpolicy.py \
    scripts/maint/lib/hostpolicy_ultra.py \
    scripts/maint/lib/hostpolicy_generic.py \
    scripts/maint/lib/fleet.py \
    scripts/maint/lib/suppression.py \
    scripts/maint/lib/qbit.py \
    scripts/maint/lib/deep_check.py \
    scripts/maint/lib/ucc.py \
    scripts/maint/lib/ucc_incident.py \
    scripts/maint/lib/ucc_response.py \
    scripts/maint/lib/ucc_skip.py \
    scripts/maint/lib/entitlement.py \
    scripts/maint/lib/access_state.py \
    scripts/maint/lib/plexshare.py \
    scripts/maint/lib/seerrusers.py \
    scripts/maint/lib/members.py \
    scripts/maint/lib/mail_members.py \
    scripts/maint/lib/payer_oracle.py \
    scripts/maint/lib/oracle_state.py \
    scripts/maint/lib/regrab_ledger.py \
    scripts/maint/lib/ports.py \
    scripts/maint/lib/swapstate.py \
    scripts/maint/lib/runtime_parity.py \
    scripts/maint/lib/dormant_stop.py \
    scripts/maint/lib/deploy_parity.py \
    scripts/maint/lib/fix_jobs.py \
    scripts/maint/page-fixer.py \
    scripts/maint/fixer_tools.py \
    scripts/mcp/dispatch.py \
    scripts/mcp/arr_library_peek.py \
    scripts/mcp/arr_disk_usage.py \
    scripts/maint/systemd/manitoba-maint-page-fixer.service \
    scripts/maint/systemd/manitoba-maint-page-fixer.timer \
    scripts/maint/prune-app-backups.sh \
    scripts/maint/timer-utc-pin.sh \
    scripts/maint/qflix-collect.py \
    scripts/maint/qflix-entitlement.py \
    scripts/maint/systemd/manitoba-maint-entitlement.service \
    scripts/maint/systemd/manitoba-maint-entitlement.timer \
    scripts/maint/systemd/qflix-collect.service \
    scripts/maint/systemd/qflix-collect.timer \
    scripts/maint/systemd/manitoba-maint-webhook.service \
    scripts/maint/systemd/manitoba-maint-window.service \
    scripts/maint/systemd/manitoba-maint-window.timer \
    scripts/maint/systemd/manitoba-maint-window-watchdog.service \
    scripts/maint/systemd/manitoba-maint-window-watchdog.timer \
    scripts/maint/systemd/manitoba-maint-pusher.service \
    scripts/maint/systemd/manitoba-maint-canary-movie.service \
    scripts/maint/systemd/manitoba-maint-canary-movie.timer \
    scripts/maint/systemd/manitoba-maint-canary-anime.service \
    scripts/maint/systemd/manitoba-maint-canary-anime.timer \
    scripts/maint/systemd/manitoba-maint-canary-mobile-ux.service \
    scripts/maint/systemd/manitoba-maint-canary-mobile-ux.timer \
    scripts/maint/systemd/manitoba-maint-canary-vlogs-stall.service \
    scripts/maint/systemd/manitoba-maint-canary-vlogs-stall.timer \
    scripts/maint/systemd/manitoba-maint-canary-vlogs-time-integrity.service \
    scripts/maint/systemd/manitoba-maint-canary-vlogs-time-integrity.timer \
    scripts/maint/systemd/manitoba-maint-canary-qbit-stall.service \
    scripts/maint/systemd/manitoba-maint-canary-qbit-stall.timer \
    scripts/maint/systemd/manitoba-maint-canary-kometa-libraries.service \
    scripts/maint/systemd/manitoba-maint-canary-kometa-libraries.timer \
    scripts/maint/systemd/manitoba-maint-canary-stale-log-watchdog.service \
    scripts/maint/systemd/manitoba-maint-canary-stale-log-watchdog.timer \
    scripts/maint/systemd/manitoba-maint-canary-kometa-deploy-drift.service \
    scripts/maint/systemd/manitoba-maint-canary-kometa-deploy-drift.timer \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-indexer-health.service \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-indexer-health.timer \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-app-sync.service \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-app-sync.timer \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-proxy-link-fatal.service \
    scripts/maint/systemd/manitoba-maint-canary-prowlarr-proxy-link-fatal.timer \
    scripts/maint/systemd/manitoba-maint-canary-plex-decision-stable-file.service \
    scripts/maint/systemd/manitoba-maint-canary-plex-decision-stable-file.timer \
    scripts/maint/systemd/manitoba-maint-canary-plex-unmatched.service \
    scripts/maint/systemd/manitoba-maint-canary-plex-unmatched.timer \
    scripts/maint/systemd/manitoba-maint-canary-plex-intro-markers.service \
    scripts/maint/systemd/manitoba-maint-canary-plex-intro-markers.timer \
    scripts/maint/systemd/manitoba-maint-canary-rea-liveness.service \
    scripts/maint/systemd/manitoba-maint-canary-rea-liveness.timer \
    scripts/maint/systemd/manitoba-maint-canary-hardlink-integrity.service \
    scripts/maint/systemd/manitoba-maint-canary-hardlink-integrity.timer \
    scripts/maint/systemd/manitoba-maint-canary-plex-transcoder.service \
    scripts/maint/systemd/manitoba-maint-canary-plex-transcoder.timer \
    scripts/maint/systemd/manitoba-maint-canary-plex-playback.service \
    scripts/maint/systemd/manitoba-maint-canary-plex-playback.timer \
    scripts/maint/systemd/manitoba-maint-canary-library-container-sanity.service \
    scripts/maint/systemd/manitoba-maint-canary-library-container-sanity.timer \
    scripts/maint/systemd/manitoba-maint-canary-quota.service \
    scripts/maint/systemd/manitoba-maint-canary-quota.timer \
    scripts/maint/systemd/manitoba-maint-canary-tautulli-plex-link.service \
    scripts/maint/systemd/manitoba-maint-canary-tautulli-plex-link.timer \
    scripts/maint/systemd/manitoba-maint-canary-newsletter-digest.service \
    scripts/maint/systemd/manitoba-maint-canary-newsletter-digest.timer \
    scripts/maint/systemd/manitoba-maint-cp-upgrade.service \
    scripts/maint/systemd/manitoba-maint-arr-audit.service \
    scripts/maint/systemd/manitoba-maint-arr-audit.timer \
    scripts/maint/systemd/manitoba-maint-ucc-detect.service \
    scripts/maint/systemd/manitoba-maint-ucc-detect.timer \
    scripts/maint/systemd/manitoba-maint-backup-prune.service \
    scripts/maint/systemd/manitoba-maint-backup-prune.timer \
    scripts/maint/systemd/manitoba-maint-anime-janitor.service \
    scripts/maint/systemd/manitoba-maint-anime-janitor.timer \
    scripts/maint/systemd/manitoba-maint-audio-disposition.service \
    scripts/maint/systemd/manitoba-maint-audio-disposition.timer \
    scripts/maint/systemd/manitoba-maint-reaper.service \
    scripts/maint/systemd/manitoba-maint-reaper.timer \
    scripts/maint/systemd/manitoba-maint-unknown-codec-stream.service \
    scripts/maint/systemd/manitoba-maint-unknown-codec-stream.timer \
    scripts/maint/qflix-anime-janitor.py \
    scripts/maint/qflix-anime-janitor.exclude \
    scripts/maint/qflix-reaper.py \
    scripts/maint/qflix-reaper.exclude \
    scripts/maint/qflix-permanent.py \
    scripts/maint/audio-disposition-janitor.py \
    scripts/maint/unknown-codec-stream-janitor.py \
    scripts/maint/arr-housekeeping.py \
    scripts/maint/functional-audit.py \
    scripts/maint/bootstrap-kuma-monitors.py \
    scripts/maint/audit-kuma-state.py \
    scripts/maint/qflix-torrent-janitor.py \
    scripts/maint/qflix-torrent-janitor.exclude \
    scripts/maint/systemd/manitoba-maint-audit.service \
    scripts/maint/systemd/manitoba-maint-audit.timer \
    scripts/maint/qflix-audit-live.py \
    scripts/maint/qflix-vlogs-ingest.py \
    scripts/mcp/logs.py \
    scripts/mcp/log_privacy.py \
    scripts/mcp/collect.py \
    scripts/mcp/missing.py \
    scripts/mcp/unstick.py \
    scripts/mcp/app_status.py \
    scripts/mcp/lib/arr_client.py \
    scripts/mcp/lib/maint_state.py \
    scripts/mcp/lib/qbit_client.py \
    scripts/mcp/lib/sab_client.py \
    scripts/ops/listmonk-sync.py \
    scripts/maint/systemd/manitoba-maint-audit-live.service \
    scripts/maint/systemd/manitoba-maint-audit-live.timer \
    scripts/maint/systemd/manitoba-maint-torrent-janitor.service \
    scripts/maint/systemd/manitoba-maint-torrent-janitor.timer \
    scripts/maint/qflix-poster-janitor.py \
    scripts/maint/systemd/manitoba-maint-poster-janitor.service \
    scripts/maint/systemd/manitoba-maint-poster-janitor.timer \
    scripts/maint/systemd/manitoba-maint-canary-thread-ceiling.service \
    scripts/maint/systemd/manitoba-maint-canary-thread-ceiling.timer \
    scripts/maint/systemd/manitoba-maint-canary-sab-stall.service \
    scripts/maint/systemd/manitoba-maint-canary-sab-stall.timer \
    scripts/maint/systemd/manitoba-maint-canary-bazarr-ingest.service \
    scripts/maint/systemd/manitoba-maint-canary-bazarr-ingest.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-throttle-integrity.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-throttle-integrity.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-loopback-bind.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-loopback-bind.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-transcode-error.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-transcode-error.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-transcode-stall.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-transcode-stall.timer \
    scripts/maint/systemd/manitoba-maint-canary-arr-plex-parity.service \
    scripts/maint/systemd/manitoba-maint-canary-arr-plex-parity.timer \
    scripts/maint/systemd/manitoba-maint-canary-seerr-arr-parity.service \
    scripts/maint/systemd/manitoba-maint-canary-seerr-arr-parity.timer \
    scripts/maint/systemd/manitoba-maint-canary-seerr-commit-tag.service \
    scripts/maint/systemd/manitoba-maint-canary-seerr-commit-tag.timer \
    scripts/maint/systemd/manitoba-maint-canary-kuma-push-stall.service \
    scripts/maint/systemd/manitoba-maint-canary-kuma-push-stall.timer \
    scripts/maint/systemd/manitoba-maint-canary-stream-cap-liveness.service \
    scripts/maint/systemd/manitoba-maint-canary-stream-cap-liveness.timer \
    scripts/maint/systemd/manitoba-maint-canary-cron-liveness.service \
    scripts/maint/systemd/manitoba-maint-canary-cron-liveness.timer \
    scripts/maint/systemd/manitoba-maint-canary-entitlement-service.service \
    scripts/maint/systemd/manitoba-maint-canary-entitlement-service.timer \
    scripts/maint/systemd/manitoba-maint-canary-unstick-rate.service \
    scripts/maint/systemd/manitoba-maint-canary-unstick-rate.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-scanner.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-scanner.timer \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-healthcheck.service \
    scripts/maint/systemd/manitoba-maint-canary-tdarr-healthcheck.timer \
    scripts/maint/systemd/manitoba-maint-canary-ucc-gate-stuck.service \
    scripts/maint/systemd/manitoba-maint-canary-ucc-gate-stuck.timer \
    scripts/maint/systemd/manitoba-maint-canary-dash-asset-integrity.service \
    scripts/maint/systemd/manitoba-maint-canary-dash-asset-integrity.timer \
    scripts/canaries/timer-liveness.sh \
    scripts/canaries/deploy-drift.sh \
    scripts/maint/systemd/manitoba-maint-canary-timer-liveness.service \
    scripts/maint/systemd/manitoba-maint-canary-timer-liveness.timer \
    scripts/maint/systemd/manitoba-maint-canary-deploy-drift.service \
    scripts/maint/systemd/manitoba-maint-canary-deploy-drift.timer \
    scripts/maint/systemd/manitoba-maint-boot-listeners.service \
    scripts/maint/arr-audit.py \
    scripts/maint/arr-audit-run.sh \
    scripts/maint/app-upgrade-all.sh \
    scripts/ops/heartbeat-maint-webhook.sh \
    scripts/ops/boot-listeners-snapshot.sh \
    scripts/ops/qflix-listen-set.sh \
    scripts/ops/ucc-uninstall.sh \
    scripts/lib/ssh.sh \
    scripts/lib/appctl \
    scripts/lib/native.sh \
    scripts/canaries/anime.sh \
    scripts/canaries/kometa-deploy-drift.sh \
    scripts/canaries/kometa-libraries.sh \
    scripts/canaries/mobile-ux.sh \
    scripts/canaries/movie.sh \
    scripts/canaries/qbit-stall.sh \
    scripts/canaries/stale-log-watchdog.sh \
    scripts/canaries/vlogs-stall.sh \
    scripts/canaries/vlogs-time-integrity.sh \
    scripts/canaries/prowlarr-indexer-health.sh \
    scripts/canaries/hardlink-integrity.sh \
    scripts/canaries/plex-transcoder.sh \
    scripts/canaries/plex-playback.sh \
    scripts/canaries/library-container-sanity.sh \
    scripts/canaries/quota.sh \
    scripts/canaries/tautulli-plex-link.sh \
    scripts/canaries/newsletter-digest-stale.sh \
    scripts/canaries/thread-ceiling.sh \
    scripts/canaries/sab-stall.sh \
    scripts/canaries/bazarr-ingest.sh \
    scripts/canaries/tdarr-throttle-integrity.sh \
    scripts/canaries/tdarr-loopback-bind.sh \
    scripts/canaries/tdarr-transcode-error.sh \
    scripts/canaries/tdarr-transcode-stall.sh \
    scripts/canaries/arr-plex-parity.sh \
    scripts/canaries/seerr-arr-parity.sh \
    scripts/canaries/seerr-commit-tag.sh \
    scripts/canaries/kuma-push-stall.sh \
    scripts/canaries/stream-cap-liveness.sh \
    scripts/canaries/cron-liveness.sh \
    scripts/canaries/entitlement-service.sh \
    scripts/canaries/unstick-rate.sh \
    scripts/canaries/tdarr-scanner.sh \
    scripts/canaries/tdarr-healthcheck.sh \
    scripts/canaries/ucc-gate-stuck.sh \
    scripts/canaries/dash-asset-integrity.sh \
    scripts/canaries/prowlarr-app-sync.sh \
    scripts/canaries/prowlarr-proxy-link-fatal.sh \
    scripts/canaries/plex-decision-stable-file.sh \
    scripts/canaries/plex-unmatched.sh \
    scripts/canaries/plex-intro-markers.sh \
    scripts/canaries/rea-liveness.sh \
    scripts/configure/304-native-radarr2-install.sh \
    scripts/maint/native_sanitize.py \
    scripts/configure/55-kometa-install.sh \
    scripts/configure/59b-plex-welcome-library.py \
    scripts/configure/50a-tdarr-server-loopback.py \
    scripts/configure/240-maintenance-install.sh \
    scripts/configure/300-native-unpackerr-install.sh \
    scripts/configure/305-native-sonarr2-install.sh \
    scripts/configure/306-native-radarr-install.sh \
    scripts/configure/302-native-bazarr-install.sh \
    scripts/configure/308-native-sabnzbd-install.sh \
    scripts/lib/qflix-tcpfwd.py \
    scripts/configure/303-native-prowlarr-install.sh \
    scripts/configure/307-native-sonarr-install.sh \
    scripts/configure/309-native-tautulli-install.sh \
    scripts/maint/native_sanitize.py \
    scripts/configure/312-native-postgres-install.sh \
    scripts/maint/pg_native.py \
    scripts/configure/310-native-qbittorrent-install.sh \
    scripts/configure/311-native-seerr-install.sh \
    scripts/data/seerr-listen.cjs \
    scripts/data/seerr-sqlite-sync.cjs \
    manifest/apps.yaml \
    manifest/jobs.yaml \
    manifest/rea-noise-classes.yaml \
    scripts/smoke-test.sh \
    scripts/smoke-test-plex.sh \
    scripts/bootstrap-discover.sh \
    scripts/qflix-top.sh \
    scripts/qflix-top-pub.sh \
) | sshm 'tar -xf - -C ~/.opt/_maint_stage'

# Move staged files into the right places (idempotent — overwrites).
sshm 'bash -s' <<'STAGE'
set -euo pipefail
STG=~/.opt/_maint_stage
mkdir -p "$STG"
# Re-run protection: re-extract here if a previous run partially failed.
# (The tar above already extracted into the staging dir.)
cp -f "$STG"/scripts/maint/manitoba-maint        ~/scripts/maint/manitoba-maint
chmod +x ~/scripts/maint/manitoba-maint
cp -f "$STG"/scripts/maint/app-upgrade-all.sh ~/scripts/maint/app-upgrade-all.sh
chmod +x ~/scripts/maint/app-upgrade-all.sh
# QFLX-37 retired the postgres upgrade child (it passed the listmonk DB
# password in argv, F-23; postgres runs native now). Remove a deployed copy so
# nothing can call it and deploy-drift does not see a stray script.
rm -f ~/scripts/maint/ucc-postgres-upgrade.sh
cp -f "$STG"/scripts/maint/arr-audit.py       ~/scripts/maint/arr-audit.py
chmod +x ~/scripts/maint/arr-audit.py
cp -f "$STG"/scripts/maint/arr-audit-run.sh   ~/scripts/maint/arr-audit-run.sh
chmod +x ~/scripts/maint/arr-audit-run.sh
# QFLX-26: FlareSolverr RETIRED 2026-10-11. Remove every deployed copy of its
# scripts (canary, unsuppress watcher, native installer, the old UCC-era
# install/configure scripts and their QFLX-23 .bak copies) so nothing can run
# them and deploy-drift does not see deployed files with no source in git.
# Idempotent: rm -f on an already-clean box is a no-op. The staging dir is
# persistent across deploys (tar only adds), and the `cp -rf .../systemd`
# below copies the WHOLE staged unit dir, so the stale staged copies go too or
# they would be re-deployed on every run.
rm -f "$STG"/scripts/maint/systemd/*flaresolverr* \
      "$STG"/scripts/maint/flaresolverr-* \
      "$STG"/scripts/configure/*flaresolverr* \
      "$STG"/scripts/install/*flaresolverr*
rm -f ~/scripts/maint/flaresolverr-canary.py \
      ~/scripts/maint/__pycache__/flaresolverr-canary.*.pyc \
      ~/scripts/maint/flaresolverr-unsuppress-watch.sh \
      ~/scripts/configure/301-native-flaresolverr-install.sh \
      ~/scripts/configure/03-prowlarr-flaresolverr.sh \
      ~/scripts/configure/03-prowlarr-flaresolverr.sh.bak-qflx23 \
      ~/scripts/install/02-flaresolverr.sh \
      ~/scripts/install/02-flaresolverr.sh.bak-qflx23 \
      ~/scripts/maint/systemd/manitoba-maint-flaresolverr-canary.service \
      ~/scripts/maint/systemd/manitoba-maint-flaresolverr-canary.timer \
      ~/scripts/maint/systemd/manitoba-maint-flaresolverr-unsuppress.service \
      ~/scripts/maint/systemd/manitoba-maint-flaresolverr-unsuppress.timer \
      ~/scripts/maint/systemd/qflix-flaresolverr.service
cp -f "$STG"/scripts/maint/prune-app-backups.sh ~/scripts/maint/prune-app-backups.sh
chmod +x ~/scripts/maint/prune-app-backups.sh
# QFlix hourly collector — migrated off the workstation 2026-07-09 so the
# "QFlix Collect" Kuma dead-man + autonomous unstick loop no longer depend on
# the operator PC being on (was a customer-visible false red on the status page).
cp -f "$STG"/scripts/maint/qflix-collect.py ~/scripts/maint/qflix-collect.py
chmod +x ~/scripts/maint/qflix-collect.py
# QFlix torrent janitor — purge completed *arr-untracked seeding leftovers
# (added 2026-07-27). Ships DRY-RUN; armed via an on-box drop-in like the reaper.
cp -f "$STG"/scripts/maint/qflix-torrent-janitor.py ~/scripts/maint/qflix-torrent-janitor.py
chmod +x ~/scripts/maint/qflix-torrent-janitor.py
# QFlix poster janitor — repoints Plex off release-group artwork (added
# 2026-08-24). Staged AND copied AND unit-loaded AND enabled below: the whole
# reason this exists is that its predecessor (scripts/plex/fix-release-posters.py,
# now deleted) had none of those four and therefore never ran. Ships DRY-RUN;
# armed via an on-box drop-in like the reaper.
cp -f "$STG"/scripts/maint/qflix-poster-janitor.py ~/scripts/maint/qflix-poster-janitor.py
chmod +x ~/scripts/maint/qflix-poster-janitor.py
# Entitlement gate. Ships REPORT-ONLY: the unit passes no --execute, and arming
# additionally requires `armed: true` in secrets/members.yaml. Two switches,
# because either one alone is something a deploy or a hand-edit could flip
# without meaning to — the same ritual as the reaper and the torrent janitor.
cp -f "$STG"/scripts/maint/qflix-entitlement.py ~/scripts/maint/qflix-entitlement.py
chmod +x ~/scripts/maint/qflix-entitlement.py

# COUNCIL FINDING: the box was running DIFFERENT code from the repo for
# these. qflix-anime-janitor.py was staged into $STG and never copied out;
# qflix-reaper.py (which DELETES media), audio-disposition-janitor.py and
# functional-audit.py were not staged at all. "What is running" silently
# diverged from "what is in git" -- the exact gap the live auditor exists to
# catch, and it caught it. The installer is now the single deploy path.
cp -f "$STG"/scripts/maint/qflix-anime-janitor.py ~/scripts/maint/qflix-anime-janitor.py
chmod +x ~/scripts/maint/qflix-anime-janitor.py
cp -f "$STG"/scripts/maint/qflix-anime-janitor.exclude ~/scripts/maint/qflix-anime-janitor.exclude 2>/dev/null || true
cp -f "$STG"/scripts/maint/qflix-reaper.py ~/scripts/maint/qflix-reaper.py
chmod +x ~/scripts/maint/qflix-reaper.py
cp -f "$STG"/scripts/maint/qflix-reaper.exclude ~/scripts/maint/qflix-reaper.exclude 2>/dev/null || true
# qflix-permanent.py: the operator tool behind the reaper's `permanent` tag
# (P-3 --auto/--set/--prune-ended). Read-only by default; it was on master but
# never staged, so the box had no way to run it (found 2026-09-14).
cp -f "$STG"/scripts/maint/qflix-permanent.py ~/scripts/maint/qflix-permanent.py
chmod +x ~/scripts/maint/qflix-permanent.py
cp -f "$STG"/scripts/maint/audio-disposition-janitor.py ~/scripts/maint/audio-disposition-janitor.py
chmod +x ~/scripts/maint/audio-disposition-janitor.py
# Second time this exact hole was found (2026-08-23). The unknown-codec janitor
# runs nightly from its own timer and was never staged here, so the box kept
# executing whatever copy happened to land in ~/scripts by hand -- and it
# REWRITES media files. A janitor that edits the library must not be the one
# script the single deploy path forgets.
cp -f "$STG"/scripts/maint/unknown-codec-stream-janitor.py ~/scripts/maint/unknown-codec-stream-janitor.py
chmod +x ~/scripts/maint/unknown-codec-stream-janitor.py
# Swept 2026-08-24 after the unknown-codec hole: cross-referenced every SCHEDULED
# script (25 systemd ExecStart targets + crontab entries) against every installer
# in the repo. These two were the only other unstaged ones, and both are
# load-bearing -- arr-housekeeping.py --unstick runs HOURLY from cron and is the
# autonomous stuck-download repair; flaresolverr-unsuppress-watch.sh was a systemd
# unit (retired with FlareSolverr 2026-10-11). Both happened to be at parity,
# so nothing was broken -- but a fix pushed to git would never have reached the
# box, and deploy-drift would only have told
# us AFTER the fix was already failing to apply.
cp -f "$STG"/scripts/maint/arr-housekeeping.py ~/scripts/maint/arr-housekeeping.py
chmod +x ~/scripts/maint/arr-housekeeping.py
cp -f "$STG"/scripts/maint/functional-audit.py ~/scripts/maint/functional-audit.py
chmod +x ~/scripts/maint/functional-audit.py
# Kept in sync rather than left stale: it CREATES Kuma monitors, and a
# day-old copy on the box is more dangerous than a current one. No timer
# runs it; it is operator-invoked.
cp -f "$STG"/scripts/maint/bootstrap-kuma-monitors.py ~/scripts/maint/bootstrap-kuma-monitors.py
chmod +x ~/scripts/maint/bootstrap-kuma-monitors.py
# audit-kuma-state.py shares lib/kuma_auth.py with it. A hand copy went stale
# the moment QFLX-126 changed the login order (deploy-drift flagged it).
cp -f "$STG"/scripts/maint/audit-kuma-state.py ~/scripts/maint/audit-kuma-state.py
chmod +x ~/scripts/maint/audit-kuma-state.py

# The LIVE half of the audit regime runs ON the box against the deployed tree
# (it reads staged units, kuma.db, secrets and quota), so unlike qflix-audit.py
# -- which needs a git checkout and runs from ~/.opt/qflix-src -- it IS copied.
cp -f "$STG"/scripts/maint/qflix-audit-live.py ~/scripts/maint/qflix-audit-live.py
chmod +x ~/scripts/maint/qflix-audit-live.py

# QFLX-50: the vlogs ingester and the scripts/mcp/logs.py it imports are code
# only. Ship them on every routine deploy (a 240 run used to leave both stale
# and deploy-drift red) WITHOUT touching victorialogs.service -- unit changes
# and restarts stay in 80-vlogs-install.sh. The ingester is a oneshot timer, so
# the next tick picks the new code up.
mkdir -p ~/scripts/mcp
cp -f "$STG"/scripts/maint/qflix-vlogs-ingest.py ~/scripts/maint/qflix-vlogs-ingest.py
chmod +x ~/scripts/maint/qflix-vlogs-ingest.py
# QFLX-137: logs.py imports log_privacy.py, so it goes first.
cp -f "$STG"/scripts/mcp/log_privacy.py ~/scripts/mcp/log_privacy.py
cp -f "$STG"/scripts/mcp/logs.py ~/scripts/mcp/logs.py
# QFLX-63: the rest of the mcp code the maint jobs above depend on. The reaper,
# torrent and anime janitors import lib.arr_client / lib.qbit_client from
# ~/scripts/mcp/lib (merged `lib` namespace with scripts/maint/lib), and
# qflix-collect.py + arr-housekeeping.py exec ~/scripts/mcp/{collect,logs,
# unstick,missing}.py. Only 70-mcp-install.sh shipped them, and it is not a
# routine deploy, so a fix to arr_client never reached the box via 240.
# chmod 755: git holds them 100755 but a Windows checkout tars them 644, and
# deploy-drift flags the mode (deploy-mode-drift, 2026-08-23).
mkdir -p ~/scripts/mcp/lib
cp -f "$STG"/scripts/mcp/collect.py ~/scripts/mcp/collect.py
cp -f "$STG"/scripts/mcp/missing.py ~/scripts/mcp/missing.py
cp -f "$STG"/scripts/mcp/unstick.py ~/scripts/mcp/unstick.py
# QFLX-126: app_status.py used to reach the box only through
# 74-heartbeat-status-install.sh, so a fix to it (the per-member top5 section
# going opt-in) never rode a normal deploy. The legacy Heartbeat key's forced
# command runs whatever copy is here.
cp -f "$STG"/scripts/mcp/app_status.py ~/scripts/mcp/app_status.py
cp -f "$STG"/scripts/mcp/lib/arr_client.py ~/scripts/mcp/lib/arr_client.py
cp -f "$STG"/scripts/mcp/lib/maint_state.py ~/scripts/mcp/lib/maint_state.py
cp -f "$STG"/scripts/mcp/lib/qbit_client.py ~/scripts/mcp/lib/qbit_client.py
cp -f "$STG"/scripts/mcp/lib/sab_client.py ~/scripts/mcp/lib/sab_client.py
chmod 755 ~/scripts/mcp/logs.py ~/scripts/mcp/collect.py ~/scripts/mcp/missing.py \
          ~/scripts/mcp/unstick.py ~/scripts/mcp/app_status.py \
          ~/scripts/mcp/lib/arr_client.py \
          ~/scripts/mcp/lib/maint_state.py ~/scripts/mcp/lib/qbit_client.py \
          ~/scripts/mcp/lib/sab_client.py ~/scripts/mcp/log_privacy.py
# QFLX-139: the page fixer. Both programs must be executable and real files:
# Claude Code runs page-fixer.py as its shell, and its allow rule names
# fixer_tools.py by this path. fixer_tools.py loads mcp/dispatch.py for most of
# its actions (only provision-admin-key.sh shipped that one before). No API key
# and no claude binary are needed here: 350-claude-fixer-install.sh brings those.
cp -f "$STG"/scripts/maint/page-fixer.py ~/scripts/maint/page-fixer.py
cp -f "$STG"/scripts/maint/fixer_tools.py ~/scripts/maint/fixer_tools.py
cp -f "$STG"/scripts/mcp/dispatch.py ~/scripts/mcp/dispatch.py
cp -f "$STG"/scripts/mcp/arr_library_peek.py ~/scripts/mcp/arr_library_peek.py
cp -f "$STG"/scripts/mcp/arr_disk_usage.py ~/scripts/mcp/arr_disk_usage.py
chmod 755 ~/scripts/maint/page-fixer.py ~/scripts/maint/fixer_tools.py ~/scripts/mcp/dispatch.py \
          ~/scripts/mcp/arr_library_peek.py ~/scripts/mcp/arr_disk_usage.py
# QFLX-63: nightly Plex/Seerr -> Listmonk subscriber reconcile, run from cron
# (Step 8b writes the line). Shipped here, not by 43-listmonk-install.sh: 43
# rewrites config.toml and restarts listmonk, so it is not something a routine
# deploy re-runs, and a script only it shipped would never get its fixes.
cp -f "$STG"/scripts/ops/listmonk-sync.py ~/scripts/ops/listmonk-sync.py
chmod +x ~/scripts/ops/listmonk-sync.py

# Convergent Audit Regime (landed on master 2026-07-30). Its units sat in the
# repo with ZERO installer wiring, so the audit would have shipped as a guard
# that is committed but never scheduled -- the exact C-01/C-10 class it exists
# to enumerate.
#
# It is NOT copied into ~/scripts/maint: the audit needs a real git checkout
# (its boundary is `git ls-files`) and a manifest/ dir above the script, and
# the deployed layout has neither. It runs out of ~/.opt/qflix-src instead --
# the same shallow checkout qflix-stats.py maintains. Ensure it exists here so
# the timer never fires against a missing directory.
if [ ! -d "$HOME/.opt/qflix-src/.git" ]; then
  git clone --depth 1 https://github.com/Quadstronaut/QFlix.git "$HOME/.opt/qflix-src" >/dev/null 2>&1 \
    && echo "[+] cloned ~/.opt/qflix-src for the audit regime" \
    || echo "[!] could not clone ~/.opt/qflix-src - audit timer will fail until it exists"
else
  echo "[+] ~/.opt/qflix-src present for the audit regime"
fi
cp -f "$STG"/scripts/maint/qflix-torrent-janitor.exclude ~/scripts/maint/qflix-torrent-janitor.exclude
# Remove the retired Playwright clicker if a prior install put it in place.
rm -f ~/scripts/maint/cp_upgrade_clicker.py
# Remove maint/lib/__init__.py if a prior install put it in place. The 2026-
# 05-12 namespace-package fix (commit 1242706) requires it absent so the
# `lib.X` import root can simultaneously resolve scripts/maint/lib AND
# scripts/mcp/lib. A re-introduction on 2026-05-20 (A6 install repair) broke
# `from lib.qbit_client import` in collect.py — undo on every install so
# stale boxes self-heal.
rm -f ~/scripts/maint/lib/__init__.py
cp -rf  "$STG"/scripts/maint/lib                  ~/scripts/maint/
cp -rf  "$STG"/scripts/maint/systemd              ~/scripts/maint/
cp -f   "$STG"/scripts/ops/heartbeat-maint-webhook.sh ~/scripts/ops/
chmod +x ~/scripts/ops/heartbeat-maint-webhook.sh
cp -f   "$STG"/scripts/ops/boot-listeners-snapshot.sh ~/scripts/ops/
chmod +x ~/scripts/ops/boot-listeners-snapshot.sh
# QFLX-20: records an app listen set before a UCC->native swap (record only).
cp -f   "$STG"/scripts/ops/qflix-listen-set.sh ~/scripts/ops/
chmod +x ~/scripts/ops/qflix-listen-set.sh
# QFLX-60: dormant-UCC uninstaller (dry-run by default; operator-run only).
cp -f   "$STG"/scripts/ops/ucc-uninstall.sh ~/scripts/ops/
chmod +x ~/scripts/ops/ucc-uninstall.sh
mkdir -p ~/scripts/lib ~/scripts/canaries ~/scripts/configure
cp -f   "$STG"/scripts/lib/ssh.sh                ~/scripts/lib/ssh.sh
# ~/bin/appctl (QFLX-18): the one lifecycle shim. Callers use the ABSOLUTE
# path (systemd --user PATH has no ~/bin). Staged + renamed so a caller that
# is mid-read of the old script never sees a half-written file.
cp -f "$STG"/scripts/lib/appctl ~/bin/appctl.new
chmod +x ~/bin/appctl.new
mv -f ~/bin/appctl.new ~/bin/appctl
cp -f   "$STG"/scripts/canaries/*.sh             ~/scripts/canaries/
chmod +x ~/scripts/canaries/*.sh
# kometa-deploy-drift canary reads this install script's heredoc to know
# what library names should be deployed — needs the file resident.
cp -f   "$STG"/scripts/configure/55-kometa-install.sh ~/scripts/configure/55-kometa-install.sh
# 59b creates the Welcome/Test floor sections and is run ON THE BOX inside the
# plexapi venv (its docstring + the entitlement runbook). A box-run script is
# shipped, not hand-copied, or deploy-drift reads it as deploy-unshipped (QFLX-52).
cp -f   "$STG"/scripts/configure/59b-plex-welcome-library.py ~/scripts/configure/59b-plex-welcome-library.py
# QFLX-96: the tdarr-server zip_swap post step (manifest/apps.yaml) runs this
# ON THE BOX after every unzip. Without it resident, a lifecycle upgrade or
# rollback restores the vendor files and restarts Tdarr onto the wildcard.
cp -f   "$STG"/scripts/configure/50a-tdarr-server-loopback.py ~/scripts/configure/50a-tdarr-server-loopback.py
# THIS SCRIPT, copied to the box on purpose. It is workstation-side and nothing
# on the box ever runs it -- but a copy has been resident under ~/scripts since
# some past manual scp, and deploy-drift.sh walks EVERY *.sh under ~/scripts and
# compares it to origin/master. So the installer was the one deployed file that
# could never be brought into agreement by running the installer: editing it
# guaranteed a red on the very next deploy-drift tick, clearable only by a hand
# scp. Caught 2026-09-12 immediately after this canary pair shipped
# (`1-of-242-deployed-files-differ`). Staging it closes the loop; the honest
# alternative was deleting the box copy, and adding a file is the reversible one.
cp -f   "$STG"/scripts/configure/240-maintenance-install.sh ~/scripts/configure/240-maintenance-install.sh
chmod +x ~/scripts/configure/240-maintenance-install.sh
# QFLX-72: the same trap, five times over. Every top-level ~/scripts/*.sh was
# resident from a past manual scp with no installer, so any edit to one (QFLX-71
# touched smoke-test.sh) turned deploy-drift red until a hand copy. Ship them
# all; tests/unit/test_toplevel_scripts_shipped.py fails if a new top-level
# script lands in git without being listed here AND in the tar above.
for f in smoke-test.sh smoke-test-plex.sh bootstrap-discover.sh qflix-top.sh qflix-top-pub.sh; do
  cp -f "$STG/scripts/$f" ~/scripts/"$f"
  chmod +x ~/scripts/"$f"
done
# QFLX-25 (UCC divorce A1): the native installers RUN ON THE BOX (they drive
# systemctl --user, appctl and /proc locally), so each one ships with the
# native.sh lib it sources. Deploying them does nothing by itself: every
# installer is inert without --execute.
cp -f   "$STG"/scripts/lib/native.sh ~/scripts/lib/native.sh
cp -f   "$STG"/scripts/configure/300-native-unpackerr-install.sh ~/scripts/configure/300-native-unpackerr-install.sh
chmod +x ~/scripts/configure/300-native-unpackerr-install.sh
# QFLX-30 (A6 sonarr2): the proof sanitizes its VACUUM INTO copy with
# native_sanitize.py, so it is deployed beside the installer (~/scripts/maint).
cp -f   "$STG"/scripts/maint/native_sanitize.py ~/scripts/maint/native_sanitize.py
cp -f   "$STG"/scripts/configure/305-native-sonarr2-install.sh ~/scripts/configure/305-native-sonarr2-install.sh
chmod +x ~/scripts/configure/305-native-sonarr2-install.sh
# QFLX-31 (A7 radarr): same shape; native_sanitize.py is already deployed above.
cp -f   "$STG"/scripts/configure/306-native-radarr-install.sh ~/scripts/configure/306-native-radarr-install.sh
chmod +x ~/scripts/configure/306-native-radarr-install.sh
# QFLX-27 (A3 bazarr): same shape, plus native_sanitize.py (the proof copy is
# sanitized with it, spec 5.9 step 2.2). Inert without --execute.
cp -f   "$STG"/scripts/configure/302-native-bazarr-install.sh ~/scripts/configure/302-native-bazarr-install.sh
chmod +x ~/scripts/configure/302-native-bazarr-install.sh
cp -f   "$STG"/scripts/maint/native_sanitize.py ~/scripts/maint/native_sanitize.py
chmod +x ~/scripts/maint/native_sanitize.py
# QFLX-33: the sabnzbd installer also needs the loopback forwarder (copied into
# bin/<ver>/ at install; SAB binds one host) (native_sanitize.py: see QFLX-27 above).
cp -f   "$STG"/scripts/configure/308-native-sabnzbd-install.sh ~/scripts/configure/308-native-sabnzbd-install.sh
chmod +x ~/scripts/configure/308-native-sabnzbd-install.sh
cp -f   "$STG"/scripts/lib/qflix-tcpfwd.py ~/scripts/lib/qflix-tcpfwd.py
# QFLX-28 (A4 prowlarr): same shape; reuses native_sanitize.py deployed above.
cp -f   "$STG"/scripts/configure/303-native-prowlarr-install.sh ~/scripts/configure/303-native-prowlarr-install.sh
chmod +x ~/scripts/configure/303-native-prowlarr-install.sh
# QFLX-37 (A13 postgres): the dump/restore installer + its tested helpers
# (listmonk config, pgpass, listen set, counts, sanitizer SQL). Inert without
# --execute.
cp -f   "$STG"/scripts/configure/312-native-postgres-install.sh ~/scripts/configure/312-native-postgres-install.sh
chmod +x ~/scripts/configure/312-native-postgres-install.sh
cp -f   "$STG"/scripts/maint/pg_native.py ~/scripts/maint/pg_native.py
chmod +x ~/scripts/maint/pg_native.py
# QFLX-32 (A8 sonarr): same shape; reuses native_sanitize.py deployed above.
cp -f   "$STG"/scripts/configure/307-native-sonarr-install.sh ~/scripts/configure/307-native-sonarr-install.sh
chmod +x ~/scripts/configure/307-native-sonarr-install.sh
cp -f   "$STG"/scripts/configure/309-native-tautulli-install.sh ~/scripts/configure/309-native-tautulli-install.sh
chmod +x ~/scripts/configure/309-native-tautulli-install.sh
cp -f   "$STG"/scripts/configure/310-native-qbittorrent-install.sh ~/scripts/configure/310-native-qbittorrent-install.sh
chmod +x ~/scripts/configure/310-native-qbittorrent-install.sh
# QFLX-36 (A12 seerr): same shape, plus the --require preloads: the listen set
# (QFLX-36) and PRAGMA synchronous=NORMAL (QFLX-111). The installer copies them
# into ~/.apps/seerr/native/ (--install, or --refresh-preload on the live unit);
# deploying here changes nothing that runs. Inert without --execute.
cp -f   "$STG"/scripts/configure/311-native-seerr-install.sh ~/scripts/configure/311-native-seerr-install.sh
chmod +x ~/scripts/configure/311-native-seerr-install.sh
mkdir -p ~/scripts/data
cp -f   "$STG"/scripts/data/seerr-listen.cjs ~/scripts/data/seerr-listen.cjs
cp -f   "$STG"/scripts/data/seerr-sqlite-sync.cjs ~/scripts/data/seerr-sqlite-sync.cjs
cp -f   "$STG"/manifest/apps.yaml                 ~/.opt/maint/apps.yaml
# QFLX-29 (A5 radarr2): the proof sanitizes its VACUUM INTO copy with
# native_sanitize.py, so it is deployed beside the installer (~/scripts/maint).
cp -f   "$STG"/scripts/maint/native_sanitize.py ~/scripts/maint/native_sanitize.py
cp -f   "$STG"/scripts/configure/304-native-radarr2-install.sh ~/scripts/configure/304-native-radarr2-install.sh
chmod +x ~/scripts/configure/304-native-radarr2-install.sh
# jobs.yaml is the timer<->dead-man ledger the timer-liveness canary reads. The
# box has no repo checkout, so it must be staged flat like apps.yaml.
cp -f   "$STG"/manifest/jobs.yaml                 ~/.opt/maint/jobs.yaml
# rea-noise-classes.yaml carries `deadman_reasons` — the vocabulary of REA
# failure reasons, mirrored from qflix-rea.ps1's $Script:DeadmanReasons for
# audit detector C-09. The rea-liveness canary reads it to LABEL a failure
# reason known-vs-drift. It degrades gracefully when absent (still reds on a
# fail, and counts the degradation as `reason-table-unavailable`), but staging
# it costs one file and restores the enrichment — and keeps the box's copy from
# drifting away from the PowerShell constant it mirrors.
cp -f   "$STG"/manifest/rea-noise-classes.yaml    ~/.opt/maint/rea-noise-classes.yaml
rm -rf  "$STG"
STAGE

# Render the port file (used by both webhook server and heartbeat script).
sshm "echo -n '$WEBHOOK_PORT' > ~/.opt/maint/maintenance.port && chmod 600 ~/.opt/maint/maintenance.port"

# QFLX-17 (UCC divorce I-9): app-upgrade-all.sh generates its converted/dormant
# skip list (class != ucc or ucc_dormant) from the manifest deployed just above,
# on every run. Generate it here too so the deploy log shows it and a manifest
# the generator cannot read stops the deploy instead of failing the Monday
# sweep closed four days later.
if ! GEN_SKIP_OUT=$(sshm 'python3 ~/scripts/maint/lib/ucc_skip.py --list' 2>&1); then
  log_error "ucc_skip.py --list failed on the deployed manifest: $GEN_SKIP_OUT"
  exit 1
fi
log_info "app-upgrade-all generated skip list: $(printf '%s' "$GEN_SKIP_OUT" | tr '\n' ' ')"

# ── Step 4.5: bootstrap Kuma monitors + push tokens (idempotent) ────────────
# Creates one PUSH monitor per app/canary in manifest/apps.yaml that doesn't
# already exist, then re-fetches all push tokens and writes them to
# secrets/kuma-push-tokens.json. The token deploy in Step 5 picks up
# whatever's there. Fail-soft: any prereq missing → warn and skip; the
# install still completes and the operator can run bootstrap manually
# later. Re-runs are no-ops once monitors exist.
log_info "bootstrap Kuma monitors + push tokens"
SSHM_HOST_FOR_TUNNEL=$(secret_read seedbox.ssh-host 2>/dev/null || echo "")
KUMA_BOOTSTRAP_TUNNEL_PID=""
KUMA_REACHABLE=0
if [ -z "$SSHM_HOST_FOR_TUNNEL" ]; then
  log_warn "  skip: no secrets/seedbox.ssh-host — operator must run bootstrap-kuma-monitors.py manually"
else
  if curl -sf -m 3 -o /dev/null "http://127.0.0.1:42005/" 2>/dev/null \
     || curl -sf -m 3 -o /dev/null "http://127.0.0.1:42005/api/" 2>/dev/null; then
    KUMA_REACHABLE=1
    log_info "  kuma already reachable at 127.0.0.1:42005"
  else
    log_info "  opening temporary SSH tunnel for Kuma bootstrap"
    ssh -o BatchMode=yes -o ExitOnForwardFailure=yes -fN \
        -L 42005:127.0.0.1:42005 "quadstronaut@${SSHM_HOST_FOR_TUNNEL}" \
        >/dev/null 2>&1 && KUMA_BOOTSTRAP_TUNNEL_PID=opened || true
    sleep 1
    if curl -sf -m 3 -o /dev/null "http://127.0.0.1:42005/" 2>/dev/null; then
      KUMA_REACHABLE=1
    fi
  fi
  if [ "$KUMA_REACHABLE" = "1" ]; then
    # Locate a workstation python with uptime-kuma-api installed. Prefer
    # tests/.venv (matches the docstring in bootstrap-kuma-monitors.py).
    BOOTSTRAP_PY=""
    for cand in \
        "$REPO_ROOT/tests/.venv/bin/python" \
        "$REPO_ROOT/tests/.venv/Scripts/python.exe" \
        "$REPO_ROOT/tests/.venv/Scripts/python" \
        ; do
      if [ -x "$cand" ] && "$cand" -c "import uptime_kuma_api" >/dev/null 2>&1; then
        BOOTSTRAP_PY="$cand"
        break
      fi
    done
    if [ -z "$BOOTSTRAP_PY" ]; then
      log_warn "  skip: tests/.venv missing uptime-kuma-api — run: tests/.venv/Scripts/pip install uptime-kuma-api"
    else
      log_info "  running bootstrap with $BOOTSTRAP_PY"
      ( cd "$REPO_ROOT" && PYTHONPATH=scripts/maint "$BOOTSTRAP_PY" \
          scripts/maint/bootstrap-kuma-monitors.py ) \
        || log_warn "  bootstrap-kuma-monitors.py exited non-zero — monitors may be incomplete"
    fi
  else
    log_warn "  skip: Kuma not reachable at 127.0.0.1:42005 and tunnel could not be opened"
  fi
  # Clean up temp tunnel if we opened one.
  if [ "$KUMA_BOOTSTRAP_TUNNEL_PID" = "opened" ]; then
    # ssh -fN backgrounds itself; locate by forwarding signature and kill.
    pkill -f "ssh.*-L 42005:127.0.0.1:42005 quadstronaut@${SSHM_HOST_FOR_TUNNEL}" 2>/dev/null || true
  fi
fi

# ── Step 5: deploy uptimekuma.{key,port} to seedbox secrets ────────────────
# notifiarr.{key,port} removed 2026-05-20 — daemon decommissioned 2026-05-11.
sshm 'mkdir -p ~/secrets && chmod 700 ~/secrets'
for f in uptimekuma.key uptimekuma.port; do
  scpm_to "$REPO_ROOT/secrets/$f" "secrets/$f" >/dev/null
done
sshm 'chmod 600 ~/secrets/uptimekuma.key ~/secrets/uptimekuma.port 2>/dev/null'
# Kuma push tokens — required for pusher service.
if [ -f "$REPO_ROOT/secrets/kuma-push-tokens.json" ]; then
  scpm_to "$REPO_ROOT/secrets/kuma-push-tokens.json" "secrets/kuma-push-tokens.json" >/dev/null
  sshm 'chmod 600 ~/secrets/kuma-push-tokens.json 2>/dev/null'
  log_info "deployed kuma-push-tokens.json to seedbox ~/secrets/"
else
  log_info "WARN: secrets/kuma-push-tokens.json not found locally — pusher service will fail until tokens are deployed"
fi
sshm "echo -n '$WEBHOOK_PORT' > ~/secrets/maintenance.port && chmod 600 ~/secrets/maintenance.port"

# Optional Kuma host secret — write only if local file exists.
if secret_exists uptimekuma.host; then
  scpm_to "$REPO_ROOT/secrets/uptimekuma.host" "secrets/uptimekuma.host" >/dev/null
  sshm 'chmod 600 ~/secrets/uptimekuma.host'
fi

# Probe-needed secrets — every *.port, *.key, *.urlbase, and *.host that
# lib/health.py reads to build URLs and auth headers, plus *.url and *.id
# so discord-webhook.url + discord-operator.id reach the seedbox (without
# them, lib/notify.py silently logs to notify-fail.log and the operator
# never sees pre/post-maint pings). Deployed via tar pipe so we don't make
# 70+ scp round-trips.
log_info "deploying probe + notify secrets (*.port, *.key, *.urlbase, *.host, *.url, *.id) to ~/secrets/"
( cd "$REPO_ROOT/secrets" && tar -cf - \
    --exclude="*.json" \
    $(ls *.port *.key *.urlbase *.host *.url *.id *.profile 2>/dev/null) \
) | sshm 'tar -xf - -C ~/secrets/ && chmod 600 ~/secrets/*.port ~/secrets/*.key ~/secrets/*.urlbase ~/secrets/*.host ~/secrets/*.url ~/secrets/*.id ~/secrets/*.profile 2>/dev/null; echo "secrets sync ok"'

# Host policy inputs (QFLX-16). host.profile (ultra|generic) is the explicit,
# fail-closed profile secret; host.id is mirrored to the on-box marker that
# ssh.sh _sshm_on_host reads. Both are optional HERE: deploying the code before
# the secrets exist changes nothing (the window falls back to the restrictive
# Ultra default), but the warnings below name the gap.
if [ -f "$REPO_ROOT/secrets/host.id" ]; then
  sshm 'mkdir -p ~/.config/qflix && cp -f ~/secrets/host.id ~/.config/qflix/host.id && chmod 600 ~/.config/qflix/host.id'
  log_info "host.id marker written to ~/.config/qflix/host.id"
else
  log_warn "secrets/host.id absent: on-box marker NOT written (hostname fallback still applies)"
fi
if [ -f "$REPO_ROOT/secrets/host.profile" ]; then
  sshm 'python3 ~/scripts/maint/lib/hostpolicy.py preflight' || die "hostpolicy preflight failed (host.profile missing or does not match this host)"
else
  log_warn "secrets/host.profile absent: window uses the restrictive Ultra default until it is written"
fi

# ── Step 6: symlink ~/bin/manitoba-maint ────────────────────────────────────
sshm 'ln -sf ~/scripts/maint/manitoba-maint ~/bin/manitoba-maint'

# ── Step 7: install user-systemd units ──────────────────────────────────────
sshm 'bash -s' <<'UNITSCRIPT'
set -euo pipefail
# QFLX-48: TWO daemon-reloads per deploy, not forty.
# `systemctl enable` and `disable` each imply a full user-manager daemon-reload
# unless given --no-reload. This step enables ~40 units, and on this box (220
# unit files) every reload takes 4-8s, during which the manager answers no
# `systemctl show`/`is-active` query. The 2026-10-11 02:06:28-02:12:18 deploy
# ran 39 back-to-back reloads (5m50s of a wedged manager): the pusher's
# runtime-parity and health probes each blocked 5s, its cycle grew from ~6s to
# 106-119s, and 33 Kuma push monitors (90s window) went DOWN with "No
# heartbeat in the time window" - a fleet storm page manufactured by a deploy.
# The shim below adds --no-reload to every enable/disable in this heredoc. The
# unit files are loaded by the explicit daemon-reload after the cp loop, and
# the closing daemon-reload before the service restarts makes the manager's
# view of the new .wants/ symlinks match disk. Pinned by
# tests/unit/test_240_reload_storm.py, which replays this heredoc.
systemctl() {
  if [ "${1:-}" = "--user" ] && { [ "${2:-}" = "enable" ] || [ "${2:-}" = "disable" ]; }; then
    command systemctl --user "$2" --no-reload "${@:3}"
  else
    command systemctl "$@"
  fi
}
mkdir -p ~/.config/systemd/user
for unit in \
    manitoba-maint-entitlement.service \
    manitoba-maint-entitlement.timer \
    manitoba-maint-webhook.service \
    manitoba-maint-window.service \
    manitoba-maint-window.timer \
    manitoba-maint-window-watchdog.service \
    manitoba-maint-window-watchdog.timer \
    manitoba-maint-pusher.service \
    manitoba-maint-canary-movie.service \
    manitoba-maint-canary-movie.timer \
    manitoba-maint-canary-anime.service \
    manitoba-maint-canary-anime.timer \
    manitoba-maint-canary-mobile-ux.service \
    manitoba-maint-canary-mobile-ux.timer \
    manitoba-maint-canary-vlogs-stall.service \
    manitoba-maint-canary-vlogs-stall.timer \
    manitoba-maint-canary-vlogs-time-integrity.service \
    manitoba-maint-canary-vlogs-time-integrity.timer \
    manitoba-maint-canary-qbit-stall.service \
    manitoba-maint-canary-qbit-stall.timer \
    manitoba-maint-canary-kometa-libraries.service \
    manitoba-maint-canary-kometa-libraries.timer \
    manitoba-maint-canary-stale-log-watchdog.service \
    manitoba-maint-canary-stale-log-watchdog.timer \
    manitoba-maint-canary-kometa-deploy-drift.service \
    manitoba-maint-canary-kometa-deploy-drift.timer \
    manitoba-maint-canary-prowlarr-indexer-health.service \
    manitoba-maint-canary-prowlarr-indexer-health.timer \
    manitoba-maint-canary-prowlarr-app-sync.service \
    manitoba-maint-canary-prowlarr-app-sync.timer \
    manitoba-maint-canary-prowlarr-proxy-link-fatal.service \
    manitoba-maint-canary-prowlarr-proxy-link-fatal.timer \
    manitoba-maint-canary-plex-decision-stable-file.service \
    manitoba-maint-canary-plex-decision-stable-file.timer \
    manitoba-maint-canary-plex-unmatched.service \
    manitoba-maint-canary-plex-unmatched.timer \
    manitoba-maint-canary-plex-intro-markers.service \
    manitoba-maint-canary-plex-intro-markers.timer \
    manitoba-maint-canary-rea-liveness.service \
    manitoba-maint-canary-rea-liveness.timer \
    manitoba-maint-canary-hardlink-integrity.service \
    manitoba-maint-canary-hardlink-integrity.timer \
    manitoba-maint-canary-plex-transcoder.service \
    manitoba-maint-canary-plex-transcoder.timer \
    manitoba-maint-canary-plex-playback.service \
    manitoba-maint-canary-plex-playback.timer \
    manitoba-maint-canary-library-container-sanity.service \
    manitoba-maint-canary-library-container-sanity.timer \
    manitoba-maint-canary-quota.service \
    manitoba-maint-canary-quota.timer \
    manitoba-maint-canary-tautulli-plex-link.service \
    manitoba-maint-canary-tautulli-plex-link.timer \
    manitoba-maint-canary-newsletter-digest.service \
    manitoba-maint-canary-newsletter-digest.timer \
    manitoba-maint-cp-upgrade.service \
    manitoba-maint-arr-audit.service \
    manitoba-maint-arr-audit.timer \
    manitoba-maint-ucc-detect.service \
    manitoba-maint-ucc-detect.timer \
    manitoba-maint-backup-prune.service \
    manitoba-maint-backup-prune.timer \
    manitoba-maint-anime-janitor.service \
    manitoba-maint-anime-janitor.timer \
    manitoba-maint-audio-disposition.service \
    manitoba-maint-audio-disposition.timer \
    manitoba-maint-reaper.service \
    manitoba-maint-reaper.timer \
    manitoba-maint-unknown-codec-stream.service \
    manitoba-maint-unknown-codec-stream.timer \
    manitoba-maint-torrent-janitor.service \
    manitoba-maint-torrent-janitor.timer \
    manitoba-maint-poster-janitor.service \
    manitoba-maint-poster-janitor.timer \
    manitoba-maint-audit.service \
    manitoba-maint-audit.timer \
    manitoba-maint-audit-live.service \
    manitoba-maint-audit-live.timer \
    manitoba-maint-canary-thread-ceiling.service \
    manitoba-maint-canary-thread-ceiling.timer \
    manitoba-maint-canary-sab-stall.service \
    manitoba-maint-canary-sab-stall.timer \
    manitoba-maint-canary-bazarr-ingest.service \
    manitoba-maint-canary-bazarr-ingest.timer \
    manitoba-maint-canary-tdarr-throttle-integrity.service \
    manitoba-maint-canary-tdarr-throttle-integrity.timer \
    manitoba-maint-canary-tdarr-loopback-bind.service \
    manitoba-maint-canary-tdarr-loopback-bind.timer \
    manitoba-maint-canary-tdarr-transcode-error.service \
    manitoba-maint-canary-tdarr-transcode-error.timer \
    manitoba-maint-canary-tdarr-transcode-stall.service \
    manitoba-maint-canary-arr-plex-parity.service \
    manitoba-maint-canary-tdarr-transcode-stall.timer \
    manitoba-maint-canary-arr-plex-parity.timer \
    manitoba-maint-canary-seerr-arr-parity.service \
    manitoba-maint-canary-seerr-arr-parity.timer \
    manitoba-maint-canary-seerr-commit-tag.service \
    manitoba-maint-canary-seerr-commit-tag.timer \
    manitoba-maint-canary-kuma-push-stall.service \
    manitoba-maint-canary-kuma-push-stall.timer \
    manitoba-maint-canary-stream-cap-liveness.service \
    manitoba-maint-canary-stream-cap-liveness.timer \
    manitoba-maint-canary-cron-liveness.service \
    manitoba-maint-canary-cron-liveness.timer \
    manitoba-maint-canary-entitlement-service.service \
    manitoba-maint-canary-entitlement-service.timer \
    manitoba-maint-canary-unstick-rate.service \
    manitoba-maint-canary-unstick-rate.timer \
    manitoba-maint-canary-tdarr-scanner.service \
    manitoba-maint-canary-tdarr-scanner.timer \
    manitoba-maint-canary-tdarr-healthcheck.service \
    manitoba-maint-canary-tdarr-healthcheck.timer \
    manitoba-maint-canary-ucc-gate-stuck.service \
    manitoba-maint-canary-ucc-gate-stuck.timer \
    manitoba-maint-canary-dash-asset-integrity.service \
    manitoba-maint-canary-dash-asset-integrity.timer \
    manitoba-maint-canary-timer-liveness.service \
    manitoba-maint-canary-timer-liveness.timer \
    manitoba-maint-canary-deploy-drift.service \
    manitoba-maint-canary-deploy-drift.timer \
    qflix-collect.service \
    qflix-collect.timer \
    manitoba-maint-page-fixer.service \
    manitoba-maint-page-fixer.timer \
    manitoba-maint-boot-listeners.service; do
  # If the user unit is a symlink pointing back at the source, `cp -f` fails
  # with "are the same file" — the source already IS the live unit. Drop the
  # symlink first; cp then writes a real file.
  if [ -L ~/.config/systemd/user/$unit ]; then
    rm -f ~/.config/systemd/user/$unit
  fi
  cp -f ~/scripts/maint/systemd/$unit ~/.config/systemd/user/$unit
done
# Retire the cp-upgrade timer (folded into the window orchestrator 2026-06-28).
# On boxes provisioned before the fold-in, disable + remove it so it can't fire a
# second, UNLOCKED sweep at 11:30. The .service unit stays (manual sweeps only).
# Done BEFORE the reload so one reload covers both the new unit files and the
# removed timer (QFLX-48).
systemctl --user disable --now manitoba-maint-cp-upgrade.timer 2>/dev/null || true
rm -f ~/.config/systemd/user/manitoba-maint-cp-upgrade.timer
# QFLX-26: FlareSolverr RETIRED 2026-10-11. Stop + disable its canary timer
# (it would `app-flaresolverr restart` a deleted app), the self-deleting
# unsuppress watcher if it was ever left behind, and the never-swapped native
# unit; then remove the unit files. Same slot as the cp-upgrade retire above,
# so the one daemon-reload below covers it (QFLX-48). Idempotent.
for unit in manitoba-maint-flaresolverr-canary.timer \
            manitoba-maint-flaresolverr-canary.service \
            manitoba-maint-flaresolverr-unsuppress.timer \
            manitoba-maint-flaresolverr-unsuppress.service \
            qflix-flaresolverr.service; do
  systemctl --user disable --now "$unit" 2>/dev/null || true
  rm -f ~/.config/systemd/user/"$unit" \
        ~/.config/systemd/user/timers.target.wants/"$unit" \
        ~/.config/systemd/user/default.target.wants/"$unit"
done
# QFLX-75: pin every timer on the box to UTC, including the ones this repo does
# not ship (Ultra.cc's upgradinatorr/logrotate, older installers' units), so DST
# can never skip or repeat a local hour of canaries again. Drop-ins only, no unit
# edits. --no-reload because the reload below picks them up (QFLX-48).
bash ~/scripts/maint/timer-utc-pin.sh --no-reload
systemctl --user daemon-reload
# Enable everything that should auto-start.
systemctl --user enable --now manitoba-maint-webhook.service
systemctl --user enable --now manitoba-maint-window.timer
systemctl --user enable --now manitoba-maint-window-watchdog.timer
systemctl --user enable --now manitoba-maint-pusher.service
# Canary timers — idempotent: enable --now only starts if not already running.
systemctl --user enable --now manitoba-maint-canary-movie.timer
systemctl --user enable --now manitoba-maint-canary-anime.timer
systemctl --user enable --now manitoba-maint-canary-mobile-ux.timer
# vlogs-stall canary: requires victorialogs.service (deployed by 80-vlogs-install.sh).
# enable --now is safe even if vlogs isn't running yet — the canary script will
# exit with vlogs-down/no-ingest and push the right status to Kuma.
systemctl --user enable --now manitoba-maint-canary-vlogs-stall.timer
# vlogs-time-integrity (QFLX-44): hourly; future-dated events + duplicate rows.
systemctl --user enable --now manitoba-maint-canary-vlogs-time-integrity.timer
# qbit-stall canary: detects libtorrent engine wedge (dl_info_speed=0 for
# ≥5min + queuedDL>N). Same 15-min cadence as vlogs-stall.
systemctl --user enable --now manitoba-maint-canary-qbit-stall.timer
# sab-stall canary: usenet twin of qbit-stall (queue speed ~0 with active slots
# waiting, or a slot-level Paused job pinned >=24h). Shipped 2026-07-19 with a
# manifest entry, a script and both units but ZERO installer wiring, so it was
# never staged, never installed and never enabled - a guard the repo read as
# covered while nothing ran it. Wired 2026-07-29 alongside dash-asset-integrity;
# tests/unit/test_canary_wiring.py now makes that class of omission impossible.
systemctl --user enable --now manitoba-maint-canary-sab-stall.timer
# kometa-libraries canary: config-drift detector (Plex rename guard).
# Idempotent — exits up on match, down on drift; no destructive ops.
systemctl --user enable --now manitoba-maint-canary-kometa-libraries.timer
# stale-log watchdog: alerts when timer-driven app logs go past their cadence.
systemctl --user enable --now manitoba-maint-canary-stale-log-watchdog.timer
# kometa deploy-drift: install-script vs deployed config consistency (daily 04:30).
systemctl --user enable --now manitoba-maint-canary-kometa-deploy-drift.timer
# prowlarr-indexer-health: 429-cascade and chronic-RSS-stale detector.
# Detect-only — never disables an indexer.
systemctl --user enable --now manitoba-maint-canary-prowlarr-indexer-health.timer
# prowlarr-app-sync: the CONFIG half of the same surface — every indexer
# Prowlarr intends to sync is actually present in that *arr, and the two
# indexers with a diagnosed 403'ing proxy download path still prefer magnets.
# Deliberately a separate timer from the canary above: that one reads logs and
# Prowlarr /api/v1/health, which is `[]` for both faults here.
# EXPECT THIS RED on the first tick until step 1 of
# docs/prowlarr-indexer-remediation-2026-08-03.md is applied — the red IS the
# acceptance test for that runbook.
systemctl --user enable --now manitoba-maint-canary-prowlarr-app-sync.timer
# prowlarr-proxy-link-fatal: the RUNTIME half of the same surface. Prowlarr
# returning a Fatal (HTTP 500) to an *arr means that entire release page was
# dropped, and both canaries above are structurally blind to it:
# /api/v1/health and /api/v1/indexerstatus are [] because the INDEXER is
# fine, and no 429 is emitted. 6h window, threshold 1, on a clean 22-day
# zero baseline. Expect it GREEN on arrival.
systemctl --user enable --now manitoba-maint-canary-prowlarr-proxy-link-fatal.timer
# plex-decision-stable-file: keeps the REA noise class
# `plex-vanished-file-decision-failure` HONEST. That class silences every
# "Failed to get a decision" line on the evidence of a one-time census; this
# re-derives the census bucket that was empty (file EXISTS and was not
# replaced) every hour. Expect it GREEN on arrival - validated against the
# live log at WINDOW_H=500: seen=10 gone=10 replaced=0 stable=0.
systemctl --user enable --now manitoba-maint-canary-plex-decision-stable-file.timer
# plex-unmatched: episodes stuck on a `local://` guid (scanner beat the agent
# match), so the member gets no synopsis, no artwork and no air date. Detect
# only — the remedy destroys ratingKeys and watch state, so it stays an operator
# decision. Expect ~30 aged findings on the first live run; that is the audit's
# measured backlog, not a canary fault.
systemctl --user enable --now manitoba-maint-canary-plex-unmatched.timer
# plex-intro-markers: Skip Intro coverage + the four hand-edited Plex settings
# that produce it. Daily at 08:00 local, after the butler window that is the
# only thing able to create an intro marker.
systemctl --user enable --now manitoba-maint-canary-plex-intro-markers.timer
# rea-liveness: the dead-man for the operator workstation's Random Error Audit,
# the one component that does not run on this box and has never been watched.
# The judgement runs HERE so the alarm never depends on REA being healthy enough
# to diagnose itself. UNTIL the writer half lands in qflix-rea.ps1 this exits 2
# with STAGE=rea-heartbeat-absent — accurate, actionable, and pushed every hour,
# which is the point. Land the writer first if you want to deploy into green.
systemctl --user enable --now manitoba-maint-canary-rea-liveness.timer
# hardlink-integrity: assert recent library imports have linkcount >= 2.
# Detects *arr "Use Hard Links" regression / filesystem-boundary changes
# that would double storage on every new grab.
systemctl --user enable --now manitoba-maint-canary-hardlink-integrity.timer
# plex-transcoder: every 10 min, exercise Plex's /transcode/sessions and
# /:/prefs endpoints. Catches transcoder daemon stalls before customers
# hit "Conversion failed" — main /identity stays 200 OK during this fault.
systemctl --user enable --now manitoba-maint-canary-plex-transcoder.timer
# plex-playback: every 30 min, actually PLAY the library worst-case movie --
# forced downscale + EasyAudioEncoder downmix -- and assert real MPEG-TS
# bytes arrive at better than 80% of realtime. plex-transcoder above cannot
# see a playback failure at all; it was green on every tick of the 26-day
# window in which every movie failed to play. This is the leg that performs
# the failing action, so it burns real CPU -- hence the slower cadence and
# its own monitor rather than another leg bolted onto the API probe.
systemctl --user enable --now manitoba-maint-canary-plex-playback.timer
# library-container-sanity: daily 04:30 UTC, assert every payload in the
# member-visible libraries is a container a Plex client can open. Two legs: a
# filesystem walk (disc-image extensions, BDMV/VIDEO_TS directories, and any
# payload-sized file with an unlisted extension) and an *arr grading check for
# BR-DISK / Raw-HD. Added after a 47.6 GB BR-DISK .iso imported into Movies on
# 2026-08-20 with every monitor green -- Radarr graded the release Bluray-1080p
# from the release NAME, re-graded the FILE to BR-DISK at import, and imported
# it anyway, which no quality profile can prevent. Daily because the fault is
# per-title and permanent until an operator acts; it does not cascade.
#
# FIRST-RUN GATE - do NOT enable a monitor that is born red.
# This canary is red on arrival as of 2026-08-20 and legitimately so: Radarr
# still holds a BR-DISK movieFile for In the Mouth of Madness (1995) - the .iso
# was replaced at 11:03 by a 42,341,133,540-byte .mkv that is STILL graded
# BR-DISK. That is a real finding, so the predicate must not be weakened to make
# the install green. The remediation is a SEPARATE change landing this same
# round (re-grab at a capped quality, then a Radarr rescan so the stale BR-DISK
# record clears); this installer must not care whether that has landed yet.
# A monitor enabled into a permanent red is a monitor that gets muted within the
# week - which is how Kuma #39 spent 31 alerts before Homarr was decommissioned.
# So: run it once by hand, and enable the timer only if it comes back clean.
# An ALREADY-enabled timer is re-armed unconditionally - a gate that could
# DISABLE a live monitor because today happens to be red would be a silencer.
# Manual sequence if the gate declines:
#   ssh <box> "bash ~/scripts/canaries/library-container-sanity.sh"   # see it
#   ...fix the finding, then...
#   ssh <box> "systemctl --user enable --now manitoba-maint-canary-library-container-sanity.timer"
LCS_TIMER=manitoba-maint-canary-library-container-sanity.timer
if systemctl --user is-enabled "$LCS_TIMER" >/dev/null 2>&1; then
  systemctl --user enable --now "$LCS_TIMER"
  echo "library-container-sanity: timer already enabled, re-armed (gate skipped)"
else
  mkdir -p ~/.opt/maint/library-container-sanity
  LCS_LOG=~/.opt/maint/library-container-sanity/first-run.log
  # `if` keeps a non-zero exit off the `set -e` path: a red canary must leave
  # the timer disabled, not abort the whole maintenance install.
  if timeout 600 bash ~/scripts/canaries/library-container-sanity.sh >"$LCS_LOG" 2>&1; then
    systemctl --user enable --now "$LCS_TIMER"
    echo "library-container-sanity: first run clean, timer enabled"
  else
    echo "WARN library-container-sanity: first run NOT clean, timer left DISABLED"
    echo "WARN library-container-sanity: $(tail -2 "$LCS_LOG" | tr '\n' ' ')"
    echo "WARN library-container-sanity: fix, then systemctl --user enable --now $LCS_TIMER"
  fi
fi
# quota: track per-user Ultra.cc quota at 80%/90%/98% (warn/crit/fail).
# At 90% fires qflix-reaper --execute autonomously to
# reclaim space before the 100% wall causes SQLite I/O errors stack-wide.
systemctl --user enable --now manitoba-maint-canary-quota.timer
# tautulli-plex-link: every 15 min, assert Tautulli's CONFIGURED pms target is
# a live Plex /identity. Catches "Tautulli web up but pinned to a dead/old Plex
# IP" — the 2026-05-20 re-IP class the app monitor stayed green through.
# Read-only probe; never restarts anything.
systemctl --user enable --now manitoba-maint-canary-tautulli-plex-link.timer
# newsletter-digest: fires 3x Monday 14:20/14:50/15:20 UTC bracketing the
# 15:00 UTC send. Freshness is enforced only inside the script's own
# Mon-14:15-24:00 UTC window (Persistent=true is safe: a catch-up firing
# outside that window is a silent not-in-eval-window no-op). Detects a
# stale/absent digest.json — the silent-fallback condition changelog.py
# degrades through without ever raising.
systemctl --user enable --now manitoba-maint-canary-newsletter-digest.timer
# (UCC app-upgrade sweep timer retired 2026-06-28 — now a step inside the window
# orchestrator; see the disable/remove right after daemon-reload above.)
# Weekly *arr stack audit — Sun 04:00 UTC. Read-only; writes markdown
# reports to ~/.opt/maint/audit-reports/arr-audit-YYYY-MM-DD.md (90d
# retention). Runs in loopback mode (no nginx hop).
systemctl --user enable --now manitoba-maint-arr-audit.timer
# UCC upstream-maintenance gate probe — every 5 min (OnActiveSec gives the
# first fire ~1min after enable). On a clear→active edge it pins a Kuma
# status-page incident, fires the "Upstream Maintenance Start" subscriber
# email, and Discord-notifies; on active→clear it unpins + fires "Complete"
# + triggers the post-window deep-check. Edge-triggered via
# ~/.opt/maint/ucc-response-state.json — NOT per-cycle. NOTE: the first run
# while UCC maintenance is active WILL fire one customer "Start" email; the
# email is idempotent at the campaign level but the operator should be aware.
# Incident pin requires secrets/uptimekuma.password (skips with a warning if
# absent). Disable with: systemctl --user disable --now manitoba-maint-ucc-detect.timer
systemctl --user enable --now manitoba-maint-ucc-detect.timer
# App-backup retention prune — Sun 03:30 UTC. Keeps the 3 most recent
# app-manager backups per app in ~/.apps/backup; deletes the rest. --now
# activates the timer's schedule (does not run an immediate prune).
systemctl --user enable --now manitoba-maint-backup-prune.timer
# Anime-library janitor — daily 03:00 UTC. Ships DRY-RUN (ExecStart has no
# --execute): classifies non-anime in the anime libs + flags the reverse,
# mutates nothing. --now activates the schedule (no immediate run). Arming
# --execute is an operator step gated on Phase-0 live validation + re-council.
systemctl --user enable --now manitoba-maint-anime-janitor.timer
# QFLX-63: three media janitors that were LIVE on the box from hand-copied
# units, with no installer shipping them, so a rebuild would silently drop them.
#  - reaper (daily 05:00): the repo unit ships DRY-RUN. The box arms it with an
#    on-box drop-in, manitoba-maint-reaper.service.d/, which this installer
#    never ships and never touches; the Step 7 loop copies only the unit file,
#    and daemon-reload re-reads the drop-in on top of it.
#  - audio-disposition (nightly) and unknown-codec-stream (nightly): the repo
#    units ARE --execute, operator-reviewed; see the comments in each unit.
# --now starts the schedule only; none of the three runs immediately.
systemctl --user enable --now manitoba-maint-reaper.timer
systemctl --user enable --now manitoba-maint-audio-disposition.timer
systemctl --user enable --now manitoba-maint-unknown-codec-stream.timer
# Torrent janitor — daily 05:30 UTC. Purges completed *arr-untracked qBit
# seeding leftovers ("nothing forever"). Ships DRY-RUN (ExecStart has no
# --execute); arm via an on-box drop-in like the reaper. --now activates the
# schedule (no immediate run).
systemctl --user enable --now manitoba-maint-torrent-janitor.timer
# Poster janitor — daily 06:00 UTC. Repoints Plex off release-group artwork
# (local/embedded posters a release ships beside or inside the video file) and
# reports the items with bad art and NO agent alternative, which nothing
# automated can clear. Ships DRY-RUN (ExecStart has no --execute); arm via an
# on-box drop-in like the reaper. --now activates the schedule (no immediate run).
systemctl --user enable --now manitoba-maint-poster-janitor.timer
# Convergent audit: daily enumeration of the declared defect classes, self-
# pushing "QFlix Audit Regime". Exits 1 on any ENFORCED finding.
systemctl --user enable --now manitoba-maint-audit.timer
# LIVE audit: what is actually running vs what the repo says. Every 6h.
systemctl --user enable --now manitoba-maint-audit-live.timer
# Thread-ceiling canary — every 15 min. Tracks user task count vs ulimit -u
# (RLIMIT_NPROC), 70% WARN / 85% FAIL. Guards the GOMAXPROCS thread-exhaustion
# class (memory seedbox-thread-cap-gomaxprocs).
systemctl --user enable --now manitoba-maint-canary-thread-ceiling.timer
# UCC gate-stuck canary — every 15 min. Watches the maintenance-gate DETECTOR
# itself: a probe erroring past ~1h means detection is dark, and a gate held
# active 6h+ means something froze it on. Before the 2026-07-29 cap, a broken
# probe silently suppressed fleet-wide auto-recovery (found at 128 errors,
# ~10.6h) with nothing watching. Reads the state file, not lib.ucc, so it
# survives a bug in that module.
systemctl --user enable --now manitoba-maint-canary-ucc-gate-stuck.timer
# Dash asset-integrity canary - every 15 min. Asserts the SERVED shell only
# references /_app/immutable assets the RUNNING server can actually deliver.
# On 2026-07-29 the dashboard served a dead shell for ~22h with every monitor
# green: build/ was rewritten at 01:33 and 03:31, while node PID 15178 had been
# up since 2026-07-08 - and adapter-node's sirv snapshots its file manifest ONCE
# at boot, so 6 of 10 referenced modules 404'd though the files sat on disk at
# mode 644. mobile-ux and the smoke only grepped the server-rendered
# data-qflix-dash marker, which survives a total hydration failure, and
# qflix-dash's own /healthz probe was answered by the stale process. Self-heals
# a stale sirv manifest (restart, breaker 1/24h, Monday-window suppressed,
# re-verified) but NEVER when the files are genuinely absent - that is a partial
# deploy, a different fault, and a restart would not fix it.
# NOTE: `enable --now` on a TIMER is correct and idempotent (a timer has no
# long-running in-memory state to go stale). It is `enable --now` on a SERVICE
# that caused the incident this canary guards - see the restart in
# scripts/configure/90-qflix-dash-install.sh.
systemctl --user enable --now manitoba-maint-canary-dash-asset-integrity.timer
# timer-liveness: the generic dead-man for every scheduled job. Closes the four
# open_gap entries in manifest/jobs.yaml with one check instead of four monitors.
systemctl --user enable --now manitoba-maint-canary-timer-liveness.timer

# deploy-drift: asserts the box RUNS what git says. The source audit reads a
# checkout; the box runs ~/scripts, and until this existed nothing compared
# them -- 8 files were found stale by up to 3 months, one of them a daily cron
# job whose deployed copy still swallowed Notifiarr failures.
systemctl --user enable --now manitoba-maint-canary-deploy-drift.timer
# Tdarr scanner canary — hourly. Guards FFprobe/Exiftool (pipeline-blocking if
# they break) and tracks the known-dead Mediainfo probe without parking a
# permanent red on it. Mediainfo is unfixable here: the slot's ulimit -v 10GB
# can't host Node's ~8GB wasm trap guard, and NODE_OPTIONS rejects the cure.
systemctl --user enable --now manitoba-maint-canary-tdarr-scanner.timer
# Tdarr health-check canary — hourly. Guards the health-check pipeline, which ran
# 100% dead and silent for 68 days (2026-05-21..07-28): libraries defaulted to
# handbrakescan and HandBrakeCLI does not exist on this rootless slot, so every
# check spawn-failed ENOENT while transcodes (bundled ffmpeg-static) kept
# succeeding and masked it. Reds on a missing engine binary immediately, and on a
# pathological completed-check error ratio.
systemctl --user enable --now manitoba-maint-canary-tdarr-healthcheck.timer
# Bazarr ingest canary — hourly. bazarr2 ran twelve days (2026-07-25..08-06)
# holding ZERO series because its language-profiles table was emptied while
# config.yaml still named profile 1, so every insert FK-failed and Anime +
# Anime Movies got no subtitles at all. Its app monitor stayed green the whole
# time: it probes the web UI, which answered 200. Checks BOTH instances for a
# dangling default profile, zero enabled languages, and a *arr holding items
# the Bazarr side does not.
systemctl --user enable --now manitoba-maint-canary-bazarr-ingest.timer
# Tdarr fair-use throttle integrity — hourly. Was pause integrity until
# 2026-08-20; the node now runs 24/7 and this audits the worker cap instead.
# For the record, the pause it used to guard was (18:00–23:00
# UTC) had NO surface that could see it FAIL: pusher.py pushes "Tdarr Node" UP
# and skips the probe entirely inside the window (correct — otherwise it
# auto-healed the node 2min into every pause), and tdarr-healthcheck.sh holds
# its stall threshold above the 5h pause. A disabled or rebuilt-away
# tdarr-node-pause.timer therefore let the node transcode straight through the
# streaming peak with every monitor green. Asserts the node is INACTIVE during
# the window; first hour is grace. Detect-only.
systemctl --user enable --now manitoba-maint-canary-tdarr-throttle-integrity.timer
systemctl --user enable --now manitoba-maint-canary-tdarr-loopback-bind.timer
systemctl --user enable --now manitoba-maint-canary-tdarr-transcode-error.timer
systemctl --user enable --now manitoba-maint-canary-tdarr-transcode-stall.timer
systemctl --user enable --now manitoba-maint-canary-arr-plex-parity.timer
# Seerr/*arr cross-system parity — hourly, REPORT ONLY. reconcile_seerr()
# (ancestor commit eefcffd) now pages ALL statuses and DELETE-cascades stuck
# status-7 seasons, so this canary asserts the RESIDUAL: reconciliation stops
# running, or a strand shape the fix doesn't reach (the 66 status-7 seasons
# across 28 shows / 763 season_request rows measured live 2026-09-12 predate
# that fix and are unverified against the current reaper). Asserts every
# SETTLED Seerr row ends in a re-requestable state
# (spec: docs/superpowers/specs/2026-09-12-reaper-d-per-file-retention-spec.md
# section 4, S-1..S-3). Never mutates Seerr or any *arr.
systemctl --user enable --now manitoba-maint-canary-seerr-arr-parity.timer
# Seerr client/server commitTag parity (QFLX-58) - every 6h. The tag baked into
# the client bundle must equal /api/v1/status commitTag, or every member gets
# the "Seerr Updated / Reload" modal every 60s (QFLX-53: member-reported, never
# detected). It only moves on a deploy/upgrade, so 6h is plenty. Read-only.
systemctl --user enable --now manitoba-maint-canary-seerr-commit-tag.timer
systemctl --user enable --now manitoba-maint-canary-kuma-push-stall.timer
# Stream-cap cron liveness — every 15 min. The per-member concurrent-stream cap
# is enforced by two CRONTAB entries (kill_stream.sh --max 4, stream_stats.sh),
# a third scheduling plane neither the C-01 timer ledger nor timer-liveness
# enumerates. It had no dead-man at all, and a slot rebuild has already dropped
# those crons once. Detect-only: reads the writer-stamped `ts` in each artefact
# and emits ages only — never a member name, title or stream count.
systemctl --user enable --now manitoba-maint-canary-stream-cap-liveness.timer
# Crontab ledger drift — hourly, both directions. QFlix schedules on THREE
# planes; crontab was the last one outside the dead-man boundary, and it holds
# member-facing enforcement (kill_stream.sh --max 4). The offline C-01 detector
# reads the `cron:` declarations but runs against git, so it cannot see a line
# that was dropped by a slot rebuild or one hand-added without adjudication.
# This is the live half. Refuses to pass (exit 2) if the ledger declares zero
# cron jobs, which would make "everything declared is present" vacuously true.
systemctl --user enable --now manitoba-maint-canary-cron-liveness.timer
systemctl --user enable --now manitoba-maint-canary-entitlement-service.timer
# Unstick action rate — hourly. The autonomous unstick DELETES and BLOCKLISTS;
# on 2026-08-07 it destroyed 10 legitimate releases in one run with no alert
# anywhere. Watches the destructive ACTION rather than the rule that nominated
# it, so it catches causes nobody has thought of yet.
systemctl --user enable --now manitoba-maint-canary-unstick-rate.timer
# QFlix hourly collector — snapshot + stale-detect + autonomous unstick + Kuma
# heartbeat. Migrated off the workstation 2026-07-09 (was Windows Task
# \QFlix\Hourly Collect, now disabled). Feeds the "QFlix Collect (seedbox)"
# push monitor from the always-on box so a PC-off no longer false-reds the
# public status page. --now activates the hourly schedule.
systemctl --user enable --now qflix-collect.timer
# Entitlement gate — every 15 min at :07/:22/:37/:52 UTC. Report-only until
# BOTH an --execute drop-in and `armed: true` in secrets/members.yaml. Its
# dead-man is the "QFlix Entitlement Gate" self-push monitor, registered in
# lib/kuma.py with a 1h heartbeat override — the 24h standalone default would
# let a 15-minute job be dead for a full day while its monitor sat green.
systemctl --user enable --now manitoba-maint-entitlement.timer
# Page fixer (QFLX-139) - every minute. While its off switch is set it only drops
# new pages and pushes its own "QFlix Page Fixer" heartbeat.
systemctl --user enable --now manitoba-maint-page-fixer.timer
# Boot-time listener snapshot — pulled in by default.target, runs once per boot
# to log TCP-listener occupancy (identifies a port squatter after a reboot; see
# memory qbit-webui-boot-bind-race). Plain `enable` (NOT --now): it's a ~3min
# sampling oneshot, so --now would block this installer; it fires on next boot.
systemctl --user enable manitoba-maint-boot-listeners.service
# The enables above ran with --no-reload (shim at the top of this heredoc);
# this single reload publishes their .wants/ symlinks to the manager (QFLX-48).
systemctl --user daemon-reload
# Restart long-running services so they pick up code/manifest changes
# (enable --now doesn't restart an already-running unit). Window timers
# don't need a restart — next fire uses the latest code.
systemctl --user restart manitoba-maint-webhook.service
systemctl --user restart manitoba-maint-pusher.service
# Settle.
sleep 3
UNITSCRIPT

# ── Step 7c: crontab MAILTO="" (QFLX-71) ────────────────────────────────────
# Cron mails any job's stdout/stderr to the local mailbox, and the box's MTA
# relays it to a dead legacy Ultra.cc address, so each bounce lands back in
# /var/spool/mail where REA reads it as "cron:mail-delivery-failed". Job
# output already goes to durable logs; cron mail is pure noise. Prepended
# once (cron applies an assignment only to the lines AFTER it); a re-run on
# an armed crontab rewrites nothing.
sshm 'crontab -l 2>/dev/null | grep -qx "MAILTO=\"\"" || { (echo "MAILTO=\"\""; crontab -l 2>/dev/null) | crontab -; }'

# ── Step 8: heartbeat cron entry ────────────────────────────────────────────
sshm '(crontab -l 2>/dev/null | grep -v heartbeat-maint-webhook; echo "*/5 * * * * /home/quadstronaut/scripts/ops/heartbeat-maint-webhook.sh") | crontab -'

# ── Step 8b: maint cron jobs declared in manifest/jobs.yaml (QFLX-63) ───────
# Both lines were hand-added on the box and written by no installer, so a
# rebuild dropped them silently. The strings are the box's lines VERBATIM
# (2026-10-21): cron_ensure is a no-op when the exact line is present, so a
# re-run on the live box does not even rewrite the crontab. Schedules mirror
# jobs.yaml cron-listmonk-sync / cron-arr-housekeeping-unstick.
LISTMONK_SYNC_CRON='0 4 * * * /usr/bin/python3 /home/quadstronaut/scripts/ops/listmonk-sync.py >> /home/quadstronaut/.apps/listmonk/logs/sync.log 2>&1'
UNSTICK_CRON='15 * * * * /usr/bin/python3 /home/quadstronaut/scripts/maint/arr-housekeeping.py --unstick >> /home/quadstronaut/.opt/maint/arr-unstick.log 2>&1'
# The redirect targets must exist or cron fails the job before python starts.
sshm 'mkdir -p ~/.apps/listmonk/logs ~/.opt/maint'
cron_ensure_remote listmonk-sync "$LISTMONK_SYNC_CRON" 'listmonk-sync[.]py'
# Match only the --unstick mode: --missing was retired 2026-08-08 and any other
# arr-housekeeping line is not ours to rewrite.
cron_ensure_remote arr-unstick "$UNSTICK_CRON" 'arr-housekeeping[.]py --unstick'

# ── Step 9: install-time smoke ──────────────────────────────────────────────
log_info "running install-time smoke gate"

PASS=0; FAIL=0
gate() {
  local name="$1" status="$2" detail="${3:-}"
  case "$status" in
    pass) printf '✓ %-40s %s\n' "$name" "$detail"; PASS=$((PASS+1)) ;;
    fail) printf '✗ %-40s %s\n' "$name" "$detail"; FAIL=$((FAIL+1)) ;;
  esac
}

# `VAR=$(sshm "... | grep -c ...")` is a `set -e` landmine, and it silently
# disabled every counting gate below. A bare assignment inherits the command
# substitution's exit status, and `grep -c` exits 1 when it counts ZERO. So the
# exact condition each gate exists to catch - a timer that is NOT scheduled -
# terminated the installer AT THE ASSIGNMENT (line 11 sets -euo pipefail) instead
# of reaching the `gate ... fail` branch. Those fail branches were unreachable
# dead code; with `2>/dev/null` also swallowing ssh's stderr the operator got a
# bare rc=1 and no indication which check failed. `remote_count` neutralises the
# status and always echoes an integer, so a missing timer produces a FAIL record.
remote_count() {
  local out
  out=$(sshm "$1" </dev/null 2>/dev/null || true)
  out=$(printf '%s\n' "$out" | tail -1 | tr -d '[:space:]')
  case "$out" in
    '' | *[!0-9]*) printf '0' ;;
    *) printf '%s' "$out" ;;
  esac
}

# Smoke 1: webhook /health returns 200 with body "ok\n" (port 42017 etc.
# can be over-reported as "free" by app-ports while another service is
# already bound; checking the body distinguishes our webhook from an
# intruder).
sleep 2
BODY=$(sshm "curl -sf -m 5 http://127.0.0.1:${WEBHOOK_PORT}/health 2>/dev/null" || echo "")
if [ "$BODY" = "ok" ]; then
  gate "webhook-health" pass "HTTP 200 + body=ok on 127.0.0.1:${WEBHOOK_PORT}"
else
  gate "webhook-health" fail "body='$BODY' (expected 'ok') — port collision? check journalctl --user -u manitoba-maint-webhook"
fi

# Smoke 2: manifest validates on the seedbox
MV=$(sshm "MANITOBA_MANIFEST=~/.opt/maint/apps.yaml ~/bin/manitoba-maint manifest validate 2>&1; echo exit=\$?" 2>/dev/null)
if echo "$MV" | grep -q "exit=0"; then
  gate "manifest-validate" pass
else
  gate "manifest-validate" fail "$(echo "$MV" | tail -2 | head -1)"
fi

# Smoke 3: window timer scheduled (next-fire ≤ 7 days)
TM=$(sshm "systemctl --user list-timers manitoba-maint-window.timer --no-pager 2>/dev/null | grep manitoba-maint-window.timer" </dev/null 2>/dev/null || true)
if [ -n "$TM" ]; then
  gate "window-timer-scheduled" pass "$(echo "$TM" | awk '{print $1, $2, $3}')"
else
  gate "window-timer-scheduled" fail "timer not in systemctl list-timers"
fi

# Smoke 4: window-watchdog timer scheduled
WT=$(remote_count "systemctl --user list-timers manitoba-maint-window-watchdog.timer --no-pager 2>/dev/null | grep -c manitoba-maint-window-watchdog")
if [ "${WT:-0}" -ge 1 ]; then
  gate "watchdog-timer-scheduled" pass
else
  gate "watchdog-timer-scheduled" fail "watchdog timer not scheduled"
fi

# Smoke 5: synthetic POST — unknown monitor round-trips and increments counter.
# Note: `$HOME` inside ssh quoting is local-side here, so use os.path.expanduser
# in the python probe (seedbox-side). Also pass `-n` via redirect </dev/null on
# every sshm call to prevent ssh from consuming the script's stdin.
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
RTRESP=$(sshm "curl -sf -m 5 -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
  --data '{\"monitor\":{\"name\":\"InstallSmokeNonExistent\"},\"heartbeat\":{\"status\":0,\"time\":\"${NOW}\",\"msg\":\"install-smoke\"}}' \
  http://127.0.0.1:${WEBHOOK_PORT}/kuma" </dev/null 2>/dev/null || echo "000")
if [ "$RTRESP" = "200" ]; then
  sleep 1
  STATE_HAS_COUNTER=$(sshm "python3 -c 'import json,os; d=json.load(open(os.path.expanduser(\"~/.opt/maint/state.json\"))); print(d.get(\"unknown_monitors_total\", 0))'" </dev/null 2>/dev/null || echo 0)
  if [ "${STATE_HAS_COUNTER:-0}" -ge 1 ]; then
    gate "synthetic-post-roundtrip" pass "200 + state.json counter=${STATE_HAS_COUNTER}"
  else
    gate "synthetic-post-roundtrip" fail "200 received but state.json counter not incremented (got '$STATE_HAS_COUNTER')"
  fi
else
  gate "synthetic-post-roundtrip" fail "HTTP $RTRESP"
fi

# Smoke 6: heartbeat cron entry present
CR=$(remote_count 'crontab -l 2>/dev/null | grep -c heartbeat-maint-webhook')
if [ "${CR:-0}" -ge 1 ]; then
  gate "heartbeat-cron" pass
else
  gate "heartbeat-cron" fail "cron entry missing"
fi

# Smoke 7: pusher service is running and has logged at least one push attempt.
# Wait up to 10s for the first push cycle log line.
sleep 5
PUSHER_ACTIVE=$(sshm "systemctl --user is-active manitoba-maint-pusher.service 2>/dev/null" 2>/dev/null || echo "unknown")
PUSHER_LOG=$(sshm "journalctl --user -u manitoba-maint-pusher.service --since '2 min ago' --no-pager -q 2>/dev/null | grep -c 'pusher'" 2>/dev/null || echo 0)
if [ "$PUSHER_ACTIVE" = "active" ] && [ "${PUSHER_LOG:-0}" -ge 1 ]; then
  gate "pusher-service-running" pass "active + ${PUSHER_LOG} log lines"
elif [ "$PUSHER_ACTIVE" = "active" ]; then
  gate "pusher-service-running" pass "active (log line count=${PUSHER_LOG:-0}; may not have cycled yet)"
else
  gate "pusher-service-running" fail "state=$PUSHER_ACTIVE logs=${PUSHER_LOG:-0} — check: journalctl --user -u manitoba-maint-pusher.service"
fi

# Smoke 8: kuma drift audit — manifest's kuma_monitor names should all
# resolve to live Kuma monitors (no orphans + no missing).
KUMA_AUDIT=$(sshm "MANITOBA_MANIFEST=~/.opt/maint/apps.yaml ~/bin/manitoba-maint kuma audit 2>&1; echo exit=\$?" </dev/null 2>/dev/null)
if echo "$KUMA_AUDIT" | grep -q "exit=0"; then
  MATCHED=$(echo "$KUMA_AUDIT" | grep -oP 'matched: \K[0-9]+')
  gate "kuma-drift-audit" pass "matched=${MATCHED:-?}"
else
  # Drift is exit 2; unreachable Kuma is exit 3. Surface enough to triage.
  TAIL=$(echo "$KUMA_AUDIT" | tail -5 | tr '\n' ' ' | head -c 120)
  gate "kuma-drift-audit" fail "${TAIL}"
fi

# Smoke 9–12: canary timers scheduled
# Every canary in manifest/apps.yaml must appear here - tests/unit/test_canary_wiring.py
# asserts that, so a new canary cannot ship with a timer nobody checks.
for canary in movie anime mobile-ux vlogs-stall vlogs-time-integrity qbit-stall sab-stall bazarr-ingest tdarr-throttle-integrity tdarr-loopback-bind tdarr-transcode-error tdarr-transcode-stall stream-cap-liveness cron-liveness entitlement-service unstick-rate kometa-libraries stale-log-watchdog kometa-deploy-drift prowlarr-indexer-health prowlarr-app-sync prowlarr-proxy-link-fatal plex-decision-stable-file tautulli-plex-link quota hardlink-integrity library-container-sanity plex-transcoder plex-playback plex-unmatched plex-intro-markers newsletter-digest thread-ceiling tdarr-scanner tdarr-healthcheck ucc-gate-stuck dash-asset-integrity timer-liveness deploy-drift rea-liveness arr-plex-parity seerr-arr-parity seerr-commit-tag kuma-push-stall; do
  CT=$(remote_count "systemctl --user list-timers manitoba-maint-canary-${canary}.timer --no-pager 2>/dev/null | grep -c manitoba-maint-canary-${canary}.timer")
  if [ "${CT:-0}" -ge 1 ]; then
    gate "canary-timer-${canary}" pass "scheduled"
  else
    gate "canary-timer-${canary}" fail "timer not in systemctl list-timers"
  fi

  # A scheduled timer is NOT evidence the canary reports anything. `manitoba-maint
  # canary push <name>` SILENTLY EXITS 0 when its token is absent from
  # ~/secrets/kuma-push-tokens.json, so the unit runs, systemd records success,
  # and Kuma never hears from it -- the monitor then sits DOWN on "No heartbeat
  # in the time window" with zero real coverage.
  #
  # dash-asset-integrity shipped exactly that way on 2026-07-30: the bootstrap
  # hit a create-then-read race, left the key out of the token file, warned, and
  # exited 0. Timer-scheduled and token-present are independent facts and both
  # have to be asserted ON THE BOX, against the file the consumer actually reads.
  TOKPRESENT=$(remote_count "python3 -c \"import json;d=json.load(open('\$HOME/secrets/kuma-push-tokens.json'));print(1 if d.get('canary-${canary}') else 0)\" 2>/dev/null")
  if [ "${TOKPRESENT:-0}" -ge 1 ]; then
    gate "canary-token-${canary}" pass "push token present on box"
  else
    gate "canary-token-${canary}" fail "NO push token — canary would exit 0 and push nothing"
  fi
done

# Smoke 13: weekly arr-audit timer scheduled
AAT=$(remote_count "systemctl --user list-timers manitoba-maint-arr-audit.timer --no-pager 2>/dev/null | grep -c manitoba-maint-arr-audit.timer")
if [ "${AAT:-0}" -ge 1 ]; then
  gate "arr-audit-timer-scheduled" pass
else
  gate "arr-audit-timer-scheduled" fail "weekly arr-audit timer not in systemctl list-timers"
fi

# Smoke 14: UCC upstream-maintenance detect timer scheduled
UDT=$(remote_count "systemctl --user list-timers manitoba-maint-ucc-detect.timer --no-pager 2>/dev/null | grep -c manitoba-maint-ucc-detect.timer")
if [ "${UDT:-0}" -ge 1 ]; then
  gate "ucc-detect-timer-scheduled" pass
else
  gate "ucc-detect-timer-scheduled" fail "ucc-detect timer not in systemctl list-timers"
fi

# Smoke 15: app-backup retention prune timer scheduled
BPT=$(remote_count "systemctl --user list-timers manitoba-maint-backup-prune.timer --no-pager 2>/dev/null | grep -c manitoba-maint-backup-prune.timer")
if [ "${BPT:-0}" -ge 1 ]; then
  gate "backup-prune-timer-scheduled" pass
else
  gate "backup-prune-timer-scheduled" fail "backup-prune timer not in systemctl list-timers"
fi

# Smoke 16 (QFLX-63): the three media janitors and the two maint cron lines.
for t in reaper audio-disposition unknown-codec-stream; do
  JT=$(remote_count "systemctl --user list-timers manitoba-maint-${t}.timer --no-pager 2>/dev/null | grep -c manitoba-maint-${t}.timer")
  if [ "${JT:-0}" -ge 1 ]; then
    gate "${t}-timer-scheduled" pass
  else
    gate "${t}-timer-scheduled" fail "manitoba-maint-${t}.timer not in systemctl list-timers"
  fi
done
for c in 'listmonk-sync[.]py' 'arr-housekeeping[.]py --unstick'; do
  MC=$(remote_count "crontab -l 2>/dev/null | grep -v '^[[:space:]]*#' | grep -cE '$c'")
  if [ "${MC:-0}" -ge 1 ]; then
    gate "cron-${c%%[[]*}" pass
  else
    gate "cron-${c%%[[]*}" fail "no active crontab line matches '$c' (held by a 312 swap?)"
  fi
done

# Smoke 17 (QFLX-139): the page fixer is scheduled and has its heartbeat token.
# Neither the API key nor the claude binary is part of this gate.
PFT=$(remote_count "systemctl --user list-timers manitoba-maint-page-fixer.timer --no-pager 2>/dev/null | grep -c manitoba-maint-page-fixer.timer")
if [ "${PFT:-0}" -ge 1 ]; then
  gate "page-fixer-timer-scheduled" pass
else
  gate "page-fixer-timer-scheduled" fail "manitoba-maint-page-fixer.timer not in systemctl list-timers"
fi
PFK=$(remote_count "python3 -c \"import json;d=json.load(open('\$HOME/secrets/kuma-push-tokens.json'));print(1 if d.get('qflix-page-fixer') else 0)\" 2>/dev/null")
if [ "${PFK:-0}" -ge 1 ]; then
  gate "page-fixer-token" pass "push token present on box"
else
  gate "page-fixer-token" fail "NO push token - the fixer's monitor would sit DOWN"
fi

echo
TOTAL=$((PASS + FAIL))
printf "Install smoke: %d/%d pass\n" "$PASS" "$TOTAL"
[ "$FAIL" = 0 ] || die "install-time smoke failed — see output above"

log_info "Phase 240 complete — maintenance system installed + smoke ${PASS}/${TOTAL}"
