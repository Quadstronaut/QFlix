"""QFLX-138: a cold-starting unit gets a start grace before self-heal touches it.

All systemctl, probe, notify and state calls are mocked; time is a fake clock.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

import lib.lifecycle as lifecycle_mod
import lib.recovery as recovery_mod
from lib.health import HealthResult
from lib.lifecycle import LifecycleResult
from lib.manifest import App, HealthConfig, load

_REPO = Path(__file__).resolve().parents[2]


def _app(class_: str = "systemd", **raw) -> App:
    return App(
        name="seerr",
        class_=class_,
        kuma_monitor=None,
        health=HealthConfig(kind="http_root", raw={}),
        defaults={"recovery_attempts": 3, "recovery_backoff_s": [10, 30, 60],
                  "kuma_recheck_delay_s": 90, "start_grace_s": 600},
        upgrade=None,
        raw={"class": class_, "unit": "seerr.service", **raw},
    )


class _Manifest:
    def __init__(self, app: App):
        self._app = app

    def app(self, name: str) -> App:
        return self._app


class _Clock:
    """Fake monotonic clock; sleep() advances it."""

    def __init__(self, start: float = 10_000.0):
        self.now = start

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _health(ok: bool) -> HealthResult:
    return HealthResult(ok=ok, latency_ms=1 if ok else None, reason="x")


def _lr(stdout: str = "", ok: bool = True) -> LifecycleResult:
    return LifecycleResult(ok=ok, duration_s=0.0, stdout=stdout, stderr="", reason="ok")


@pytest.fixture(autouse=True)
def _isolate(tmp_path):
    with patch.object(recovery_mod, "_STATE_PATH", tmp_path / "state.json"), \
         patch.object(recovery_mod, "_ESCALATION_PAGE_LEDGER", tmp_path / "pages.json"):
        recovery_mod.clear_permanent_failure("seerr")
        yield
        recovery_mod.clear_permanent_failure("seerr")


# --- lifecycle.start_age_s ---------------------------------------------------

def _show(state: str = "active", restarts: str = "0", since_us: int = 9_900_000_000) -> str:
    return (f"NRestarts={restarts}\nActiveState={state}\n"
            f"InactiveExitTimestampMonotonic={since_us}\n")


def _age(app: App, result: LifecycleResult, monkeypatch) -> object:
    monkeypatch.delenv("MANITOBA_DRY_RUN", raising=False)
    with patch.object(lifecycle_mod, "_run", return_value=result), \
         patch.object(lifecycle_mod.time, "monotonic", return_value=10_000.0):
        return lifecycle_mod.start_age_s(app)


@pytest.mark.parametrize("state", ["active", "activating"])
def test_age_of_active_and_activating_unit(state, monkeypatch):
    assert _age(_app(), _lr(_show(state)), monkeypatch) == pytest.approx(100.0)


@pytest.mark.parametrize("result", [
    _lr(_show("failed")),
    _lr(_show("inactive")),
    _lr(_show(restarts="2")),
    _lr(_show(since_us=0)),
    _lr("garbage"),
    _lr(_show(), ok=False),
])
def test_age_unknown_means_no_grace(result, monkeypatch):
    assert _age(_app(), result, monkeypatch) is None


def test_age_only_for_systemd_units(monkeypatch):
    assert _age(_app("ucc"), _lr(_show()), monkeypatch) is None
    assert _age(_app(swap_state="pending-swap"), _lr(_show()), monkeypatch) is None


def test_age_none_when_systemctl_is_missing(monkeypatch):
    monkeypatch.delenv("MANITOBA_DRY_RUN", raising=False)
    with patch.object(lifecycle_mod, "_run", side_effect=OSError("no systemctl")):
        assert lifecycle_mod.start_age_s(_app()) is None


# --- trigger_async -----------------------------------------------------------

class _InlineThread:
    def __init__(self, target, daemon=None):
        self._target = target

    def start(self):
        self._target()


def _trigger(app: App, age):
    with patch.object(recovery_mod.lifecycle, "start_age_s", return_value=age), \
         patch.object(recovery_mod.threading, "Thread", _InlineThread), \
         patch.object(recovery_mod.suppression, "recovery_suppressed", return_value=False), \
         patch.object(recovery_mod.suppression, "in_pause_window", return_value=False), \
         patch.object(recovery_mod, "run", return_value={"event": "failed"}) as run:
        recovery_mod.trigger_async(app)
    return run


def test_starting_unit_is_left_alone():
    run = _trigger(_app(), 100.0)
    run.assert_not_called()
    assert not recovery_mod.is_permanently_failed("seerr")
    assert "seerr" not in recovery_mod._in_flight


@pytest.mark.parametrize("app,age", [
    (_app(), 601.0),                        # old
    (_app(), None),                         # crashed / failed / unreadable
    (_app(start_grace_s=180), 200.0),       # per-app override
    (_app(start_grace_s=0), 1.0),           # switched off
])
def test_old_crashed_and_failed_units_recover_at_once(app, age):
    _trigger(app, age).assert_called_once()


# --- recovery loop -----------------------------------------------------------

def _run_loop(app: App, clock: _Clock, age, probe):
    with patch.object(recovery_mod.lifecycle, "restart") as restart, \
         patch.object(recovery_mod.lifecycle, "start_age_s", side_effect=age), \
         patch.object(recovery_mod.health, "probe", side_effect=probe), \
         patch.object(recovery_mod.notify, "notify") as notify, \
         patch.object(recovery_mod.time, "monotonic", clock.monotonic), \
         patch.object(recovery_mod.time, "sleep", clock.sleep):
        restarts_at: list[float] = []

        def _restart(_app):
            restarts_at.append(clock.now)
            return _lr()

        restart.side_effect = _restart
        result = recovery_mod.run("seerr", manifest=_Manifest(app))
    return result, restarts_at, notify


def test_loop_waits_for_the_unit_it_restarted():
    clock = _Clock()
    start = clock.now
    result, restarts_at, _ = _run_loop(
        _app(), clock,
        age=lambda _a: clock.now - start,
        probe=lambda _a: _health(clock.now - start >= 300),
    )
    assert result["event"] == "recovered"
    assert restarts_at == [start]


def test_manual_recover_restarts_a_young_unit_at_once():
    clock = _Clock()
    start = clock.now
    _, restarts_at, _ = _run_loop(
        _app(), clock, age=lambda _a: 1.0, probe=lambda _a: _health(True))
    assert restarts_at == [start]


def test_outside_restarter_still_ends_in_failed():
    """Unit age keeps resetting; each wait still ends at the deadline."""
    clock = _Clock()
    result, restarts_at, notify = _run_loop(
        _app(), clock, age=lambda _a: 1.0, probe=lambda _a: _health(False))
    assert result["event"] == "failed"
    assert len(restarts_at) == 3
    gaps = [b - a for a, b in zip(restarts_at, restarts_at[1:])]
    assert gaps == [600, 600]
    notify.assert_called_once()


def test_crash_after_restart_is_not_waited_for():
    clock = _Clock()
    start = clock.now
    result, restarts_at, _ = _run_loop(
        _app(), clock, age=lambda _a: None, probe=lambda _a: _health(False))
    assert result["event"] == "failed"
    assert clock.now - start == 100


# --- manifest and heartbeat --------------------------------------------------

def test_manifest_grace_values():
    m = load(_REPO / "manifest" / "apps.yaml")
    assert m.app("seerr").defaults["start_grace_s"] == 600
    assert m.app("qbittorrent").raw["start_grace_s"] == 180


def test_listmonk_heartbeat_leaves_an_activating_unit_alone():
    text = (_REPO / "scripts" / "ops" / "heartbeat-listmonk.sh").read_text(encoding="utf-8")
    guard = text.index("activating)")
    assert guard < text.index("systemctl --user restart listmonk.service")
