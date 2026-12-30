"""lib/pusher.py — Kuma push-loop service.

Probes every app in the manifest that has a push token via lib/health.py
and POSTs the result to Kuma's /api/push/<token> endpoint.

This inverts the normal Kuma pull model because Kuma runs in its own
network namespace on Ultra.cc and cannot reach apps bound to host loopback.
The pusher runs in the host netns where it can reach 127.0.0.1:<port>.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import requests

from lib import dormant_stop as dormant_mod
from lib import fleet as fleet_mod
from lib import health as health_mod
from lib import kuma as kuma_mod
from lib import manifest as manifest_mod
from lib import notify as notify_mod
from lib import recovery as recovery_mod
from lib import runtime_parity as parity_mod
from lib import suppression as suppression_mod

log = logging.getLogger(__name__)


# Auto-heal trigger threshold: number of CONSECUTIVE failed health probes
# before the pusher invokes recovery.trigger_async. With pusher's 60s cycle,
# the default 3 strikes = ~180s of sustained failure before any restart fires
# — keeps transient blips from triggering recovery flapping.
# Override via env: MANITOBA_AUTOHEAL_STRIKES.
_STRIKE_THRESHOLD = int(os.environ.get("MANITOBA_AUTOHEAL_STRIKES", "3"))

# Per-app consecutive-failure counter. Module-level so it survives across
# push_once() calls within the same `serve()` loop. Resets on success.
_consecutive_failures: dict[str, int] = {}

# Kuma push-endpoint timeout + retry. Kuma's /api/push endpoint intermittently
# stalls >5s under SQLite/retention load (observed: sporadic bursts of "Read
# timed out" across whatever apps are pushed during the stall, while the
# endpoint is sub-10ms between bursts). The original 5s/no-retry dropped those
# heartbeats, making healthy monitors flap DOWN. A 15s timeout absorbs the
# common stall and one retry recovers a transient one. Override via env.
_PUSH_TIMEOUT_S = float(os.environ.get("MANITOBA_KUMA_PUSH_TIMEOUT", "15"))
_PUSH_RETRIES = int(os.environ.get("MANITOBA_KUMA_PUSH_RETRIES", "1"))

# QFLX-104 stall breaker. Kuma's built-in clear-old-data job (cron
# `14 03 * * *`, container-local = 02:14 UTC in winter) blocks /api/push for
# ~70s every night. Before this breaker, the cycle pushed apps one after
# another, so a stalled Kuma cost 2 x 15s PER APP: Sonarr and Sonarr2 (first
# in the manifest) burned 60s, everyone after them was pushed >90s after their
# previous beat, and ~32 monitors flipped DOWN at once. Now the first push to
# exhaust its retries trips the breaker; every later push in this cycle (and
# in later cycles, until Kuma answers) is DEFERRED with no network call, so
# probes, strikes and auto-heal keep their normal cadence. serve() re-probes
# Kuma every _STALL_RECHECK_S and flushes the deferred pushes the moment it
# answers, so the silence Kuma sees is the stall itself, not stall + backlog.
_STALL_RECHECK_S = float(os.environ.get("MANITOBA_KUMA_STALL_RECHECK", "5"))
_STALL_LEDGER_NAME = "kuma-push-stalls.jsonl"


class KumaStalled(Exception):
    """Raised by _push_get instead of a network call while the breaker is
    open. The push was queued, not lost: _flush_deferred() delivers it."""


class _Breaker:
    """Per-process breaker state. Module-level so it survives across cycles;
    tests reset it with reset_breaker()."""

    def __init__(self) -> None:
        self.opened_at: Optional[float] = None   # wall clock of the hung request's start
        # token -> (label, params). Latest push per token wins: a monitor only
        # needs its newest status, and Kuma treats any push as a heartbeat.
        self.deferred: dict[str, tuple[str, dict]] = {}

    @property
    def is_open(self) -> bool:
        return self.opened_at is not None


_breaker = _Breaker()


def reset_breaker() -> None:
    """Close the breaker and drop deferred pushes. For tests."""
    global _breaker
    _breaker = _Breaker()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat().replace("+00:00", "Z")


def _stall_ledger_path() -> Path:
    # Lazy, not at import: tests isolate MANITOBA_STATE_DIR after import.
    base = os.environ.get("MANITOBA_STATE_DIR")
    root = Path(base) if base else Path.home() / ".opt" / "maint"
    return root / _STALL_LEDGER_NAME


def _record_stall(event: dict) -> None:
    """Append one JSON line to the stall ledger, read by the kuma-push-stall
    canary. Single writer (this process), append-only, so no lock. Never
    raises: losing a ledger line must not cost a heartbeat."""
    try:
        path = _stall_ledger_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
    except Exception as exc:
        log.warning("kuma stall ledger write failed: %s", exc)


def _push_get(kuma_url: str, token: str, params: dict, *, label: str = "?"):
    """GET Kuma's /api/push/<token> with a bounded timeout + retry on read
    timeout only. A timeout means Kuma is briefly slow (retry delivers the
    heartbeat); a ConnectionError means Kuma is actually down (fail fast, no
    retry — retrying a refused socket just wastes a cycle). Returns the
    Response; re-raises the timeout if all attempts are exhausted, after
    tripping the stall breaker. While the breaker is open, queues the push and
    raises KumaStalled without touching the network."""
    if _breaker.is_open:
        _breaker.deferred[token] = (label, dict(params))
        raise KumaStalled(f"kuma push deferred (stalled since {_iso(_breaker.opened_at)})")
    url = f"{kuma_url}/api/push/{token}"
    started = time.time()
    for attempt in range(_PUSH_RETRIES + 1):
        try:
            resp = requests.get(url, params=params, timeout=_PUSH_TIMEOUT_S)
            _note_push_answer(token, resp)
            return resp
        except requests.Timeout as exc:
            if attempt < _PUSH_RETRIES:
                log.warning("push timeout (attempt %d/%d), retrying: %s",
                            attempt + 1, _PUSH_RETRIES + 1, exc)
                continue
            # Retries exhausted: Kuma is stalled, not blipping. Trip, and queue
            # this push too so it is delivered on recovery rather than dropped.
            _breaker.opened_at = started
            _breaker.deferred[token] = (label, dict(params))
            log.warning("kuma push breaker OPEN (%s timed out %d time(s)); "
                        "deferring pushes until Kuma answers", label, _PUSH_RETRIES + 1)
            _record_stall({"event": "open", "at": _iso(started)})
            raise


def _flush_deferred(kuma_url: str) -> bool:
    """Probe Kuma with ONE deferred push (single attempt, no retry). If Kuma
    answers, close the breaker, record the stall, and deliver the rest.
    Returns True when the breaker is closed afterwards."""
    if not _breaker.is_open:
        return True
    if not _breaker.deferred:
        # Nothing to probe with; let the next cycle's first push test Kuma.
        _breaker.opened_at = None
        return True
    token, (label, params) = next(iter(_breaker.deferred.items()))
    try:
        resp = requests.get(f"{kuma_url}/api/push/{token}", params=params,
                            timeout=_PUSH_TIMEOUT_S)
        _note_push_answer(token, resp)
    except Exception as exc:
        log.info("kuma still stalled (probe via %s: %s)", label, exc)
        return False
    now = time.time()
    opened_at = _breaker.opened_at
    pending = list(_breaker.deferred.items())[1:]
    _breaker.opened_at = None
    _breaker.deferred = {}
    seconds = round(now - opened_at, 1)
    log.warning("kuma push breaker CLOSED after %.1fs; flushing %d deferred push(es)",
                seconds, len(pending) + 1)
    _record_stall({"event": "close", "at": _iso(now), "opened_at": _iso(opened_at),
                   "seconds": seconds, "deferred": len(pending) + 1})
    for tok, (lbl, prm) in pending:
        try:
            _push_get(kuma_url, tok, prm, label=lbl)
        except KumaStalled:
            continue  # re-tripped mid-flush; already re-queued by _push_get
        except Exception as exc:
            log.warning("deferred push %s failed: %s", lbl, exc)
    return not _breaker.is_open


# QFLX-129 status-page self-heal. Uptime Kuma is a provider-managed container
# that nothing else restarts: after the unplanned host reboot of 2026-12-03 it
# stayed down until an operator restarted it by hand, and every push monitor
# was blind for 16 minutes. When Kuma has been unreachable for
# _KUMA_HEAL_AFTER_S the pusher now runs the host policy's status-page restart
# (lib/hostpolicy: the provider command lives there, not here), in a thread so a
# slow provider command never delays probes, and at most once per
# _KUMA_HEAL_COOLDOWN_S (a restart on a box still booting can fail; the next
# attempt gets a calmer box). Set MANITOBA_KUMA_HEAL_AFTER=0 to switch it off.
_KUMA_HEAL_AFTER_S = float(os.environ.get("MANITOBA_KUMA_HEAL_AFTER", "180"))
_KUMA_HEAL_COOLDOWN_S = float(os.environ.get("MANITOBA_KUMA_HEAL_COOLDOWN", "300"))
_KUMA_HEAL_TIMEOUT_S = float(os.environ.get("MANITOBA_KUMA_HEAL_TIMEOUT", "180"))

# QFLX-138: Kuma answers, but a stuck statistics row rejects every push of one
# monitor. Same restart, longer cooldown. Any other rejection (unknown token)
# is not Kuma's fault and never restarts it.
_KUMA_WEDGE_COOLDOWN_S = float(os.environ.get("MANITOBA_KUMA_WEDGE_COOLDOWN", "1800"))
_WEDGE_ERROR = "constraint failed: stat_"


class _KumaHeal:
    """Per-process state; tests reset it with reset_kuma_heal()."""

    def __init__(self) -> None:
        self.down_since: Optional[float] = None     # monotonic clock
        self.last_attempt: Optional[float] = None   # monotonic clock
        self.thread: Optional[threading.Thread] = None
        self.attempts = 0
        self.wedged_since: Optional[float] = None   # monotonic clock
        self.wedged_tokens: set[str] = set()        # latest push hit _WEDGE_ERROR


_kuma_heal = _KumaHeal()


def reset_kuma_heal() -> None:
    global _kuma_heal
    _kuma_heal = _KumaHeal()


def _note_push_answer(token: str, resp) -> None:
    """Remember whether this token's latest push hit a stuck statistics row.
    The body is only searched, never logged."""
    text = getattr(resp, "text", None)
    if resp.status_code != 200 and isinstance(text, str) and _WEDGE_ERROR in text:
        _kuma_heal.wedged_tokens.add(token)
    else:
        _kuma_heal.wedged_tokens.discard(token)


def _kuma_reachability(results: Optional[dict]):
    """True = Kuma answered a push this cycle, False = it did not, "wedged" =
    it answers but a statistics row is stuck, None = this cycle says nothing
    either way (no pushes attempted, or the cycle crashed)."""
    if _breaker.is_open:
        return False
    if not results:
        return None
    values = [str(v) for v in results.values()]
    if any(v == "ok" or v.startswith("http_") for v in values):
        marked = kuma_mod.stats_wedge_pending()    # first: drops a stale marker
        return "wedged" if marked or _kuma_heal.wedged_tokens else True
    if any(v == "deferred" or v.startswith("error:") for v in values):
        return False
    return None


def _kuma_restart_argv() -> Optional[list]:
    """The host policy's restart command, or None when there is none, the host
    is inside its maintenance window, or the policy cannot be loaded."""
    try:
        from lib import hostpolicy  # noqa: PLC0415 (lazy: optional at import)
        policy = hostpolicy.load()
        if not policy.may_operate(None):
            return None
        argv = policy.status_page_restart()
    except Exception as exc:
        log.warning("kuma self-heal: host policy unavailable: %s", exc)
        return None
    return list(argv) if argv else None


def _run_kuma_restart(argv: list) -> None:
    try:
        proc = subprocess.run(argv, capture_output=True, text=True,
                              timeout=_KUMA_HEAL_TIMEOUT_S)
        log.warning("kuma self-heal: %s exited %d", " ".join(argv), proc.returncode)
    except Exception as exc:
        log.warning("kuma self-heal: %s failed: %s", " ".join(argv), exc)


def _kuma_heal_tick(reachable, *, now: Optional[float] = None) -> bool:
    """Feed one reachability reading; start a restart when Kuma has been down
    long enough. Returns True when a restart was started by this call."""
    now = time.monotonic() if now is None else now
    if reachable is True:
        if _kuma_heal.down_since is not None and _kuma_heal.attempts:
            log.warning("kuma self-heal: Kuma answering again after %d restart(s)",
                        _kuma_heal.attempts)
        _kuma_heal.down_since = None
        _kuma_heal.wedged_since = None
        _kuma_heal.attempts = 0
        return False
    if reachable is None:
        return False
    wedged = reachable == "wedged"
    if wedged:
        _kuma_heal.down_since = None
        if _kuma_heal.wedged_since is None:
            _kuma_heal.wedged_since = now
        since, cooldown = _kuma_heal.wedged_since, _KUMA_WEDGE_COOLDOWN_S
    else:
        _kuma_heal.wedged_since = None
        if _kuma_heal.down_since is None:
            _kuma_heal.down_since = now
        since, cooldown = _kuma_heal.down_since, _KUMA_HEAL_COOLDOWN_S
    if _KUMA_HEAL_AFTER_S <= 0 or now - since < _KUMA_HEAL_AFTER_S:
        return False
    if _kuma_heal.thread is not None and _kuma_heal.thread.is_alive():
        return False
    if (_kuma_heal.last_attempt is not None
            and now - _kuma_heal.last_attempt < cooldown):
        return False
    argv = _kuma_restart_argv()
    if not argv or shutil.which(argv[0]) is None:
        _kuma_heal.last_attempt = now      # re-check after the cooldown
        log.warning("kuma self-heal: no usable status-page restart on this host right now")
        return False
    _kuma_heal.last_attempt = now
    _kuma_heal.attempts += 1
    log.warning("kuma self-heal: Kuma %s for %ds; running %s (attempt %d)",
                "statistics row stuck" if wedged else "unreachable",
                round(now - since), " ".join(argv), _kuma_heal.attempts)
    # The restart clears the row: forget the evidence, later pushes re-add it.
    _kuma_heal.wedged_tokens.clear()
    _kuma_heal.wedged_since = None
    kuma_mod.clear_stats_wedge()
    _kuma_heal.thread = threading.Thread(target=_run_kuma_restart, args=(argv,),
                                         name="kuma-self-heal", daemon=True)
    _kuma_heal.thread.start()
    return True


def _utcnow() -> datetime:
    """Current UTC time. Indirected through a module function so tests can
    patch the clock to land inside/outside an app's pause window."""
    return datetime.now(timezone.utc)


def reset_strike_counter(app_name: str | None = None) -> None:
    """Reset the auto-heal strike counter. Used by tests; also callable from
    operator CLI if a known-down app is intentionally being held down."""
    if app_name is None:
        _consecutive_failures.clear()
    else:
        _consecutive_failures.pop(app_name, None)


# ---------------------------------------------------------------------------
# Secrets / path helpers
# ---------------------------------------------------------------------------

def _tokens_path() -> Path:
    env = os.environ.get("MANITOBA_KUMA_TOKENS")
    if env:
        return Path(env).expanduser()
    home_path = Path("~/secrets/kuma-push-tokens.json").expanduser()
    if home_path.exists():
        return home_path
    # Repo fallback: pusher.py lives at scripts/maint/lib/pusher.py
    lib_dir = Path(__file__).resolve().parent
    repo_tokens = lib_dir.parent.parent.parent / "secrets" / "kuma-push-tokens.json"
    if repo_tokens.exists():
        return repo_tokens
    raise FileNotFoundError(
        "kuma-push-tokens.json not found — set MANITOBA_KUMA_TOKENS or deploy to ~/secrets/"
    )


def _load_tokens(tokens_path: str | Path) -> dict[str, str]:
    path = Path(tokens_path).expanduser()
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------------------
# Core push logic
# ---------------------------------------------------------------------------

def push_once(
    *,
    manifest: manifest_mod.Manifest,
    kuma_url: str = "http://127.0.0.1:42005",
    tokens: dict[str, str],
    notify_disabled: bool = True,
    fleet_state_path=None,
) -> dict[str, str]:
    """Probe every app with a pushToken, POST result to Kuma.

    Returns {app_name: "ok"|"http_<N>"|"error: <msg>"} per pushed app.

    Apps with no entry in `tokens` are silently skipped.
    Apps with kuma_monitor=None are silently skipped.
    """
    results: dict[str, str] = {}
    # Built during the per-app loop for fleet storm detection (sub-project C).
    _probe_ok: dict[str, bool] = {}

    # Weekly maintenance window: the orchestrator (lib/window.py) holds
    # $STATE_DIR/lock for the Monday window, including the upgrade sweep that
    # runs inside it (folded in 2026-06-28), during which apps are stopped/upgraded/restarted on
    # purpose. While the lock is present, treat every app like push-suppression:
    # push UP with a [maint-window] note and skip probe + recovery, so the
    # pusher's auto-heal can't fight an in-progress `app-* upgrade`. The Kuma
    # webhook already queues during the window (lib/kuma.do_POST); this closes
    # the same gap on the pusher, the operative auto-heal path. Resolved once
    # per cycle (cheap) rather than per-app. deep-check recovers anything still
    # down at window close; the window-watchdog clears a stale lock at 15:00.
    in_maint_window = suppression_mod.in_maintenance_window()

    for app in manifest.apps():
        if app.kuma_monitor is None:
            continue

        token = tokens.get(app.name)
        if token is None:
            continue

        # Manual push-suppression: a monitor knowingly muted (e.g. app awaiting
        # an upstream fix). Push UP with a note so Kuma stays green and neither
        # an alert nor recovery fires, and skip probing entirely. Count it as
        # healthy for the fleet storm calc. Every entry expires (QFLX-82):
        # past its `until` push_suppressed() returns None and this app is
        # probed and healed like any other. This
        # is the only local-file lever that silences a PUSH monitor — Kuma's
        # admin pause API is operator-only.
        sup_reason = suppression_mod.push_suppressed(app.name)
        if sup_reason:
            _probe_ok[app.name] = True
            params = {"status": "up", "msg": f"[SUPPRESSED] {sup_reason}"}
            try:
                resp = _push_get(kuma_url, token, params, label=app.name)
                results[app.name] = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
                log.info("pushed %s → up [SUPPRESSED: %s]", app.name, sup_reason)
            except KumaStalled:
                results[app.name] = "deferred"
            except Exception as exc:
                results[app.name] = f"error: {exc}"
                log.error("push (suppressed) %s failed: %s", app.name, exc)
            continue

        # Fair-use pause window: the app is INTENTIONALLY stopped right now
        # (historically tdarr-node 18:00-23:00 UTC; retired 2026-08-20, and no
        # app declares a pause_window today — this branch is dormant, not dead).
        # Without this, the pusher probed it `inactive`, accrued strikes, and
        # auto-healed it ~2min into the pause every day — a false "recovered"
        # alert that also defeated the 5h fair-use pause. Treat the window like
        # push-suppression: push UP (Kuma stays green, clearly labelled), clear
        # any stale strikes, and skip probe + recovery entirely.
        if suppression_mod.in_pause_window(app, now=_utcnow()):
            _probe_ok[app.name] = True
            _consecutive_failures.pop(app.name, None)
            params = {"status": "up", "msg": "[paused: fair-use quiet hours]"}
            try:
                resp = _push_get(kuma_url, token, params, label=app.name)
                results[app.name] = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
                log.info("pushed %s → up [PAUSED: quiet hours]", app.name)
            except KumaStalled:
                results[app.name] = "deferred"
            except Exception as exc:
                results[app.name] = f"error: {exc}"
                log.error("push (paused) %s failed: %s", app.name, exc)
            continue

        # Maintenance window active: app may be mid-upgrade. Push UP (Kuma stays
        # green, clearly labelled), clear stale strikes, and skip probe +
        # recovery — same treatment as the fair-use pause window above.
        if in_maint_window:
            _probe_ok[app.name] = True
            _consecutive_failures.pop(app.name, None)
            params = {"status": "up", "msg": "[maint-window: upgrades in progress]"}
            try:
                resp = _push_get(kuma_url, token, params, label=app.name)
                results[app.name] = "ok" if resp.status_code == 200 else f"http_{resp.status_code}"
                log.info("pushed %s → up [maint-window]", app.name)
            except KumaStalled:
                results[app.name] = "deferred"
            except Exception as exc:
                results[app.name] = f"error: {exc}"
                log.error("push (maint-window) %s failed: %s", app.name, exc)
            continue

        result = health_mod.probe(app)
        # QFLX-20 runtime parity (spec 5.8): converted apps only, [] for every
        # other app. A violation turns the push red even when the probe is
        # green (a woken container answering 200 is exactly that case).
        parity = parity_mod.check(app)
        # QFLX-55 interim remedy: a woken dormant container is stopped on the
        # FIRST sighting, not after the strike threshold. Two runtimes sharing
        # one config dir is the harm, and every minute of it counts.
        dormant_stop = dormant_mod.trigger_async(app) if dormant_mod.is_woken(parity) else None
        if parity:
            detail = f"{parity_mod.PARITY_PREFIX} " + "; ".join(parity)
            if not result.ok:
                detail += f"; probe: {result.reason}"
            result = health_mod.HealthResult(ok=False, latency_ms=result.latency_ms,
                                             reason=detail)
        _probe_ok[app.name] = result.ok
        status = "up" if result.ok else "down"
        params: dict[str, object] = {
            "status": status,
            "msg": result.reason,
        }
        if result.latency_ms is not None:
            params["ping"] = result.latency_ms

        # Auto-heal: track CONSECUTIVE failures and only invoke recovery
        # after _STRIKE_THRESHOLD strikes (default 3). The webhook receiver
        # was the original auto-heal entry point but Kuma in its isolated
        # netns can't reach host loopback, so the pusher (host netns, already
        # does health probes) is where this hook fires. recovery.trigger_async
        # dedupes per-app + caps parallelism, so even if we keep counting past
        # threshold the second/third trigger_async returns "already_running".
        if result.ok:
            if app.name in _consecutive_failures:
                # First success after a strike streak — log the recovery
                if _consecutive_failures[app.name] >= _STRIKE_THRESHOLD:
                    log.info("auto-heal %s: probe RECOVERED after %d strike(s)",
                             app.name, _consecutive_failures[app.name])
                _consecutive_failures.pop(app.name, None)
            # Always-on safety: clear any prior permanent-failure mark so the
            # next outage gets a fresh 3-attempt loop.
            recovery_mod.clear_permanent_failure(app.name)
            # And clear the escalation-page stamp, so the cooldown is per
            # OUTAGE rather than per wall-clock day: an app that fails,
            # recovers, and fails again an hour later is news both times.
            recovery_mod.clear_escalation_page(app.name)
            # Reconcile a stale failure record left by an out-of-band recovery
            # (qBit boot-bind-race healer, UCC auto-restart, operator restart)
            # the maint recovery loop never saw, so state.json's last_recovery
            # stops showing a phantom `failed`/`down`. reconcile_healthy is
            # self-guarded (never raises) and a no-op when the record is clean.
            recovery_mod.reconcile_healthy(app.name)
        else:
            n = _consecutive_failures.get(app.name, 0) + 1
            _consecutive_failures[app.name] = n
            # Annotate the Kuma msg with strike state so the operator can
            # triage from the dashboard without ssh'ing in.
            if n >= _STRIKE_THRESHOLD:
                if recovery_mod.is_permanently_failed(app.name):
                    params["msg"] = f"{result.reason} [perma-failed: operator needed]"
                else:
                    params["msg"] = f"{result.reason} [strike {n}/{_STRIKE_THRESHOLD}: recovery]"
            else:
                params["msg"] = f"{result.reason} [strike {n}/{_STRIKE_THRESHOLD}]"
            if n < _STRIKE_THRESHOLD:
                log.info("auto-heal %s: strike %d/%d (probe reason: %s)",
                         app.name, n, _STRIKE_THRESHOLD, result.reason)
            else:
                # On the threshold-th strike (and every cycle after, while
                # still down): trigger_async — recovery's per-app lock
                # dedupes so only one recovery actually runs per outage,
                # AND _permanently_failed prevents thread storms after the
                # 3-attempt loop exhausts.
                #
                # B1 suppression: skip recovery while UCC maintenance is
                # active for ucc-class apps. The gate blocks `app-* start`
                # so recovery would only churn to permanently-failed. Status
                # is still pushed (above); we annotate the Kuma msg so the
                # dashboard explains the held state. Do NOT increment toward
                # permanent-failure (counter stays, but trigger skipped).
                if result.reason.startswith(parity_mod.PARITY_PREFIX):
                    # Restarting the native unit cannot fix a woken container
                    # or a stray listener. A woken container gets the dormant
                    # stop (above); anything else needs the operator.
                    if dormant_stop is not None:
                        params["msg"] = f"{result.reason} [strike {n}/{_STRIKE_THRESHOLD}] [parity: dormant container stop {dormant_stop}]"
                    else:
                        params["msg"] = f"{result.reason} [strike {n}/{_STRIKE_THRESHOLD}] [parity: operator needed, no auto-restart]"
                    log.warning("auto-heal %s: strike %d/%d -> recovery SKIPPED (runtime-parity violation)",
                                app.name, n, _STRIKE_THRESHOLD)
                elif suppression_mod.recovery_suppressed(app):
                    params["msg"] = f"{result.reason} [strike {n}/{_STRIKE_THRESHOLD}] [ucc-maint: recovery suppressed]"
                    log.info("auto-heal %s: strike %d/%d -> recovery SUPPRESSED (ucc maintenance active)",
                             app.name, n, _STRIKE_THRESHOLD)
                else:
                    decision = recovery_mod.trigger_async(app, manifest=manifest)
                    log.info("auto-heal %s: strike %d/%d -> recovery=%s (reason: %s)",
                             app.name, n, _STRIKE_THRESHOLD, decision, result.reason)

        # QFLX-84: push LAST. The strike / perma-failed / parity / ucc-maint
        # annotations above all edit params["msg"]; pushing before them (as
        # this did) sent the previous, unannotated text and the dashboard never
        # showed the triage note those branches exist to provide.
        try:
            resp = _push_get(kuma_url, token, params, label=app.name)
            if resp.status_code == 200:
                results[app.name] = "ok"
                log.info("pushed %s → %s (%s)", app.name, status, result.reason)
            else:
                results[app.name] = f"http_{resp.status_code}"
                log.warning(
                    "push %s → %s but Kuma returned HTTP %s",
                    app.name, status, resp.status_code,
                )
        except KumaStalled:
            # Queued, not lost; one breaker line was logged at trip time, so
            # no per-app ERROR spam for the length of the stall.
            results[app.name] = "deferred"
        except Exception as exc:
            results[app.name] = f"error: {exc}"
            log.error("push %s failed: %s", app.name, exc)

    # -----------------------------------------------------------------------
    # Fleet aggregate push + storm collapse (sub-project C).
    # Runs AFTER the per-app loop. Gated on "qflix-fleet" token presence
    # so it's a no-op until the operator runs bootstrap — exactly like
    # the self-heartbeat gate in serve(). Never raises; best-effort.
    # -----------------------------------------------------------------------
    fleet_token = tokens.get("qflix-fleet")
    if fleet_token:
        try:
            fleet_result = fleet_mod.evaluate(
                results,
                probe_ok=_probe_ok,
                state_path=fleet_state_path,
            )
            down_count = fleet_result["down_count"]
            total = fleet_result["total"]
            storm_active = fleet_result["storm_active"]
            edge = fleet_result["edge"]

            # Push aggregate monitor status each cycle.
            fleet_status = "down" if storm_active else "up"
            fleet_msg = (f"storm: {down_count}/{total} down"
                         if storm_active
                         else f"{down_count}/{total} down")
            try:
                _push_get(kuma_url, fleet_token,
                          {"status": fleet_status, "msg": fleet_msg},
                          label="qflix-fleet")
            except KumaStalled:
                pass
            except Exception as exc:
                log.warning("fleet aggregate push failed: %s", exc)

            # Emit notify only on edge transitions — never per-cycle repeats.
            if edge == "onset":
                # List first ~8 failing app names for operator triage.
                failing = [name for name, ok in _probe_ok.items() if not ok][:8]
                names_str = ", ".join(failing) if failing else "(none)"
                msg = (f"⚠ Fleet storm: {down_count}/{total} monitors down at once"
                       f" — {names_str}")
                try:
                    # QFLX-123: the storm page is the total-outage signal;
                    # it pages under the fleet monitor's paging membership.
                    notify_mod.notify(msg, level="warning", source="QFlix Fleet")
                except Exception as exc:
                    log.warning("fleet storm notify failed: %s", exc)
            elif edge == "clear":
                msg = f"Fleet storm cleared ({down_count}/{total} down now)"
                try:
                    notify_mod.notify(msg, level="info", source="QFlix Fleet")
                except Exception as exc:
                    log.warning("fleet clear notify failed: %s", exc)
        except Exception as exc:
            # Never let fleet logic break the pusher loop.
            log.warning("fleet evaluate/push block raised unexpectedly: %s", exc)

    return results


# ---------------------------------------------------------------------------
# Long-running service loop
# ---------------------------------------------------------------------------

def serve(
    *,
    manifest_path: str | Path,
    tokens_path: str | Path,
    kuma_url: str = "http://127.0.0.1:42005",
    interval_s: int = 60,
    run_once: bool = False,
) -> None:
    """Long-running loop: every `interval_s`, run push_once().

    Catches KeyboardInterrupt + SIGTERM and exits cleanly.
    If `run_once=True`, does one pass and returns.
    """
    manifest = manifest_mod.load(manifest_path)
    tokens = _load_tokens(tokens_path)

    pushed_count = sum(
        1 for app in manifest.apps()
        if app.kuma_monitor is not None and app.name in tokens
    )
    log.info(
        "pusher starting: %d apps will be pushed every %ds → %s",
        pushed_count, interval_s, kuma_url,
    )

    _stop = False

    def _handle_signal(signum, frame):
        nonlocal _stop
        log.info("pusher received signal %s, exiting", signum)
        _stop = True

    try:
        signal.signal(signal.SIGTERM, _handle_signal)
    except ValueError:
        # signal.signal() only works on the main thread; skip when called from tests
        pass

    # Self-heartbeat: push status=up to a dedicated "Manitoba Pusher" Kuma
    # monitor each cycle. Without this, a pusher crashloop manifests as
    # *every* app monitor going stale at once with no signal that the
    # pusher itself is the cause. Gated on token presence so the code
    # path is a no-op until the operator wires the monitor (one-shot
    # `bootstrap-kuma-monitors.py` re-run). Token key is the canonical
    # "manitoba-pusher" string so it can't collide with an app name.
    _SELF_TOKEN_KEY = "manitoba-pusher"

    try:
        while not _stop:
            log.info("pusher: starting push cycle")
            try:
                results = push_once(manifest=manifest, kuma_url=kuma_url, tokens=tokens)
            except Exception:
                # QFLX-80: an escaped error used to end serve(), systemd
                # restarted the pusher, and the in-memory strike counts and
                # 15-minute perma-failed latch reset with it. Log, skip this
                # cycle's self-heartbeat (so "Manitoba Pusher" still goes
                # stale if this repeats), and keep the loop and its state.
                log.exception("pusher: push cycle crashed; continuing")
                results = None
            if results is None:
                if run_once:
                    return
                deadline = time.monotonic() + interval_s
                while not _stop and time.monotonic() < deadline:
                    time.sleep(1)
                continue
            ok_count = sum(1 for v in results.values() if v == "ok")
            log.info(
                "pusher: cycle complete — %d/%d ok", ok_count, len(results)
            )
            # Self-heartbeat after the cycle so it's a meaningful signal:
            # if we got here, the cycle didn't crash.
            self_token = tokens.get(_SELF_TOKEN_KEY)
            if self_token:
                try:
                    _push_get(kuma_url, self_token,
                              {"status": "up",
                               "msg": f"cycle ok={ok_count}/{len(results)}"},
                              label=_SELF_TOKEN_KEY)
                except KumaStalled:
                    pass
                except Exception as exc:
                    # Don't let a Kuma blip kill the pusher loop.
                    log.warning("pusher self-heartbeat failed: %s", exc)
            if run_once:
                return
            # QFLX-129: after the self-heartbeat, so a breaker it tripped counts.
            _kuma_heal_tick(_kuma_reachability(results))
            deadline = time.monotonic() + interval_s
            next_probe = 0.0
            while not _stop and time.monotonic() < deadline:
                # QFLX-104: while Kuma is stalled, probe it every
                # _STALL_RECHECK_S and flush the backlog the moment it
                # answers, instead of waiting out the full interval. Closed
                # breaker = the original loop, call for call.
                if _breaker.is_open:
                    now = time.monotonic()
                    if now >= next_probe:
                        try:
                            _flush_deferred(kuma_url)
                        except Exception:
                            log.exception("pusher: deferred flush crashed; continuing")
                        next_probe = time.monotonic() + _STALL_RECHECK_S
                        _kuma_heal_tick(False if _breaker.is_open else True)
                time.sleep(1)
    except KeyboardInterrupt:
        log.info("pusher received KeyboardInterrupt, exiting")
