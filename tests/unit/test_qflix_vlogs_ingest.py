"""Tests for scripts/maint/qflix-vlogs-ingest.py helpers.

Loaded via importlib because the script filename has a dash and isn't
importable as a normal module.
"""
from __future__ import annotations

import importlib.util
import os
import time
from pathlib import Path

_INGEST_PATH = (Path(__file__).resolve().parents[2]
                / "scripts" / "maint" / "qflix-vlogs-ingest.py")


def _load_ingest():
    spec = importlib.util.spec_from_file_location("qflix_vlogs_ingest",
                                                   _INGEST_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parse_window_seconds_supported_units():
    mod = _load_ingest()
    assert mod._parse_window_seconds("30s") == 30
    assert mod._parse_window_seconds("6m") == 360
    assert mod._parse_window_seconds("2h") == 7200
    assert mod._parse_window_seconds("1d") == 86400


def test_parse_window_seconds_unknown_falls_back():
    mod = _load_ingest()
    # Garbage input shouldn't crash — fall back to a sane default.
    assert mod._parse_window_seconds("garbage") > 0
    assert mod._parse_window_seconds("") > 0


def test_file_is_dormant_when_old(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "old.log"
    f.write_text("stale\n")
    # Backdate to 10 minutes ago.
    old = time.time() - 600
    os.utime(f, (old, old))
    assert mod._file_is_dormant(str(f), max_age_s=360) is True


def test_file_is_not_dormant_when_fresh(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "fresh.log"
    f.write_text("hot\n")
    assert mod._file_is_dormant(str(f), max_age_s=360) is False


def test_file_is_dormant_missing_file_is_not_dormant(tmp_path):
    """Non-existent files are handled by logs.collect_for (returns empty);
    the dormant check must not short-circuit those."""
    mod = _load_ingest()
    assert mod._file_is_dormant(str(tmp_path / "nope.log"), max_age_s=60) is False


# ── Cursor (QFLX-13): each line shipped once, not ~18x ────────────────────────

def test_read_new_lines_first_sight_starts_at_eof(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("old1\nold2\n")
    raw, cur = mod._read_new_lines(str(f), None, tail=100)
    assert raw is None                      # caller does the one-off bootstrap read
    assert cur["offset"] == f.stat().st_size


def test_read_new_lines_only_returns_appended(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("old\n")
    _, cur = mod._read_new_lines(str(f), None, tail=100)
    with f.open("a") as fh:
        fh.write("new1\nnew2\n")
    raw, cur = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == ["new1", "new2"]
    raw, cur = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == []                        # second cycle re-ships nothing


def test_read_new_lines_holds_partial_line(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("")
    _, cur = mod._read_new_lines(str(f), None, tail=100)
    with f.open("a") as fh:
        fh.write("done\nhalf")
    raw, cur = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == ["done"]
    with f.open("a") as fh:
        fh.write("-written\n")
    raw, _ = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == ["half-written"]


def test_read_new_lines_truncation_restarts_at_zero(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("a" * 50 + "\n")
    _, cur = mod._read_new_lines(str(f), None, tail=100)
    f.write_text("fresh\n")                 # copytruncate-style rotation
    raw, _ = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == ["fresh"]


def test_read_new_lines_rotation_new_inode(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("x\n")
    _, cur = mod._read_new_lines(str(f), None, tail=100)
    cur = {**cur, "inode": -1}              # simulate a rename+recreate
    raw, _ = mod._read_new_lines(str(f), cur, tail=100)
    assert raw == ["x"]


def test_read_new_lines_backlog_capped_to_tail(tmp_path):
    mod = _load_ingest()
    f = tmp_path / "a.log"
    f.write_text("")
    _, cur = mod._read_new_lines(str(f), None, tail=3)
    f.write_text("".join(f"l{i}\n" for i in range(10)))
    raw, _ = mod._read_new_lines(str(f), cur, tail=3)
    assert raw == ["l7", "l8", "l9"]


def _sync_log_path():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "mcp"))
    import logs
    return logs._FILE_LOGS["listmonk-sync"]


def test_parse_with_carry_seeds_continuation_from_cursor():
    mod = _load_ingest()
    recs, last = mod._parse_with_carry(
        ["  File \"x.py\", line 1", "2026-10-09 02:00:06,858 listmonk-sync [ERROR] boom"],
        source=_sync_log_path(), last_ts="2026-10-09T02:00:05.000")
    # Cursor written before QFLX-44 holds a zone-less stamp: sync.log is a
    # ZONED/UTC source, so it is re-read as UTC, never as the ingest clock.
    assert recs[0]["ts"] == "2026-10-09T02:00:05.000Z"
    assert recs[1]["ts"] == "2026-10-09T02:00:06.858Z"
    assert recs[1]["level"] == "ERROR"
    assert last == "2026-10-09T02:00:06.858Z"


def test_cursors_roundtrip_and_corrupt_file(tmp_path):
    mod = _load_ingest()
    p = tmp_path / "st" / "cursors.json"
    assert mod._load_cursors(p) == {}
    mod._save_cursors(p, {"a": {"offset": 3}})
    assert mod._load_cursors(p) == {"a": {"offset": 3}}
    p.write_text("{not json")
    assert mod._load_cursors(p) == {}


def test_journal_bootstrap_uses_show_cursor_not_cursor_file(tmp_path, monkeypatch):
    """systemd 257 rejects --since with --cursor-file (rc=1); the first run must
    use --since + --show-cursor and persist the cursor itself."""
    import subprocess
    mod = _load_ingest()
    calls = []

    class P:
        returncode = 0
        stderr = ""

    def fake_run(cmd, **kw):
        calls.append(cmd)
        p = P()
        if any(a.startswith("--cursor-file=") for a in cmd):
            assert "--since" not in cmd
            p.stdout = "2026-10-09T02:00:01+0200 host x[1]: second\n"
        else:
            p.stdout = "2026-10-09T02:00:00+0200 host x[1]: first\n-- cursor: s=abc\n"
        return p

    monkeypatch.setattr(subprocess, "run", fake_run)
    cf = tmp_path / "u.journal-cursor"
    assert mod._journal_new_lines("u", cf, window="6m", tail=10) == [
        "2026-10-09T02:00:00+0200 host x[1]: first"]
    assert cf.read_text() == "s=abc"
    assert mod._journal_new_lines("u", cf, window="6m", tail=10) == [
        "2026-10-09T02:00:01+0200 host x[1]: second"]


# --- QFLX-13 (d): zone-bearing sync.log stamps -------------------------------

def _load_listmonk_sync():
    spec = importlib.util.spec_from_file_location(
        "listmonk_sync", Path(__file__).resolve().parents[2] / "scripts" / "ops" / "listmonk-sync.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_listmonk_sync_log_has_explicit_utc_offset(capsys):
    import re
    mod = _load_listmonk_sync()
    mod.log("hello", "WARN")
    err = capsys.readouterr().err.strip()
    assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}\+00:00 listmonk-sync \[WARN\] hello$", err)


def test_listmonk_sync_log_roundtrips_through_parse_line_as_utc(capsys):
    from datetime import datetime, timezone
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "mcp"))
    import logs
    mod = _load_listmonk_sync()
    before = datetime.now(timezone.utc)
    mod.log("rt")
    rec = logs.parse_line(capsys.readouterr().err, source="sync.log")
    ts = datetime.strptime(rec["ts"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    assert abs((ts - before).total_seconds()) < 5
    assert rec["level"] == "INFO" and rec["message"] == "rt"


def test_format_change_does_not_reship_old_lines(tmp_path):
    """Cursor is inode+offset, not content: old-format lines already shipped stay
    shipped when new-format lines are appended after a format change."""
    mod = _load_ingest()
    f = tmp_path / "sync.log"
    f.write_text("2026-10-10 00:11:43,312 listmonk-sync [INFO] old format\n")
    raw, cur = mod._read_new_lines(str(f), None, tail=50)
    assert raw is None                         # bootstrap: cursor starts at EOF
    with open(f, "a") as fh:
        fh.write("2026-10-10T00:12:00.000+00:00 listmonk-sync [INFO] new format\n")
    raw, cur = mod._read_new_lines(str(f), cur, tail=50)
    assert raw == ["2026-10-10T00:12:00.000+00:00 listmonk-sync [INFO] new format"]
    raw, cur = mod._read_new_lines(str(f), cur, tail=50)
    assert raw == []                           # nothing re-sent
    with open(f, "a") as fh:
        fh.write("2026-10-10T00:13:00.000+00:00 listmonk-sync [INFO] next\n")
    raw, _ = mod._read_new_lines(str(f), cur, tail=50)
    assert raw == ["2026-10-10T00:13:00.000+00:00 listmonk-sync [INFO] next"]


def test_line_ids_distinguish_repeated_text_and_follow_tail(tmp_path):
    """QFLX-51: identical text at two offsets gets two ids; the ids stay
    parallel to the returned lines when --tail trims the backlog, and reach the
    parsed records (blank lines are skipped but do not shift the ids)."""
    mod = _load_ingest()
    f = tmp_path / "radarr.txt"
    f.write_text("seed\n")
    _, cur = mod._read_new_lines(str(f), None, tail=50)
    with open(f, "a") as fh:
        fh.write("2026-10-10 06:44:28.2|Info|X|same\n\n2026-10-10 06:44:28.2|Info|X|same\n")
    ids: list = []
    raw, cur = mod._read_new_lines(str(f), cur, tail=50, ids=ids)
    assert len(raw) == len(ids) == 3
    assert len(set(ids)) == 3
    recs, _ = mod._parse_with_carry(raw, source=str(f), last_ts=None, ids=ids)
    assert [r["line_id"] for r in recs] == [ids[0], ids[2]]
    # tail trims both lists the same way
    with open(f, "a") as fh:
        fh.write("a\nb\nc\n")
    ids2: list = []
    raw2, _ = mod._read_new_lines(str(f), cur, tail=2, ids=ids2)
    assert raw2 == ["b", "c"] and len(ids2) == 2
    assert ids2[1].split(":")[1] == str(f.read_bytes().rindex(b"c"))


# ── QFLX-116: a retry after an ambiguous POST failure must not re-ship ─────────
# ...and must never DROP a line it cannot prove was already stored.

FLAG = {"inode": 1, "start": 0, "end": 100, "sha256": "x",
        "failed_at": "2026-11-11T00:05:24Z"}


def _rows(*ids, src="/l/sonarr.txt", ts="2026-11-11T00:03:48.4Z"):
    return [{"message": f"m{i}", "ts": ts, "level": "info",
             "source_file": src, "line_id": i} for i in ids]


def test_retry_dedup_drops_only_stored_ids_inside_the_failed_batch():
    ingest = _load_ingest()
    seen = []

    def lookup(port, app, src, ids, stamps, failed_at=None, deadline=None):
        seen.append((app, src, list(ids), failed_at))
        return {"1:10", "1:85"}

    # 1:150 lies past the failed batch's end: never queried, never dropped.
    keep, dropped = ingest._drop_already_stored(
        9, "sonarr", _rows("1:10", "1:85", "1:150"), FLAG, lookup=lookup)
    assert [r["line_id"] for r in keep] == ["1:150"]
    assert dropped == 2
    assert seen == [("sonarr", "/l/sonarr.txt", ["1:10", "1:85"], FLAG["failed_at"])]


def test_retry_dedup_other_inode_is_never_dropped():
    ingest = _load_ingest()
    keep, dropped = ingest._drop_already_stored(
        9, "sonarr", _rows("2:10"), FLAG, lookup=lambda *a, **k: {"2:10"})
    assert [r["line_id"] for r in keep] == ["2:10"] and dropped == 0


def test_retry_dedup_lookup_failure_sends_everything():
    ingest = _load_ingest()
    rows = _rows("1:10", "1:85")
    keep, dropped = ingest._drop_already_stored(9, "sonarr", rows, FLAG,
                                                lookup=lambda *a, **k: None)
    assert keep == rows and dropped is None


def test_retry_dedup_rows_without_line_id_are_kept():
    ingest = _load_ingest()
    rows = [{"message": "x", "source_file": "journalctl:u"}]
    keep, dropped = ingest._drop_already_stored(9, "maint", rows, FLAG,
                                                lookup=lambda *a, **k: set())
    assert keep == rows and dropped == 0


def test_same_bytes_again_requires_inode_start_and_hash():
    import hashlib
    ingest = _load_ingest()
    data = b"a\nb\n"
    flag = {"inode": 7, "start": 40, "end": 44,
            "sha256": hashlib.sha256(data).hexdigest(), "failed_at": None}
    span = {"inode": 7, "start": 40, "end": 50, "data": data + b"cdefg\n"}
    assert ingest._same_bytes_again(flag, span)
    assert not ingest._same_bytes_again(flag, {**span, "inode": 8})
    assert not ingest._same_bytes_again(flag, {**span, "start": 0})
    assert not ingest._same_bytes_again(flag, {**span, "data": b"X\nb\ncdefg\n"})
    assert not ingest._same_bytes_again(flag, {**span, "end": 43, "data": b"a\nb"})
    assert not ingest._same_bytes_again(True, span)          # old bool flag
    assert not ingest._same_bytes_again(flag, {})            # nothing read


def test_time_bounds_place_unstamped_rows_at_failure_time():
    ingest = _load_ingest()
    assert ingest._time_bounds([None], "2026-11-11T00:05:24Z") == (
        "2026-11-11T00:03:24Z", "2026-11-11T00:07:24Z")
    assert ingest._time_bounds(["2026-11-11T00:03:48.4Z", None],
                               "2026-11-11T00:05:24Z") == (
        "2026-11-11T00:01:48Z", "2026-11-11T00:07:24Z")


class _Resp:
    def __init__(self, body: bytes):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_already_stored_queries_app_file_and_ids(monkeypatch):
    import urllib.parse
    ingest = _load_ingest()
    captured = {}

    def fake_urlopen(req, timeout=None):
        form = urllib.parse.parse_qs(req.data.decode())
        captured.update(query=form["query"][0], start=form["start"][0], end=form["end"][0])
        return _Resp(b'{"line_id":"1:10"}\n')

    monkeypatch.setattr(ingest.urllib.request, "urlopen", fake_urlopen)
    got = ingest._already_stored(9, "sonarr", "/l/sonarr.txt", ["1:10", "1:85"],
                                 ["2026-11-11T00:03:48.4Z", "2026-11-11T00:05:01Z"])
    assert got == {"1:10"}
    # Time-bounded: an unbounded query scans the whole index and times out.
    assert (captured["start"], captured["end"]) == ("2026-11-11T00:01:48Z",
                                                    "2026-11-11T00:07:01Z")
    q = captured["query"]
    assert q.startswith('{app="sonarr"} source_file:="/l/sonarr.txt" line_id:in("1:10","1:85")')


def test_already_stored_unreachable_is_none(monkeypatch):
    ingest = _load_ingest()

    def boom(req, timeout=None):
        raise ingest.urllib.error.URLError("down")

    monkeypatch.setattr(ingest.urllib.request, "urlopen", boom)
    assert ingest._already_stored(9, "sonarr", "/l/s.txt", ["1:1"]) is None


def test_already_stored_incomplete_read_is_none_not_a_crash(monkeypatch):
    """IncompleteRead is an HTTPException, not an OSError: escaping here
    aborted ingest for every app after this one."""
    import http.client
    ingest = _load_ingest()

    class _Short(_Resp):
        def read(self):
            raise http.client.IncompleteRead(b"{", 10)

    monkeypatch.setattr(ingest.urllib.request, "urlopen",
                        lambda req, timeout=None: _Short(b""))
    assert ingest._already_stored(9, "sonarr", "/l/s.txt", ["1:1"]) is None


def test_already_stored_non_object_row_is_none(monkeypatch):
    ingest = _load_ingest()
    monkeypatch.setattr(ingest.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(b"[1,2]\n"))
    assert ingest._already_stored(9, "sonarr", "/l/s.txt", ["1:1"]) is None


def test_already_stored_whole_lookup_deadline(monkeypatch):
    """25 chunks x 30 s used to be able to block ~12.5 min. One budget for
    the whole lookup; once spent, give up (send everything)."""
    ingest = _load_ingest()
    clock = {"t": 1000.0}
    calls = {"n": 0}
    monkeypatch.setattr(ingest.time, "monotonic", lambda: clock["t"])

    def slow(req, timeout=None):
        calls["n"] += 1
        assert timeout <= 30.0
        clock["t"] += 30.0                  # every chunk eats 30 s
        return _Resp(b"")

    monkeypatch.setattr(ingest.urllib.request, "urlopen", slow)
    ids = [f"1:{i}" for i in range(25 * ingest._DEDUP_CHUNK)]
    assert ingest._already_stored(9, "sonarr", "/l/s.txt", ids,
                                  deadline=clock["t"] + 60.0) is None
    assert calls["n"] == 2


def _main_setup(tmp_path, monkeypatch, ingest, log):
    import sys
    st = os.stat(log)
    state = tmp_path / "state"
    monkeypatch.setattr(ingest, "STATE_DIR", state)
    ingest._save_cursors(state / "cursors.json", {"sonarr": {
        "inode": st.st_ino, "offset": 0, "last_ts": None, "path": str(log)}})
    monkeypatch.setattr(ingest, "_read_port", lambda: 9)
    monkeypatch.setattr(ingest.logs_mod, "_FILE_LOGS", {"sonarr": str(log)})
    monkeypatch.setattr(ingest.logs_mod, "_GLOB_LOGS", {}, raising=False)
    monkeypatch.setattr(ingest.logs_mod, "_SYSTEMD_LOGS", {})
    monkeypatch.setattr(ingest.logs_mod, "route",
                        lambda app: {"kind": "file", "path": str(log)})
    monkeypatch.setattr(sys, "argv", ["ingest"])
    return state


def _fake_vlogs(monkeypatch, ingest, store):
    """POST #1 'times out' after storing; vlogs lookup honours the real time
    bounds the ingester computes, like the real query does."""
    calls = {"n": 0}

    def post(port, app, lines):
        calls["n"] += 1
        store.extend((ln["line_id"], ln["message"], ln["ts"]) for ln in lines)
        return (False, "timed out") if calls["n"] == 1 else (True, f"{len(lines)} lines")

    def lookup(port, app, src, ids, stamps, failed_at=None, deadline=None):
        s, e = ingest._time_bounds(stamps, failed_at)
        return {i for (i, _, ts) in store if i in ids and s <= ts[:19] + "Z" <= e}

    monkeypatch.setattr(ingest, "_post_jsonline", post)
    monkeypatch.setattr(ingest, "_already_stored", lookup)


def test_failed_post_records_batch_and_retry_dedups(tmp_path, monkeypatch):
    """End to end through main(): POST times out after vlogs stored the batch;
    the next cycle sends nothing twice and clears the record."""
    ingest = _load_ingest()
    log = tmp_path / "sonarr.txt"
    log.write_bytes(b"")
    state = _main_setup(tmp_path, monkeypatch, ingest, log)
    log.write_bytes(b"2026-11-11 01:03:48.4|Info|A|one\n2026-11-11 01:03:48.4|Info|A|two\n")
    store: list = []
    _fake_vlogs(monkeypatch, ingest, store)
    ingest.main()
    cur = ingest._load_cursors(state / "cursors.json")["sonarr"]
    rec = cur["unconfirmed"]
    assert cur["offset"] == 0
    assert (rec["start"], rec["end"]) == (0, log.stat().st_size)
    assert rec["failed_at"].endswith("Z") and len(rec["sha256"]) == 64
    assert "data" not in rec                       # raw bytes never persisted
    # More lines arrive before the retry: they must ship, the old ones must not.
    with open(log, "ab") as f:
        f.write(b"2026-11-11 01:04:10.0|Info|A|three\n")
    ingest.main()
    cur = ingest._load_cursors(state / "cursors.json")["sonarr"]
    assert "unconfirmed" not in cur and cur["offset"] == log.stat().st_size
    ids = [i for (i, _, _) in store]
    assert len(ids) == len(set(ids)) == 3


def test_truncate_and_rewrite_before_retry_loses_nothing(tmp_path, monkeypatch):
    """Reviewer's repro (PR #145): copytruncate / in-place rewrite keeps the
    inode and reuses offsets, so the new lines carry the failed batch's ids.
    They must be SENT, not dropped as 'already stored'."""
    ingest = _load_ingest()
    log = tmp_path / "sonarr.txt"
    log.write_bytes(b"")
    state = _main_setup(tmp_path, monkeypatch, ingest, log)
    log.write_bytes(b"2026-11-11 01:03:48.4|Info|A|old-one\n2026-11-11 01:03:48.4|Info|A|old-two\n")
    store: list = []
    _fake_vlogs(monkeypatch, ingest, store)
    ingest.main()
    with open(log, "r+b") as f:                     # same inode, offsets reused
        f.truncate(0)
        f.write(b"2026-11-11 01:04:50.1|Info|B|new-one\n2026-11-11 01:04:50.1|Info|B|new-two\n")
    ingest.main()
    msgs = [m for (_, m, _) in store]
    assert any("new-one" in m for m in msgs) and any("new-two" in m for m in msgs)
    assert "unconfirmed" not in ingest._load_cursors(state / "cursors.json")["sonarr"]


def test_old_bool_flag_is_ignored_and_cleared(tmp_path, monkeypatch):
    """The never-deployed first cut stored `unconfirmed: true`; such a cursor
    must still load, ship everything once and lose the flag."""
    ingest = _load_ingest()
    log = tmp_path / "sonarr.txt"
    log.write_bytes(b"")
    state = _main_setup(tmp_path, monkeypatch, ingest, log)
    cur = ingest._load_cursors(state / "cursors.json")
    cur["sonarr"]["unconfirmed"] = True
    ingest._save_cursors(state / "cursors.json", cur)
    log.write_bytes(b"2026-11-11 01:03:48.4|Info|A|one\n")
    sent = []
    monkeypatch.setattr(ingest, "_post_jsonline",
                        lambda port, app, lines: (sent.extend(lines), (True, f"{len(lines)} lines"))[1])
    ingest.main()
    assert len(sent) == 1
    assert "unconfirmed" not in ingest._load_cursors(state / "cursors.json")["sonarr"]


# ── QFLX-137: member identity masked; five apps held back without the list ────
# All data is invented.

_IDENTITY = ("Zebediah", "zz@example.org", "8.8.8.8")
_LINE = "request by Zebediah zz@example.org from 8.8.8.8"
_HELD = ("seerr", "tautulli", "plex", "listmonk", "nginx")


def _write_member_dbs(home):
    import sqlite3
    t = home / ".apps" / "tautulli" / "tautulli.db"
    s = home / ".apps" / "seerr" / "db" / "db.sqlite3"
    for p in (t, s):
        p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(t)
    con.execute("CREATE TABLE users (username TEXT, friendly_name TEXT, "
                "email TEXT, is_admin INTEGER)")
    con.execute("INSERT INTO users VALUES ('Zebediah', 'Zebediah', "
                "'zz@example.org', 0)")
    con.commit()
    con.close()
    con = sqlite3.connect(s)
    con.execute('CREATE TABLE "user" (id INTEGER, email TEXT, username TEXT, '
                'plexUsername TEXT, jellyfinUsername TEXT)')
    con.execute("""INSERT INTO "user" VALUES (2, 'zz@example.org', NULL, """
                """'Zebediah', NULL)""")
    con.commit()
    con.close()


def _privacy_setup(tmp_path, monkeypatch, files, units=None):
    """main() over `files` (app -> log path) and `units`, real POST body."""
    import sys
    ingest = _load_ingest()
    home = tmp_path / "home"
    state = tmp_path / "state"
    units = units or {}
    lm = ingest.logs_mod
    monkeypatch.setattr(lm.log_privacy.Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(ingest, "STATE_DIR", state)
    monkeypatch.setattr(ingest, "_read_port", lambda: 9)
    monkeypatch.setattr(lm, "_FILE_LOGS", {a: str(p) for a, p in files.items()})
    monkeypatch.setattr(lm, "_GLOB_LOGS", {}, raising=False)
    monkeypatch.setattr(lm, "_SYSTEMD_LOGS", units)
    monkeypatch.setattr(sys, "argv", ["ingest"])
    ingest._save_cursors(state / "cursors.json", {
        a: {"inode": os.stat(p).st_ino, "offset": 0, "last_ts": None,
            "path": str(p)} for a, p in files.items()})
    bodies: list = []

    def fake_urlopen(req, timeout=None):
        bodies.append(req.data.decode("utf-8"))
        return _Resp(b"")

    monkeypatch.setattr(ingest.urllib.request, "urlopen", fake_urlopen)
    return ingest, home, state, bodies


def test_stored_body_holds_no_identity_file_and_journal(tmp_path, monkeypatch):
    log = tmp_path / "seerr.log"
    log.write_bytes((_LINE + "\n").encode())
    ingest, home, _, bodies = _privacy_setup(
        tmp_path, monkeypatch, {"seerr": log}, {"maint-window": "u.service"})
    _write_member_dbs(home)
    monkeypatch.setattr(ingest, "_journal_new_lines", lambda *a, **k: [_LINE])
    ingest.main()
    assert len(bodies) == 2
    sent = "".join(bodies)
    assert not [x for x in _IDENTITY if x.lower() in sent.lower()]
    assert sent.count("<member>") == 2 and sent.count("<email>") == 2


def test_member_list_missing_holds_back_then_loses_nothing(tmp_path, monkeypatch,
                                                           capsys):
    files = {a: tmp_path / f"{a}.log" for a in _HELD + ("sonarr",)}
    for p in files.values():
        p.write_bytes((_LINE + "\n").encode())
    ingest, home, state, bodies = _privacy_setup(tmp_path, monkeypatch, files)
    before = ingest._load_cursors(state / "cursors.json")
    ingest.main()
    out = capsys.readouterr().out
    for a in _HELD:
        assert f"{a}: held-back member list unavailable" in out
    assert "tautulli.db" in out and "failures=5" in out
    assert "Zebediah" not in out
    after = ingest._load_cursors(state / "cursors.json")
    for a in _HELD:
        assert after[a]["offset"] == before[a]["offset"]
    assert len(bodies) == 1 and '"app": "sonarr"' in bodies[0]
    assert "zz@example.org" not in bodies[0] and "8.8.8.8" not in bodies[0]
    # A backlog larger than --tail builds up while held: none of it is dropped.
    with open(files["plex"], "ab") as f:
        f.write(b"".join(b"held-%d\n" % i for i in range(6000)))
    _write_member_dbs(home)
    bodies.clear()
    ingest.main()
    assert len(bodies) == 5
    sent = "".join(bodies)
    assert "Zebediah" not in sent
    assert '"held-0"' in sent and '"held-5999"' in sent
    cur = ingest._load_cursors(state / "cursors.json")
    for a in _HELD:
        assert cur[a]["offset"] == files[a].stat().st_size
        assert "held" not in cur[a]


def test_held_app_without_cursor_keeps_lines_written_while_held(tmp_path,
                                                                monkeypatch):
    log = tmp_path / "seerr.log"
    log.write_bytes(b"old\n")
    ingest, home, state, bodies = _privacy_setup(tmp_path, monkeypatch,
                                                 {"seerr": log})
    (state / "cursors.json").unlink()
    ingest.main()
    with open(log, "ab") as f:
        f.write(b"written-while-held\n")
    _write_member_dbs(home)
    ingest.main()
    assert "written-while-held" in "".join(bodies)
