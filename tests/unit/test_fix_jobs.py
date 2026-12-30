"""tests/unit/test_fix_jobs.py - QFLX-139 T1: page queue, Kuma DOWN edges,
open job, limits, off switch and the Claude line on pages."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from lib import fix_jobs, manifest, notify, suppression

REAL_MANIFEST = Path(__file__).resolve().parents[2] / "manifest" / "apps.yaml"
NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)

MANIFEST = """\
paging:
  "Plex": "members cannot stream"
  "Seerr": "members cannot request"
fixer:
  model: claude-sonnet-5-6
  job_usd: 5
  day_usd: 20
  month_usd: 100
  job_minutes: 25
  settle_minutes: 10
  jobs_per_monitor_day: 2
  read_only_monitors: ["Seerr"]
apps: {}
"""


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    m = tmp_path / "apps.yaml"
    m.write_text(MANIFEST, encoding="utf-8")
    monkeypatch.setenv("MANITOBA_MANIFEST_PATH", str(m))


def _db(tmp_path, beats):
    """beats: [(id, monitor name, status, important)]"""
    path = tmp_path / "kuma.db"
    names = ["Plex", "Seerr", "Sonarr"]
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE IF NOT EXISTS monitor (id INTEGER PRIMARY KEY, name TEXT, active INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS heartbeat (id INTEGER PRIMARY KEY, monitor_id INTEGER,"
                " status INTEGER, important INTEGER, msg TEXT)")
    for i, name in enumerate(names, 1):
        con.execute("INSERT OR REPLACE INTO monitor VALUES (?,?,1)", (i, name))
    for hid, name, status, important in beats:
        con.execute("INSERT INTO heartbeat VALUES (?,?,?,?,?)",
                    (hid, names.index(name) + 1, status, important, "down: a@example.com"))
    con.commit()
    con.close()
    return path


def _spend(cost, *, when=NOW, monitors=("Seerr",), job="j1"):
    fix_jobs.record_start(job, list(monitors), now=when)
    if cost is not None:
        fix_jobs.record_cost(job, cost, now=when)


# -- Kuma edges and the job ---------------------------------------------------

def test_first_run_ignores_old_edges_then_new_edge_opens_one_job(tmp_path):
    db = _db(tmp_path, [(1, "Plex", 0, 1)])
    job, db_ok = fix_jobs.collect(now=NOW, db_path=db)
    assert job is None and db_ok
    _db(tmp_path, [(2, "Plex", 0, 1), (3, "Plex", 0, 0), (4, "Sonarr", 0, 1)])
    job, _ = fix_jobs.collect(now=NOW, db_path=db)
    assert job["monitors"] == ["Plex"]
    assert len(job["pages"]) == 1
    assert "a@example.com" not in job["pages"][0]["msg"]


def test_both_sources_land_in_the_same_job(tmp_path):
    db = _db(tmp_path, [(1, "Plex", 1, 1)])
    fix_jobs.collect(now=NOW, db_path=db)
    fix_jobs.queue_page("Plex", "error", "recovery failed", now=NOW)
    first, _ = fix_jobs.collect(now=NOW, db_path=db)
    _db(tmp_path, [(2, "Seerr", 0, 1)])
    second, _ = fix_jobs.collect(now=NOW + timedelta(minutes=1), db_path=db)
    assert second["id"] == first["id"]
    assert second["monitors"] == ["Plex", "Seerr"]
    assert len(second["pages"]) == 2
    third, _ = fix_jobs.collect(now=NOW + timedelta(minutes=2), db_path=db)
    assert len(third["pages"]) == 2


def test_unreadable_db_uses_the_queue_only(tmp_path):
    fix_jobs.queue_page("Plex", "warning", "x", now=NOW)
    job, db_ok = fix_jobs.collect(now=NOW, db_path=tmp_path / "missing.db")
    assert not db_ok
    assert job["monitors"] == ["Plex"]


def test_monitor_states_and_all_up(tmp_path):
    db = _db(tmp_path, [(1, "Plex", 0, 1), (2, "Plex", 1, 1), (3, "Seerr", 0, 1)])
    assert fix_jobs.monitor_states(["Plex", "Seerr"], db_path=db) == {"Plex": 1, "Seerr": 0}
    assert fix_jobs.all_up(["Plex"], db_path=db)
    assert not fix_jobs.all_up(["Plex", "Seerr"], db_path=db)
    assert not fix_jobs.all_up(["Plex"], db_path=tmp_path / "missing.db")


def test_close_job(tmp_path):
    fix_jobs.queue_page("Plex", "error", "x", now=NOW)
    fix_jobs.collect(now=NOW, db_path=tmp_path / "missing.db")
    fix_jobs.close_job()
    assert fix_jobs.load_job() is None


def test_maintenance_keeps_the_job_waiting(monkeypatch):
    assert fix_jobs.waiting_reason(now=NOW) is None
    monkeypatch.setattr(suppression, "in_maintenance_window", lambda **k: True)
    assert "window" in fix_jobs.waiting_reason(now=NOW)
    monkeypatch.setattr(suppression, "in_maintenance_window", lambda **k: False)
    monkeypatch.setattr(suppression, "ucc_active", lambda **k: True)
    assert "provider" in fix_jobs.waiting_reason(now=NOW)


# -- limits and off switch ----------------------------------------------------

def test_no_limit_on_a_fresh_ledger():
    assert fix_jobs.limit_reason(["Plex"], now=NOW) is None


def test_day_and_month_limits():
    for i in range(4):
        _spend(5.0, job="d%d" % i)
    assert "day" in fix_jobs.limit_reason(["Plex"], now=NOW)
    assert fix_jobs.limit_reason(["Plex"], now=NOW + timedelta(days=1)) is None
    for i in range(16):
        _spend(5.0, when=NOW - timedelta(days=2 + i), job="m%d" % i)
    assert "month" in fix_jobs.limit_reason(["Plex"], now=NOW + timedelta(days=1))
    assert fix_jobs.limit_reason(["Plex"], now=NOW + timedelta(days=5)) is None


@pytest.mark.parametrize("cost", [None, "n/a", float("nan"), -1])
def test_unknown_cost_counts_as_five_dollars(cost):
    for i in range(4):
        _spend(cost, job="u%d" % i)
    assert "day" in fix_jobs.limit_reason(["Plex"], now=NOW)


def test_third_job_of_a_monitor_in_24h_is_refused():
    _spend(0.1, job="a", monitors=["Plex"], when=NOW - timedelta(hours=23))
    assert fix_jobs.limit_reason(["Plex"], now=NOW) is None
    _spend(0.1, job="b", monitors=["Plex"])
    assert "Plex" in fix_jobs.limit_reason(["Plex"], now=NOW)
    assert fix_jobs.limit_reason(["Seerr"], now=NOW) is None
    assert fix_jobs.limit_reason(["Plex"], now=NOW + timedelta(hours=2)) is None


def test_corrupt_ledger_counts_as_limit_reached():
    _spend(0.1)
    with (fix_jobs.fixer_dir() / "ledger.jsonl").open("a", encoding="utf-8") as fh:
        fh.write("{torn\n")
    assert fix_jobs.limit_reason(["Plex"], now=NOW)


def test_unreadable_limits_count_as_limit_reached(tmp_path, monkeypatch):
    monkeypatch.setenv("MANITOBA_MANIFEST_PATH", str(tmp_path / "nope.yaml"))
    assert fix_jobs.limit_reason(["Plex"], now=NOW)


def test_off_switch_opens_no_job_and_drops_the_backlog(tmp_path):
    db = _db(tmp_path, [(1, "Plex", 1, 1)])
    fix_jobs.collect(now=NOW, db_path=db)
    fix_jobs.queue_page("Plex", "error", "x", now=NOW)
    (fix_jobs.fixer_dir() / "off").write_text("", encoding="utf-8")
    _db(tmp_path, [(2, "Plex", 0, 1)])
    assert fix_jobs.collect(now=NOW, db_path=db)[0] is None
    (fix_jobs.fixer_dir() / "off").unlink()
    assert fix_jobs.collect(now=NOW, db_path=db)[0] is None


# -- the line on pages --------------------------------------------------------

def _send(tmp_path, monkeypatch, message, level, **kwargs):
    secrets = tmp_path / "secrets"
    secrets.mkdir(exist_ok=True)
    (secrets / "discord-webhook.url").write_text(
        "https://discord.com/api/webhooks/1/x", encoding="utf-8")
    monkeypatch.setenv("MANITOBA_SECRETS_DIR", str(secrets))
    resp = MagicMock(status_code=204)
    with patch("requests.post", return_value=resp) as post:
        assert notify.notify(message, level, **kwargs)
    if not post.called:
        return None
    return post.call_args.kwargs["json"]["embeds"][0]["description"]


def _queued():
    p = fix_jobs.fixer_dir() / "queue.jsonl"
    if not p.exists():
        return []
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("level", ["warning", "warn", "error", "critical"])
def test_page_is_queued_and_says_claude_was_called(tmp_path, monkeypatch, level):
    text = _send(tmp_path, monkeypatch, "Plex is down", level, source="Plex")
    assert text == "Plex is down\nClaude has been called."
    assert [q["monitor"] for q in _queued()] == ["Plex"]


def test_queue_prefers_the_member_free_summary(tmp_path, monkeypatch):
    _send(tmp_path, monkeypatch, "member bob failed", "error", source="Plex",
          summary="provisioning failed")
    assert _queued()[0]["msg"] == "provisioning failed"


@pytest.mark.parametrize("level,kwargs", [
    ("info", {"source": "Plex"}),
    ("error", {"source": "Sonarr"}),
    ("error", {}),
    ("error", {"source": "Plex", "fixer": False}),
])
def test_no_job_for_info_weekly_or_own_posts(tmp_path, monkeypatch, level, kwargs):
    text = _send(tmp_path, monkeypatch, "msg", level, **kwargs)
    assert text in (None, "msg")
    assert _queued() == []


def test_line_says_off(tmp_path, monkeypatch):
    fix_jobs.fixer_dir().mkdir(parents=True)
    (fix_jobs.fixer_dir() / "off").write_text("", encoding="utf-8")
    text = _send(tmp_path, monkeypatch, "down", "error", source="Plex")
    assert "switched off" in text and "has been called" not in text
    assert _queued() == []


def test_line_says_limit_and_page_is_still_queued(tmp_path, monkeypatch):
    for i in range(4):
        _spend(5.0, job="d%d" % i, when=datetime.now(timezone.utc))
    text = _send(tmp_path, monkeypatch, "down", "error", source="Plex")
    assert "day limit" in text and "has been called" not in text
    assert len(_queued()) == 1


def test_queue_failure_still_sends_the_page(tmp_path, monkeypatch):
    monkeypatch.setattr(fix_jobs, "queue_page", MagicMock(return_value=False))
    text = _send(tmp_path, monkeypatch, "down", "error", source="Plex")
    assert text.startswith("down\n") and "has been called" not in text


def test_long_message_keeps_the_line(tmp_path, monkeypatch):
    text = _send(tmp_path, monkeypatch, "x" * 5000, "error", source="Plex")
    assert len(text) <= 4000 and text.endswith("Claude has been called.")


# -- manifest -----------------------------------------------------------------

def test_real_manifest_fixer_block():
    m = manifest.load(REAL_MANIFEST)
    f = m.fixer()
    assert (f.model, f.job_usd, f.day_usd, f.month_usd) == ("claude-sonnet-5-6", 5, 20, 100)
    assert (f.job_minutes, f.settle_minutes, f.jobs_per_monitor_day) == (25, 10, 2)
    assert set(f.read_only_monitors) == {
        "QFlix Entitlement Gate", "Canary Quota", "Canary REA Liveness"}
    assert set(f.read_only_monitors) <= set(m.paging_monitors())


@pytest.mark.parametrize("old,new", [("job_usd: 5", "job_usd: -1"),
                                     ("day_usd: 20", "day_usd: lots"),
                                     ('["Seerr"]', '"Seerr"')])
def test_bad_fixer_block_fails_the_load(tmp_path, old, new):
    p = tmp_path / "bad.yaml"
    p.write_text(MANIFEST.replace(old, new), encoding="utf-8")
    with pytest.raises(manifest.ManifestError):
        manifest.load(p)
