"""lib/fix_jobs.py - QFLX-139: which pages start Claude, and what it may cost.

Holds the state of the page fixer under ~/.opt/maint/page-fixer/:

  queue.jsonl   pages written by lib.notify, drained by collect()
  seen.json     last Kuma heartbeat id handled
  job.json      the ONE open job
  ledger.jsonl  one "started" line per Claude run, one "cost" line per result
  off           off switch: present = no job, no spending

Two sources feed a job: DOWN edges of the member-facing monitors in kuma.db
(opened read-only) and the notify queue. Every unknown in the limits resolves
toward NOT spending.
"""
from __future__ import annotations

import contextlib
import json
import math
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Optional

from lib import paging, suppression

PAGE_LEVELS = {"warning", "error", "critical"}
LINE_CALLED = "Claude has been called."
_LINE_NOT_CALLED = "Claude was not called: %s."
_UP = 1
_DOWN = 0


def fixer_dir() -> Path:
    env = os.environ.get("MANITOBA_STATE_DIR")
    base = Path(env) if env else Path.home() / ".opt" / "maint"
    return base / "page-fixer"


def is_off() -> bool:
    return (fixer_dir() / "off").exists()


def _warn(what: str, exc: BaseException) -> None:
    sys.stderr.write("fix_jobs: %s: %r\n" % (what, exc))


def _iso(now: Optional[datetime]) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


@contextlib.contextmanager
def _locked():
    """Exclusive flock for the state files. No fcntl (Windows tests) = no lock."""
    directory = fixer_dir()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        import fcntl  # noqa: PLC0415
    except ImportError:
        yield
        return
    with open(directory / "lock", "a", encoding="utf-8") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _append(name: str, record: dict) -> None:
    with _locked():
        with (fixer_dir() / name).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\n")


def _write_json(name: str, data: dict) -> None:
    path = fixer_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(name: str) -> Optional[dict]:
    try:
        data = json.loads((fixer_dir() / name).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        _warn("unreadable " + name, exc)
        return None
    return data if isinstance(data, dict) else None


# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------

def load_limits():
    """The manifest `fixer:` block (manifest.FixerConfig), or None."""
    try:
        from lib.manifest import parse_fixer  # noqa: PLC0415 - keeps notify light
        data = paging._load()
        return parse_fixer(data.get("fixer")) if data is not None else None
    except Exception as exc:                                   # noqa: BLE001
        _warn("limits unreadable", exc)
        return None


def record_start(job_id: str, monitors: Iterable[str], *,
                 now: Optional[datetime] = None) -> None:
    """Call BEFORE Claude runs: a run with no cost line counts as job_usd.
    Raises when the ledger cannot be written - then Claude must not start."""
    _append("ledger.jsonl", {"event": "started", "job": job_id,
                             "monitors": list(monitors), "ts": _iso(now)})


def record_cost(job_id: str, cost_usd: object, *,
                now: Optional[datetime] = None) -> None:
    ok = (isinstance(cost_usd, (int, float)) and not isinstance(cost_usd, bool)
          and math.isfinite(cost_usd) and cost_usd >= 0)
    _append("ledger.jsonl", {"event": "cost", "job": job_id,
                             "cost_usd": cost_usd if ok else None, "ts": _iso(now)})


def _ledger_jobs() -> dict:
    """{job id: {ts, monitors, cost_usd|None}}. Raises if any line is bad."""
    try:
        text = (fixer_dir() / "ledger.jsonl").read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    jobs: dict = {}
    costs: dict = {}
    for line in text.splitlines():
        rec = json.loads(line)
        if rec["event"] == "started":
            jobs[rec["job"]] = {
                "ts": datetime.fromisoformat(rec["ts"].replace("Z", "+00:00")),
                "monitors": list(rec["monitors"]), "cost_usd": None}
        else:
            costs[rec["job"]] = rec["cost_usd"]
    for job_id, cost in costs.items():
        if job_id in jobs:
            jobs[job_id]["cost_usd"] = cost
    return jobs


def limit_reason(monitors: Iterable[str], *,
                 now: Optional[datetime] = None) -> Optional[str]:
    """Why Claude must not start for these monitors, or None."""
    limits = load_limits()
    if limits is None:
        return "the fixer limits cannot be read"
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    try:
        jobs = _ledger_jobs().values()
        day = month = 0.0
        for job in jobs:
            cost = job["cost_usd"]
            cost = limits.job_usd if cost is None else float(cost)
            ts = job["ts"].astimezone(timezone.utc)
            if (ts.year, ts.month) == (now.year, now.month):
                month += cost
            if ts.date() == now.date():
                day += cost
        if day >= limits.day_usd:
            return "the day limit of %g dollars is reached" % limits.day_usd
        if month >= limits.month_usd:
            return "the month limit of %g dollars is reached" % limits.month_usd
        since = now - timedelta(hours=24)
        for name in monitors:
            count = sum(1 for j in jobs if name in j["monitors"] and j["ts"] > since)
            if count >= limits.jobs_per_monitor_day:
                return "%s already had %d jobs in 24 hours" % (name, count)
    except Exception as exc:                                   # noqa: BLE001
        _warn("ledger unreadable", exc)
        return "the cost ledger cannot be read"
    return None


def waiting_reason(*, now: Optional[datetime] = None) -> Optional[str]:
    """Why an open job has to wait before Claude starts, or None."""
    if suppression.in_maintenance_window(now=now):
        return "maintenance window"
    if suppression.ucc_active():
        return "provider maintenance"
    return None


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def queue_page(monitor: str, level: str, message: object, *,
               now: Optional[datetime] = None) -> bool:
    """Append one page to the queue. Never raises; False = the job is lost."""
    try:
        _append("queue.jsonl", {"ts": _iso(now), "monitor": monitor,
                                "level": level, "msg": paging.scrub(message)})
        return True
    except Exception as exc:                                   # noqa: BLE001
        _warn("queue write failed", exc)
        return False


def page_line(monitor: str, level: str, message: object) -> Optional[str]:
    """Queue a page and return the line notify() adds to it; None = no line."""
    if level not in PAGE_LEVELS:
        return None
    if is_off():
        return _LINE_NOT_CALLED % "the fixer is switched off"
    job = load_job()
    reason = None if job else limit_reason([monitor])
    if not queue_page(monitor, level, message):
        return _LINE_NOT_CALLED % "the page queue cannot be written"
    return _LINE_NOT_CALLED % reason if reason else LINE_CALLED


def _connect(db_path: Optional[Path]) -> sqlite3.Connection:
    if db_path is None:
        from lib.kuma import _kuma_db_path  # noqa: PLC0415
        db_path = _kuma_db_path()
    return sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro",
                           uri=True, timeout=3)


def monitor_states(names: Iterable[str], *, db_path: Optional[Path] = None) -> dict:
    """{name: latest Kuma status (0 down, 1 up, 2 pending, 3 maintenance)}.
    A name that cannot be read maps to None."""
    out = {name: None for name in names}
    try:
        with contextlib.closing(_connect(db_path)) as con:
            for name in out:
                row = con.execute(
                    "SELECT h.status FROM heartbeat h JOIN monitor m ON m.id=h.monitor_id "
                    "WHERE m.name=? ORDER BY h.id DESC LIMIT 1", (name,)).fetchone()
                out[name] = row[0] if row else None
    except (OSError, sqlite3.Error) as exc:
        _warn("kuma.db unreadable", exc)
    return out


def all_up(names: Iterable[str], *, db_path: Optional[Path] = None) -> bool:
    states = monitor_states(names, db_path=db_path)
    return bool(states) and all(s == _UP for s in states.values())


def _down_edges(db_path: Optional[Path], now: Optional[datetime]):
    """(new DOWN pages, new last id or None). Raises if kuma.db is unreadable.
    The first run starts at the newest heartbeat, so old edges open no job."""
    members = paging.paging_monitors()
    seen = (_read_json("seen.json") or {}).get("last_id")
    with contextlib.closing(_connect(db_path)) as con:
        newest = con.execute("SELECT COALESCE(MAX(id), 0) FROM heartbeat").fetchone()[0]
        if members is None:
            return [], None          # unknown set: keep the edges for later
        if not isinstance(seen, int) or seen > newest:
            return [], newest
        rows = con.execute(
            "SELECT m.name, h.msg FROM heartbeat h JOIN monitor m ON m.id=h.monitor_id "
            "WHERE h.id>? AND h.id<=? AND h.status=? AND h.important=1 AND m.active=1 "
            "ORDER BY h.id", (seen, newest, _DOWN)).fetchall()
    pages = [{"ts": _iso(now), "monitor": name, "level": "down",
              "msg": paging.scrub(msg)} for name, msg in rows if name in members]
    return pages, newest


def _queued_pages() -> list:
    try:
        text = (fixer_dir() / "queue.jsonl").read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    pages = []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
            if isinstance(rec["monitor"], str):
                pages.append(rec)
        except (ValueError, KeyError, TypeError) as exc:
            _warn("bad queue line dropped", exc)
    return pages


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------

def load_job() -> Optional[dict]:
    return _read_json("job.json")


def save_job(job: dict) -> None:
    _write_json("job.json", job)


def close_job() -> None:
    (fixer_dir() / "job.json").unlink(missing_ok=True)


def collect(*, now: Optional[datetime] = None, db_path: Optional[Path] = None):
    """Move new pages into the open job, opening one if needed.

    Returns (job or None, kuma_db_readable). With the off switch set the new
    pages are dropped, so switching on later starts no job for old ones."""
    db_ok = True
    edges: list = []
    last_id = None
    try:
        edges, last_id = _down_edges(db_path, now)
    except (OSError, sqlite3.Error) as exc:
        _warn("kuma.db unreadable", exc)
        db_ok = False
    with _locked():
        pages = edges + _queued_pages()
        job = load_job()
        if is_off():
            job = None
        elif pages:
            if job is None:
                stamp = _iso(now)
                job = {"id": stamp, "opened": stamp, "started": None,
                       "monitors": [], "pages": []}
            for page in pages:
                job["pages"].append(page)
                if page["monitor"] not in job["monitors"]:
                    job["monitors"].append(page["monitor"])
            save_job(job)
        # Only after the job is on disk: a crash before this repeats, never loses.
        (fixer_dir() / "queue.jsonl").unlink(missing_ok=True)
        if last_id is not None:
            _write_json("seen.json", {"last_id": last_id})
    return job, db_ok
