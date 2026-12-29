"""lib/recovery.py — 3-attempt recovery loop with backoff + escalation.

Per-app threading.Lock prevents two concurrent recoveries for the same app.
Never raises — all failure modes collapse into the result dict + a notify.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Optional

from lib import health, kuma, lifecycle, notify, state, suppression
from lib.manifest import App, Manifest

# ---------------------------------------------------------------------------
# State path
# ---------------------------------------------------------------------------

def _state_dir() -> Path:
    env = os.environ.get("MANITOBA_STATE_DIR")
    if env:
        return Path(env)
    return Path.home() / ".opt" / "maint"


_STATE_PATH: Path = _state_dir() / "state.json"

# ---------------------------------------------------------------------------
# Per-app lock registry
# ---------------------------------------------------------------------------

_locks: dict[str, threading.Lock] = {}
_locks_mutex: threading.Lock = threading.Lock()

_LOCK_ACQUIRE_TIMEOUT_S: float = 120.0


def _get_lock(app_name: str) -> threading.Lock:
    with _locks_mutex:
        if app_name not in _locks:
            _locks[app_name] = threading.Lock()
        return _locks[app_name]


# ---------------------------------------------------------------------------
# Async fire-and-forget trigger (called from pusher when health probe fails)
# ---------------------------------------------------------------------------

# Cap parallel recoveries: at most 5 apps recovering at once.
_RECOVERY_SEMAPHORE = threading.BoundedSemaphore(5)

# Tracks app_names currently in a recovery thread, so the pusher doesn't
# fire a second recovery while the first is still running its 3-attempt loop.
_in_flight: set[str] = set()
_in_flight_mutex = threading.Lock()

# Apps whose 3-attempt loop has exhausted, mapped to the monotonic clock
# reading when they were marked. trigger_async returns "permanently_failed"
# for these — but only until _PERMANENT_FAILURE_REARM_S has elapsed, after
# which the latch AUTO-RE-ARMS (the mark is dropped) so one more recovery
# attempt fires. Without the re-arm, a transient root cause that clears just
# after the 3-attempt window leaves the app dead until an operator intervenes:
# the 2026-07-08 qBittorrent incident, where a boot-time squatter held the
# WebUI port through all 3 attempts, released it minutes later, but the latch
# never lifted (it only cleared on a successful probe — which could not happen
# without a restart). A successful probe still clears the mark immediately via
# the pusher's clear_permanent_failure(). The mark also stops the pusher from
# re-firing trigger_async every 60s and exhausting the semaphore.
_permanently_failed: dict[str, float] = {}
_permanently_failed_mutex = threading.Lock()

# How long a permanent-failure latch holds before auto-re-arming for one more
# recovery attempt. Long enough to avoid restart-thrash on a genuinely dead app
# (the pusher probes every ~60s), short enough that a cleared transient recovers
# without operator action. Env-overridable for tuning and tests.
_PERMANENT_FAILURE_REARM_S: float = float(
    os.environ.get("MANITOBA_PERMANENT_FAILURE_REARM_S", "900")
)


def clear_permanent_failure(app_name: str) -> None:
    """Drop `app_name`'s permanent-failure mark so the pusher can retry
    recovery on the next outage. Called by pusher on probe success."""
    with _permanently_failed_mutex:
        _permanently_failed.pop(app_name, None)


def is_permanently_failed(app_name: str) -> bool:
    """True while `app_name` is latched permanently-failed. The latch auto-
    re-arms after _PERMANENT_FAILURE_REARM_S: once that long has passed since
    the mark, drop it and report False so the caller attempts recovery again."""
    with _permanently_failed_mutex:
        marked_at = _permanently_failed.get(app_name)
        if marked_at is None:
            return False
        if (time.monotonic() - marked_at) >= _PERMANENT_FAILURE_REARM_S:
            del _permanently_failed[app_name]
            return False
        return True


def _mark_permanently_failed(app_name: str) -> None:
    with _permanently_failed_mutex:
        _permanently_failed[app_name] = time.monotonic()


# ---------------------------------------------------------------------------
# Escalation-page cooldown
# ---------------------------------------------------------------------------
# The latch above auto-re-arms every _PERMANENT_FAILURE_REARM_S so a transient
# root cause can still recover unattended. That is right, and it stays. What was
# wrong until 2026-09-02 is that each re-arm re-ran the 3-attempt loop and ended
# it with a fresh error-level operator page: 900s latch + ~180s loop = one
# identical "✗ plex could not be started — operator needed" every ~18 minutes,
# forever. The Plex container was removed out from under UCC at 07:45Z and the
# unchanged fault produced 33 Discord pings in ten hours, which is how a channel
# gets muted and how the NEXT real alert goes unread.
#
# Retrying is not the bug. Re-PAGING is. So the loop keeps its cadence and the
# page gets its own clock, kept in a small ledger beside state.json.
#
# WALL-CLOCK IN A FILE, not monotonic in memory: manitoba-maint restarts (deploy,
# upgrade, OOM) and an in-memory cooldown would reset with it — the storm would
# come straight back on the first restart, which is exactly when an operator is
# least able to tell a new fault from an old one. The ledger is separate from
# state.json because state.record() REPLACES the per-app entry wholesale (only
# version/previous_version are carried forward, QFLX-78), so a
# field parked there would be wiped by the very next record() call.
_ESCALATION_PAGE_LEDGER: Path = _state_dir() / "escalation-pages.json"

# How long one app's terminal "operator needed" page silences its own repeats.
# A day: long enough that a dead app is one line in the channel, short enough
# that a fault still broken tomorrow is re-surfaced rather than forgotten.
# Silence-forever would be the opposite failure to the one this fixes.
_ESCALATION_PAGE_COOLDOWN_S: float = float(
    os.environ.get("MANITOBA_ESCALATION_PAGE_COOLDOWN_S", str(24 * 3600))
)


def _read_escalation_ledger() -> dict:
    """Ledger as {app_name: unix_ts_of_last_page}. Corrupt/missing reads as
    empty — see _escalation_page_due for why that direction is the safe one."""
    try:
        with _ESCALATION_PAGE_LEDGER.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _escalation_page_due(app_name: str) -> bool:
    """True if `app_name`'s terminal escalation should actually ping the
    operator now. Stamps the ledger when it returns True, so the caller pages
    exactly once per cooldown.

    FAILS OPEN. Every error path here — unreadable ledger, unwritable state
    dir, garbage JSON — returns True and pages. A bug in the noise suppressor
    must never be able to swallow "your media server is down"; the worst case
    of failing open is the storm we already had, the worst case of failing
    closed is silence nobody notices."""
    try:
        now = time.time()
        ledger = _read_escalation_ledger()
        last = ledger.get(app_name)
        if isinstance(last, (int, float)) and 0 < (now - last) < _ESCALATION_PAGE_COOLDOWN_S:
            return False
        ledger[app_name] = now
        _write_escalation_ledger(ledger)
        return True
    except Exception as _exc:
        sys.stderr.write(
            "recovery.py: escalation-page cooldown check failed, paging anyway: "
            + repr(_exc) + "\n")
        return True


def _write_escalation_ledger(ledger: dict) -> None:
    _ESCALATION_PAGE_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    tmp = _ESCALATION_PAGE_LEDGER.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(ledger, fh, indent=2)
    os.replace(tmp, _ESCALATION_PAGE_LEDGER)


def clear_escalation_page(app_name: str) -> None:
    """Drop `app_name`'s page stamp so the NEXT outage pages immediately.

    The cooldown is per-OUTAGE, not per-wall-clock-day: an app that fails,
    recovers, and fails again an hour later is news both times. Called by the
    pusher on every successful probe, alongside clear_permanent_failure."""
    try:
        ledger = _read_escalation_ledger()
        if ledger.pop(app_name, None) is not None:
            _write_escalation_ledger(ledger)
    except Exception:
        pass


# Events in state.json whose presence means the app's last recorded outcome was
# a failure or a degraded half-state. reconcile_healthy() clears these once the
# pusher's own probe confirms the app is actually up again.
_FAILURE_EVENTS = frozenset({
    "failed", "auto_downgrade_failed", "healthy_locally_kuma_down",
    "crash_looping",
})


def reconcile_healthy(app_name: str) -> bool:
    """Reconcile a stale failure record when the pusher observes an app HEALTHY.

    An app can recover OUT OF BAND — the qBittorrent boot-bind-race healer, a
    UCC auto-restart, or an operator `app-* restart` — without the maint
    recovery loop ever running. In that case state.json's last event stays
    `failed`/`down` forever (the 2026-07-08 qBittorrent record was still `failed`
    at the 2026-07-27 audit, ~19 days stale). When the pusher's own probe says
    the app is up, write a one-time reconciliation event so `last_recovery`
    stops surfacing a phantom failure. Best-effort; never raises. Returns True
    iff it wrote a reconciliation event."""
    try:
        data = state.read(_STATE_PATH)
        entry = data.get("apps", {}).get(app_name)
        if not entry:
            return False
        stale = (entry.get("final_health") == "down"
                 or entry.get("event") in _FAILURE_EVENTS)
        if not stale:
            return False
        state.record(_STATE_PATH, app_name,
                     event="reconciled_healthy", attempts=0,
                     final_health="ok", kuma_status="up")
        return True
    except Exception:
        return False


def _is_recoverable(app: App) -> bool:
    """Library apps have no service. Cron apps with a `unit:` field can be
    re-invoked via systemctl start --wait on their .service — see
    lifecycle._cron_start_service. Cron entries lacking a unit (pure crontab
    one-liners) still can't be auto-recovered from here."""
    if app.class_ in {"ucc", "systemd"}:
        return True
    if app.class_ == "cron" and app.raw.get("unit"):
        return True
    return False


# ---------------------------------------------------------------------------
# Start grace (QFLX-138)
# ---------------------------------------------------------------------------
# A cold start (provider resume, everything boots at once) can take longer than
# the whole restart loop, and restarting a booting app only starts it over.

_DEFAULT_START_GRACE_S = 600.0
_START_RECHECK_S = 15.0


def _start_grace_s(app: App) -> float:
    return float(app.raw.get("start_grace_s",
                             app.defaults.get("start_grace_s", _DEFAULT_START_GRACE_S)))


def _still_starting(app: App) -> bool:
    """True while the unit is up, never auto-restarted and younger than its
    grace. Unknown age is False: recover, as before."""
    try:
        grace = _start_grace_s(app)
        if grace <= 0:
            return False
        age = lifecycle.start_age_s(app)
    except Exception as exc:
        sys.stderr.write(f"recovery.py: start-grace check failed for {app.name}, "
                         f"recovering without a grace: {exc!r}\n")
        return False
    return age is not None and age < grace


def _probe_after_restart(app: App, restarted_at: float) -> health.HealthResult:
    """Probe, and keep probing while the app is still starting. The deadline
    counts from our restart, so an outside restarter that keeps resetting the
    unit age cannot hold this recovery open."""
    deadline = restarted_at + _start_grace_s(app)
    hr = health.probe(app)
    while not hr.ok:
        left = deadline - time.monotonic()
        if left <= 0 or not _still_starting(app):
            break
        time.sleep(min(_START_RECHECK_S, left))
        hr = health.probe(app)
    return hr


def trigger_async(app: App, *, manifest: Optional[Manifest] = None) -> str:
    """Fire-and-forget recovery for `app` if not already running.

    Returns one of:
      - "started"             — recovery thread spawned (it does nothing for
        a unit still inside its start grace, QFLX-138)
      - "already_running"     — recovery for this app is in flight
      - "cap_exceeded"        — global semaphore full; skipped
      - "not_recoverable"     — class can't be auto-recovered (library/cron)
      - "parked"              — manifest marks app as intentionally stopped
      - "paused"              — app is inside its declared pause_window (fair-use
        quiet hours); intentionally down right now, so do NOT revive it. Covers
        EVERY recovery entry point (pusher, deep_check, kuma webhook) at the
        chokepoint, not just the pusher's push-up branch.
      - "suppressed"          — suppression.recovery_suppressed(app): the app is
        in the push-suppress registry (knowingly down, e.g. a pending-swap app
        whose UCC container must stay dormant -- I-9 "nothing wakes a dormant
        app") or UCC maintenance gates its `app-* start`. Checked HERE, not just
        in the pusher, so deep_check / the webhook / any future caller cannot
        restart it either (QFLX-64). The pusher keeps its own earlier check for
        its richer Kuma msg; this one is the backstop.
      - "permanently_failed"  — prior 3-attempt loop exhausted; caller must
        clear_permanent_failure() once the probe self-recovers

    Never blocks. Safe to call on every push cycle.
    """
    if getattr(app, "parked", False):
        return "parked"
    if suppression.in_pause_window(app):
        return "paused"
    # Fails OPEN (False on any error) inside recovery_suppressed, so a corrupt
    # registry never silences recovery of a genuinely-down app.
    if suppression.recovery_suppressed(app):
        return "suppressed"
    if not _is_recoverable(app):
        return "not_recoverable"
    if is_permanently_failed(app.name):
        return "permanently_failed"

    with _in_flight_mutex:
        if app.name in _in_flight:
            return "already_running"
        # Bind the semaphore ONCE and release that same object below. Reading
        # the module global again at release time is an asymmetric
        # acquire/release: if anything rebinds _RECOVERY_SEMAPHORE while this
        # worker is in flight, the worker releases a semaphore it never
        # acquired and BoundedSemaphore raises "released too many times".
        # test_kuma.py swaps it for a size-1 semaphore and restores it in a
        # finally, which raced this worker and made the suite fail roughly 1 run
        # in 3 -- a flaky gate is an unreliable gate.
        sem = _RECOVERY_SEMAPHORE
        if not sem.acquire(blocking=False):
            return "cap_exceeded"
        _in_flight.add(app.name)

    def _worker():
        try:
            # QFLX-138: still booting -> no restart, latch or page. Checked in
            # the worker because it shells out and this function never blocks.
            if _still_starting(app):
                return
            result = run(app.name, manifest=manifest)
            # If the 3-attempt loop exhausted without recovery, stop the
            # pusher from re-firing every 60s. The mark is cleared by the
            # pusher on the next successful probe via clear_permanent_failure.
            # Defensive: tests may mock run() to return None — treat that as
            # "no permanent failure" rather than crashing the worker thread.
            if isinstance(result, dict) and result.get("event") in (
                "failed", "auto_downgrade_failed"
            ):
                _mark_permanently_failed(app.name)
        except Exception as exc:
            sys.stderr.write(f"recovery thread crashed for {app.name}: {exc}\n")
        finally:
            with _in_flight_mutex:
                _in_flight.discard(app.name)
            sem.release()   # the SAME object acquired above — see the note there

    threading.Thread(target=_worker, daemon=True).start()
    return "started"


# ---------------------------------------------------------------------------
# Manifest loading
# ---------------------------------------------------------------------------

def _load_default_manifest() -> Manifest:
    from lib import manifest as manifest_mod
    manifest_path = os.environ.get(
        "MANITOBA_MANIFEST_PATH",
        str(Path.home() / ".opt" / "maint" / "apps.yaml"),
    )
    return manifest_mod.load(manifest_path)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run(app_name: str, *, manifest: Optional[Manifest] = None) -> dict:
    """Execute the 3-attempt recovery flow for `app_name`.

    Returns a dict:
      {"app": app_name, "event": str, "attempts": int,
       "final_health": str, "kuma_status": str}

    Always writes outcome to state via state.record().
    Always notifies via notify.notify().
    Never raises.

    Deliberately UNGATED by suppression: this is the raw loop that
    trigger_async's worker runs after the gate, and the operator's explicit
    `manitoba-maint recover <app> --force`. Automatic callers must go through
    trigger_async; the manual CLI gates itself (cli._cmd_recover, QFLX-64).
    """
    if manifest is None:
        try:
            manifest = _load_default_manifest()
        except Exception as exc:
            _emit("unknown_app", app_name, 0, "unknown", "unknown",
                  f"manifest load failed: {exc}", "warning")
            return _result(app_name, "unknown_app", 0, "unknown", "unknown")

    # Resolve app
    try:
        app = manifest.app(app_name)
    except KeyError:
        msg = f"Recovery requested for unknown app '{app_name}' — not in manifest"
        _emit("unknown_app", app_name, 0, "unknown", "unknown", msg, "warning")
        return _result(app_name, "unknown_app", 0, "unknown", "unknown")

    # Per-app lock
    lock = _get_lock(app_name)
    acquired = lock.acquire(timeout=_LOCK_ACQUIRE_TIMEOUT_S)
    if not acquired:
        msg = f"Recovery for '{app_name}' already in progress — dropping duplicate"
        notify.notify(msg, "warning", source=_page_source(app_name))
        return _result(app_name, "duplicate_recovery_dropped", 0, "unknown", "unknown")

    try:
        return _recovery_loop(app)
    finally:
        lock.release()


def _recovery_loop(app: App) -> dict:
    app_name = app.name
    # Per-app override (App.raw, the manifest entry) wins over the global
    # `defaults` block. Lets a slow-booting app widen its probe window so the
    # loop catches the boot instead of false-firing "could not be started":
    # victorialogs opens 86 partitions in ~48s clean / >150s after unclean-
    # shutdown debris, well past the default [10,30,60] horizon (~100s).
    attempts_max = int(app.raw.get("recovery_attempts",
                                   app.defaults.get("recovery_attempts", 3)))
    backoff = list(app.raw.get("recovery_backoff_s",
                               app.defaults.get("recovery_backoff_s", [10, 30, 60])))
    recheck_delay = int(app.raw.get("kuma_recheck_delay_s",
                                    app.defaults.get("kuma_recheck_delay_s", 90)))

    for attempt in range(1, attempts_max + 1):
        # restart, not start: an app whose process is alive but whose service
        # is degraded (qBittorrent whose WebUI lost the boot-time port-bind
        # race but whose process still runs) is a NO-OP under `start` — the
        # ucc/systemd manager reports it "already running" and does nothing, so
        # the health probe keeps failing through every attempt and the app is
        # wrongly escalated to permanently-failed. restart stop→starts it,
        # rebinding the port. For a genuinely-down app, restart == start.
        # (2026-07-08 qBittorrent WebUI incident.)
        restarted_at = time.monotonic()
        lr = lifecycle.restart(app)

        # UCC retires old app builds by gating start/restart behind a CP
        # "Upgrade & Repair". Retrying is pointless and the generic "operator
        # needed" page hides the one-line remedy (postgres sat down 2 days,
        # 2026-10-01, taking listmonk with it). Page the remedy and stop.
        if _is_ucc_older_build(lr):
            slug = app.raw.get("ucc_slug") or app_name
            msg = (
                f"✗ {app_name}: UCC retired this build, start/restart gated —"
                f" run 'Upgrade & Repair' in UCP or `~/bin/appctl upgrade {app_name}`"
                f" (pass -p <current password> for DB apps or it rotates)"
            )
            _emit("failed", app_name, attempt, "down", "n/a", msg, "error",
                  page_once=True)
            return _result(app_name, "failed", attempt, "down", "n/a")

        # Ultra.cc appmanager's `docker inspect` hangs on a wedged container
        # (2026-10-05 sonarr). Only Ultra.cc support can fix it; retries just
        # burn minutes. Page the remedy once (24h ledger) and stop.
        if _is_wedged_container(lr):
            msg = (
                f"✗ {app_name} container wedged (Ultra.cc appmanager docker"
                f" inspect timeout) — open an Ultra.cc ticket; retries skipped"
            )
            _emit("failed", app_name, attempt, "down", "n/a", msg, "error",
                  page_once=True)
            return _result(app_name, "failed", attempt, "down", "n/a")

        # Backoff before probing
        sleep_s = backoff[attempt - 1] if attempt - 1 < len(backoff) else backoff[-1]
        time.sleep(sleep_s)

        hr = _probe_after_restart(app, restarted_at)
        if hr.ok:
            # Local health OK
            if app.kuma_monitor is None:
                msg = f"✓ {app_name} recovered after {attempt} attempt(s)"
                _emit("recovered", app_name, attempt, "ok", "n/a", msg, "info")
                return _result(app_name, "recovered", attempt, "ok", "n/a")

            # Wait for Kuma to re-probe
            time.sleep(recheck_delay)
            kstatus = kuma.monitor_status(app.kuma_monitor)

            if kstatus == "up":
                msg = f"✓ {app_name} recovered after {attempt} attempt(s)"
                _emit("recovered", app_name, attempt, "ok", kstatus, msg, "info")
                return _result(app_name, "recovered", attempt, "ok", kstatus)

            # QFLX-71: before blaming Kuma, prove the app is STILL up. A
            # crash-looping app passes the first probe (caught in its brief
            # up-window after the restart) and is dead again by the time
            # Kuma is read; Kuma is then right and "routing/auth" is a lie
            # that re-pages every cycle. Evidence = systemd counted its own
            # restarts since ours, or the local probe now fails.
            restarts = lifecycle.auto_restarts(app)
            reprobe = health.probe(app)
            if (restarts or 0) > 0 or not reprobe.ok:
                # QFLX-78: a bad upgrade that answers once and then dies is the
                # textbook crash loop, and it used to return here without ever
                # trying the rollback the exhausted-attempts path gets. Same
                # one-shot downgrade; None (no previous_version, UCC) falls
                # through to the crash-loop page unchanged.
                auto_down = _attempt_auto_downgrade(app, attempt)
                if auto_down is not None:
                    return auto_down
                unit = app.raw.get("unit") or app_name
                seen = (f"{restarts} auto-restart(s)" if restarts
                        else "local probe failed again")
                msg = (
                    f"✗ {app_name} crash-looping: up right after restart, then"
                    f" died ({seen} within ~{recheck_delay}s) — read its log"
                    f" (journalctl --user -u {unit}); not a Kuma issue"
                )
                # page_once: the pusher re-triggers recovery every cycle; one
                # page per cooldown, the state record still lands each time.
                _emit("crash_looping", app_name, attempt, "down", kstatus, msg,
                      "error", page_once=True)
                return _result(app_name, "crash_looping", attempt, "down", kstatus)
            else:
                msg = (
                    f"⚠ {app_name} healthy locally but Kuma reports {kstatus} "
                    f"— likely routing/auth issue"
                )
                _emit("healthy_locally_kuma_down", app_name, attempt, "ok",
                      kstatus, msg, "warning")
                return _result(app_name, "healthy_locally_kuma_down", attempt, "ok", kstatus)

    # All attempts exhausted — try auto-downgrade once before escalating
    auto_down = _attempt_auto_downgrade(app, attempts_max)
    if auto_down is not None:
        return auto_down

    msg = (
        f"✗ {app_name} could not be started after {attempts_max} attempts"
        f" — operator needed"
    )
    # page_once: the loop re-runs every latch re-arm; the operator hears once.
    _emit("failed", app_name, attempts_max, "down", "n/a", msg, "error",
          page_once=True)
    return _result(app_name, "failed", attempts_max, "down", "n/a")


_UCC_OLDER_BUILD_TELL = "older build"

# Wedged-container signatures in `app-<slug> <verb>` output. lifecycle keeps
# only the last 200 chars of each stream, so the traceback's final line
# (sh.TimeoutException) is the one that reliably survives.
_WEDGED_TELLS = (
    "sh.timeoutexception",
    "exited with error: 999",
    "guard_container_action",
)


def _is_wedged_container(lr) -> bool:
    """True when the UCC CLI died inside appmanager's docker inspect timeout."""
    if lr is None or getattr(lr, "ok", True):
        return False
    text = f"{getattr(lr, 'stdout', '')}\n{getattr(lr, 'stderr', '')}".lower()
    return any(t in text for t in _WEDGED_TELLS)


def _is_ucc_older_build(lr) -> bool:
    """True when the UCC CLI refused the verb because the app build is retired.
    UCC answers on stdout as JSON ({"result": false, "data": {"message":
    "This app is running an older build. Please run 'Upgrade & Repair'..."}})
    with a nonzero exit, so check both streams."""
    if lr is None or getattr(lr, "ok", True):
        return False
    text = f"{getattr(lr, 'stdout', '')}\n{getattr(lr, 'stderr', '')}".lower()
    return _UCC_OLDER_BUILD_TELL in text and "upgrade" in text


def _attempt_auto_downgrade(app: App, attempts: int) -> Optional[dict]:
    """Try one auto-downgrade to state.previous_version.

    Returns a result dict if a downgrade was attempted (success or failure),
    None if no previous_version was recorded (recovery falls through to the
    normal "operator needed" notification).
    """
    try:
        data = state.read(_STATE_PATH)
        entry = data.get("apps", {}).get(app.name, {})
        previous_version = entry.get("previous_version")
    except Exception:
        previous_version = None

    if not previous_version or not isinstance(previous_version, str):
        return None

    # Library/cron/systemd can downgrade. UCC class returns "not supported"
    # from lifecycle.downgrade — fall through to operator-needed in that case.
    if app.class_ == "ucc":
        return None

    try:
        result = lifecycle.downgrade(app, previous_version)
    except Exception as exc:
        msg = (
            f"✗ {app.name} auto-downgrade to {previous_version} failed "
            f"with exception: {exc} — operator needed"
        )
        _emit("auto_downgrade_failed", app.name, attempts, "down", "n/a",
              msg, "error", page_once=True)
        return _result(app.name, "auto_downgrade_failed", attempts, "down", "n/a")

    if result.ok:
        msg = (
            f"⚠ {app.name} auto-downgraded to {previous_version} after "
            f"{attempts} restart failures — operator review recommended"
        )
        _emit("auto_downgraded", app.name, attempts, "ok", "n/a",
              msg, "warning")
        return _result(app.name, "auto_downgraded", attempts, "ok", "n/a")

    msg = (
        f"✗ {app.name} auto-downgrade to {previous_version} failed: "
        f"{result.reason} — operator needed"
    )
    _emit("auto_downgrade_failed", app.name, attempts, "down", "n/a",
          msg, "error", page_once=True)
    return _result(app.name, "auto_downgrade_failed", attempts, "down", "n/a")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _result(app_name: str, event: str, attempts: int,
            final_health: str, kuma_status: str) -> dict:
    return {
        "app": app_name,
        "event": event,
        "attempts": attempts,
        "final_health": final_health,
        "kuma_status": kuma_status,
    }


def _page_source(app_name: str) -> str:
    """QFLX-123: a recovery message pages under its app's Kuma monitor, so it
    reaches Discord iff that monitor is member-facing (manifest `paging:`).
    Falls back to the app name, which matches no monitor and so stays quiet -
    an unknown app is not a member-facing one."""
    try:
        from lib import paging  # noqa: PLC0415
        return paging.monitor_for_app(app_name) or app_name
    except Exception:  # noqa: BLE001
        return app_name


def _emit(event: str, app_name: str, attempts: int,
          final_health: str, kuma_status: str,
          message: str, level: str, *, page_once: bool = False) -> None:
    """Record the outcome, then tell the operator.

    `page_once=True` routes the notify through the escalation-page cooldown:
    the state record ALWAYS lands (state.json is the durable audit trail the
    runbook reads), only the Discord ping is rate-limited. A suppressed page
    still writes a stderr line, so a cooldown that starts eating real alerts
    is visible in journald rather than silent."""
    notify_operator = True
    if page_once and not _escalation_page_due(app_name):
        notify_operator = False
        sys.stderr.write(
            f"[recovery] {app_name}: escalation page suppressed "
            f"(already paged within {int(_ESCALATION_PAGE_COOLDOWN_S)}s) — {message}\n")
    try:
        state.record(
            _STATE_PATH,
            app_name,
            event=event,
            attempts=attempts,
            final_health=final_health,
            kuma_status=kuma_status,
        )
    except Exception as _exc:
        sys.stderr.write("recovery.py: STATE RECORD of recovery outcome failed (best-effort, continuing): "
                         + repr(_exc) + "\n")
    if not notify_operator:
        return
    try:
        notify.notify(message, level, source=_page_source(app_name))
    except Exception as _exc:
        sys.stderr.write("recovery.py: OPERATOR NOTIFY of recovery outcome failed - nobody was told: "
                         + repr(_exc) + "\n")
