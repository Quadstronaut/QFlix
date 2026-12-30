"""QFLX-129: the pusher restarts Uptime Kuma itself when it stays unreachable.

After the unplanned host reboot of 2026-12-03 the status page stayed down until
it was restarted by hand; nothing else restarts that provider container.
"""
from __future__ import annotations

import pytest

from lib import pusher


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    pusher.reset_breaker()
    pusher.reset_kuma_heal()
    calls = []
    monkeypatch.setattr(pusher, "_run_kuma_restart", lambda argv: calls.append(1))
    monkeypatch.setattr(pusher, "_kuma_restart_argv", lambda: ["status-page-restart"])
    monkeypatch.setattr(pusher.shutil, "which", lambda name: "/usr/bin/" + name)
    monkeypatch.setattr(pusher, "_KUMA_HEAL_AFTER_S", 180.0)
    monkeypatch.setattr(pusher, "_KUMA_HEAL_COOLDOWN_S", 300.0)
    yield calls
    if pusher._kuma_heal.thread is not None:
        pusher._kuma_heal.thread.join(timeout=5)
    pusher.reset_breaker()
    pusher.reset_kuma_heal()


def _join():
    if pusher._kuma_heal.thread is not None:
        pusher._kuma_heal.thread.join(timeout=5)


def test_reachability_reads_push_results():
    assert pusher._kuma_reachability({"a": "ok", "b": "error: boom"}) is True
    assert pusher._kuma_reachability({"a": "http_404"}) is True      # Kuma answered
    assert pusher._kuma_reachability({"a": "error: refused", "b": "deferred"}) is False
    assert pusher._kuma_reachability({}) is None
    assert pusher._kuma_reachability(None) is None
    assert pusher._kuma_reachability({"a": "skipped"}) is None


def test_open_breaker_means_unreachable_whatever_the_results():
    pusher._breaker.opened_at = 1.0
    assert pusher._kuma_reachability({"a": "ok"}) is False


def test_no_restart_before_the_threshold(_clean):
    assert pusher._kuma_heal_tick(False, now=1000.0) is False
    assert pusher._kuma_heal_tick(False, now=1179.0) is False
    assert _clean == []


def test_restart_once_down_long_enough_then_cooldown(_clean):
    pusher._kuma_heal_tick(False, now=1000.0)
    assert pusher._kuma_heal_tick(False, now=1180.0) is True
    _join()
    assert _clean == [1]
    assert pusher._kuma_heal_tick(False, now=1200.0) is False     # cooling down
    assert pusher._kuma_heal_tick(False, now=1479.0) is False
    assert pusher._kuma_heal_tick(False, now=1480.0) is True      # second attempt
    _join()
    assert _clean == [1, 1]


def test_recovery_clears_the_clock(_clean):
    pusher._kuma_heal_tick(False, now=1000.0)
    pusher._kuma_heal_tick(True, now=1100.0)
    assert pusher._kuma_heal_tick(False, now=1200.0) is False     # clock restarted
    assert pusher._kuma_heal_tick(False, now=1379.0) is False
    assert _clean == []


def test_unknown_reading_changes_nothing(_clean):
    pusher._kuma_heal_tick(False, now=1000.0)
    assert pusher._kuma_heal_tick(None, now=5000.0) is False
    assert pusher._kuma_heal.down_since == 1000.0
    assert _clean == []


def test_switch_off_with_zero(_clean, monkeypatch):
    monkeypatch.setattr(pusher, "_KUMA_HEAL_AFTER_S", 0.0)
    pusher._kuma_heal_tick(False, now=1000.0)
    assert pusher._kuma_heal_tick(False, now=9000.0) is False
    assert _clean == []


def test_missing_provider_command_does_not_spawn(_clean, monkeypatch):
    monkeypatch.setattr(pusher.shutil, "which", lambda name: None)
    pusher._kuma_heal_tick(False, now=1000.0)
    assert pusher._kuma_heal_tick(False, now=1180.0) is False
    assert _clean == []


def test_no_policy_command_does_not_spawn(_clean, monkeypatch):
    monkeypatch.setattr(pusher, "_kuma_restart_argv", lambda: None)
    pusher._kuma_heal_tick(False, now=1000.0)
    assert pusher._kuma_heal_tick(False, now=1180.0) is False
    assert _clean == []


def test_restart_failure_is_swallowed(monkeypatch):
    monkeypatch.undo()
    def boom(*a, **k):
        raise OSError("no such file")
    monkeypatch.setattr(pusher.subprocess, "run", boom)
    pusher._run_kuma_restart(["nope"])   # must not raise


def test_policy_gives_the_command_and_respects_the_window(monkeypatch):
    monkeypatch.undo()
    from lib import hostpolicy

    class P:
        def __init__(self, ok): self.ok = ok
        def may_operate(self, now): return self.ok
        def status_page_restart(self): return ["x", "restart"]

    monkeypatch.setattr(hostpolicy, "load", lambda *a, **k: P(True))
    assert pusher._kuma_restart_argv() == ["x", "restart"]
    monkeypatch.setattr(hostpolicy, "load", lambda *a, **k: P(False))
    assert pusher._kuma_restart_argv() is None

    def broken(*a, **k):
        raise RuntimeError("no profile")
    monkeypatch.setattr(hostpolicy, "load", broken)
    assert pusher._kuma_restart_argv() is None


# QFLX-138: Kuma answers, but a stuck statistics row rejects one monitor's pushes.

WEDGE = '{"ok":false,"msg":"SQLITE_CONSTRAINT: UNIQUE constraint failed: stat_daily.monitor_id"}'
UNKNOWN = '{"ok":false,"msg":"Monitor not found or not active."}'


def _answer(monkeypatch, code, text):
    resp = type("R", (), {"status_code": code, "text": text})()
    monkeypatch.setattr(pusher.requests, "get", lambda *a, **k: resp)
    pusher._push_get("http://x", "tok", {}, label="a")


def _cycle(now):
    started = pusher._kuma_heal_tick(
        pusher._kuma_reachability({"a": "http_404", "b": "ok"}), now=now)
    _join()
    return started


@pytest.mark.parametrize("table", ["stat_daily", "stat_hourly", "stat_minutely"])
def test_stuck_row_restarts_once_per_1800s(_clean, monkeypatch, table):
    body = WEDGE.replace("stat_daily", table)
    _answer(monkeypatch, 404, body)
    assert _cycle(1000.0) is False
    assert _cycle(1179.0) is False
    assert _cycle(1180.0) is True
    for now in (1240.0, 1500.0, 2979.0):
        _answer(monkeypatch, 404, body)
        assert _cycle(now) is False
    assert _cycle(2980.0) is True
    assert _clean == [1, 1]


def test_any_other_rejection_never_restarts(_clean, monkeypatch):
    _answer(monkeypatch, 404, UNKNOWN)
    assert pusher._kuma_reachability({"a": "http_404"}) is True
    _cycle(1000.0)
    assert _cycle(9000.0) is False
    assert _clean == []


def test_later_good_push_of_the_token_ends_the_wedge(_clean, monkeypatch):
    _answer(monkeypatch, 404, WEDGE)
    _cycle(1000.0)
    _answer(monkeypatch, 200, '{"ok":true}')
    _cycle(1100.0)
    assert _cycle(9000.0) is False
    assert _clean == []


def test_unreachable_kuma_keeps_the_300s_cooldown_while_a_row_is_stuck(_clean, monkeypatch):
    _answer(monkeypatch, 404, WEDGE)
    down = {"a": "error: refused"}
    pusher._kuma_heal_tick(pusher._kuma_reachability(down), now=1000.0)
    assert pusher._kuma_heal_tick(pusher._kuma_reachability(down), now=1180.0) is True
    _join()
    assert pusher._kuma_heal_tick(pusher._kuma_reachability(down), now=1480.0) is True


def test_canary_marker_restarts_and_is_deleted(_clean):
    from lib import kuma
    kuma.mark_stats_wedge()
    assert _cycle(1000.0) is False
    assert _cycle(1180.0) is True
    assert not kuma.stats_wedge_path().exists()
    assert _clean == [1]


def test_marker_from_an_earlier_utc_day_is_deleted_without_restart(_clean):
    import os
    import time
    from lib import kuma
    kuma.mark_stats_wedge()
    old = time.time() - 86400
    os.utime(kuma.stats_wedge_path(), (old, old))
    assert _cycle(1000.0) is False
    assert not kuma.stats_wedge_path().exists()
    assert _cycle(9000.0) is False
    assert _clean == []


def test_stuck_row_never_restarts_inside_the_window(_clean, monkeypatch):
    monkeypatch.setattr(pusher, "_kuma_restart_argv", lambda: None)
    _answer(monkeypatch, 404, WEDGE)
    _cycle(1000.0)
    assert _cycle(1180.0) is False
    assert _clean == []
