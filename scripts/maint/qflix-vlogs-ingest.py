#!/usr/bin/env python3
"""qflix-vlogs-ingest.py — pull all managed app logs into local VictoriaLogs.

Runs on the seedbox as a systemd-user oneshot fired by qflix-vlogs-ingest.timer
every 5 minutes. Imports scripts/mcp/logs.py directly (in-process) and POSTs
to 127.0.0.1:<vlogs.port>/insert/jsonline.

Output: one stdout line per app with line count, or "skip" if no new content.
Exit 0 always (ingest is best-effort; per-app errors are logged, not fatal).
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# logs.py lives at scripts/mcp/logs.py on the seedbox (~/scripts/mcp/logs.py).
# This script lives at scripts/maint/qflix-vlogs-ingest.py (~/scripts/maint/).
_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(_HERE.parent / "mcp"))

import logs as logs_mod  # noqa: E402


_DURATION_RE = re.compile(r"^(\d+)([smhd])$")
_DEFAULT_WINDOW_S = 360  # 6 minutes; matches --window default


def _parse_window_seconds(window: str) -> int:
    """Convert a journalctl-style duration ('6m', '2h', '30s', '1d') to
    seconds. Falls back to _DEFAULT_WINDOW_S on garbage so a malformed
    arg never disables the dormant-file skip."""
    m = _DURATION_RE.match((window or "").strip())
    if not m:
        return _DEFAULT_WINDOW_S
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _file_is_dormant(path: str, *, max_age_s: int) -> bool:
    """True iff the file exists and hasn't been modified within max_age_s.

    Used to skip append-only logs (recyclarr weekly, kometa daily) whose
    last entries are days old. Without this, every 5-min ingest re-tails
    the last 5000 lines and re-publishes the same stale errors forever.
    Non-existent files return False — logs.collect_for handles them.
    """
    if not os.path.exists(path):
        return False
    try:
        return (time.time() - os.path.getmtime(path)) > max_age_s
    except OSError:
        return False


# ── Cursors ──────────────────────────────────────────────────────────────────
# WHY: every cycle used to re-tail the last --tail lines of each live file
# (and journalctl --since 6m on a 5-min timer). Anything still inside that tail
# was re-POSTed every 5 minutes, so one log line landed in vlogs ~18x
# (measured 2026-10-09: listmonk 1224 rows / 68 unique in a 2-min slice). That
# inflated hit counts and pushed plain `app:x` queries past the 30s limit.
# Now each file keeps a byte offset (+ inode, to spot rotation) and each
# journald unit keeps a journalctl cursor, so a line is shipped exactly once.
STATE_DIR = Path(os.environ.get("QFLIX_VLOGS_STATE",
                                "~/.local/state/qflix-vlogs")).expanduser()


def _load_cursors(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _save_cursors(path: Path, cursors: dict) -> None:
    # Write-then-rename so a crash mid-write can't leave a truncated file,
    # which would reset every cursor and re-ship the whole tail once.
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cursors, indent=1, sort_keys=True))
    os.replace(tmp, path)


def _read_new_lines(path: str, cur: dict | None, *, tail: int,
                    ids: list | None = None,
                    span: dict | None = None) -> tuple[list[str] | None, dict]:
    """Lines appended to `path` since `cur`, plus the advanced cursor.

    Returns (None, cur) when there is no cursor yet: the caller falls back to
    the old window/tail read once, then the cursor starts at EOF.
    Only complete lines are consumed; a half-written last line stays for the
    next cycle. If the file was rotated (new inode) or truncated (size below
    the offset), reading restarts at byte 0 of the new file.

    `ids` (optional out-param, QFLX-51): when a list is passed it is filled,
    parallel to the returned lines, with "<inode>:<byte offset of line start>".
    That pair is unique per physical line, so the time-integrity canary can tell
    a re-shipped line (same id twice) from a line the app genuinely wrote twice.

    `span` (optional out-param, QFLX-116): filled with the consumed byte range
    {inode, start, end, data} so a failed POST can record exactly WHICH bytes
    it carried; `data` is the raw bytes and must never be persisted.
    """
    try:
        st = os.stat(path)
    except OSError:
        return [], cur or {}
    if not cur:
        return None, {"inode": st.st_ino, "offset": st.st_size, "last_ts": None}
    offset = cur.get("offset", 0)
    if cur.get("inode") != st.st_ino or st.st_size < offset:
        offset = 0
    new = {**cur, "inode": st.st_ino, "offset": offset}
    if st.st_size == offset:
        return [], new
    with open(path, "rb") as f:
        f.seek(offset)
        chunk = f.read()
    end = chunk.rfind(b"\n")
    if end < 0:
        return [], new
    new["offset"] = offset + end + 1
    if span is not None:
        span.update(inode=st.st_ino, start=offset, end=offset + end + 1,
                    data=chunk[:end + 1])
    raw_lines = chunk[:end].split(b"\n")
    lines = [ln.decode("utf-8", errors="ignore").rstrip("\r") for ln in raw_lines]
    if ids is not None:
        pos = offset
        all_ids = []
        for rl in raw_lines:
            all_ids.append(f"{st.st_ino}:{pos}")
            pos += len(rl) + 1
        ids[:] = all_ids[-tail:]
    # A backlog bigger than --tail (ingest down for hours) keeps the newest
    # lines, same cap the old tail read had.
    return lines[-tail:], new


def _parse_with_carry(lines: list[str], *, source: str, last_ts: str | None,
                      ids: list | None = None) -> tuple[list[dict], str | None]:
    """logs.parse_line + the same ts carry-forward logs.collect_for does,
    seeded from the cursor so a continuation line at the top of this batch
    inherits the previous batch's time instead of the ingest clock."""
    # A cursor written before QFLX-44 holds a ZONE-LESS last_ts. Re-read it in
    # the source's zone so a continuation line cannot inherit a stamp that
    # vlogs would take as UTC (2h early/late for a LOCAL source).
    if last_ts and not last_ts.endswith("Z"):
        last_ts = logs_mod._normalize_ts(
            last_ts, logs_mod._tz_for_policy(logs_mod.zone_policy_for(source)))
    out = []
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        rec = logs_mod.parse_line(line, source=source)
        if ids is not None and i < len(ids):
            rec["line_id"] = ids[i]
        if rec["ts"] is None:
            rec["ts"] = last_ts
        else:
            last_ts = rec["ts"]
        out.append(rec)
    return out, last_ts


def _journal_new_lines(unit: str, cursor_file: Path, *, window: str, tail: int) -> list[str]:
    """journalctl --cursor-file reads after the saved cursor and rewrites it.

    No cursor file yet → bootstrap from the --since window once. journalctl
    (systemd 257) refuses --since together with --cursor-file, so the bootstrap
    uses --show-cursor and writes the trailing "-- cursor: X" line itself.
    Raises on a journalctl failure, so the caller counts it, not "0 lines".
    """
    import subprocess
    base = ["journalctl", "--user", "-u", unit, "-n", str(tail),
            "--output", "short-iso", "--no-pager"]
    cursor_file.parent.mkdir(parents=True, exist_ok=True)
    bootstrap = not cursor_file.exists()
    cmd = base + (["--since", f"{window} ago", "--show-cursor"] if bootstrap
                  else [f"--cursor-file={cursor_file}"])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0:
        raise RuntimeError(f"journalctl rc={proc.returncode}: {proc.stderr.strip()[:200]}")
    out = []
    for ln in proc.stdout.splitlines():
        if ln.startswith("-- cursor: "):
            cursor_file.write_text(ln[len("-- cursor: "):].strip())
        elif ln.strip() != "-- No entries --":
            out.append(ln)
    return out


def _read_port() -> int:
    port_file = Path("~/secrets/vlogs.port").expanduser()
    return int(port_file.read_text().strip())


def _post_jsonline(port: int, app: str, lines: list[dict]) -> tuple[bool, str]:
    """POST JSON-line batch to vlogs. Returns (ok, detail)."""
    if not lines:
        return True, "0 lines"

    payload_lines = []
    for ln in lines:
        msg = ln.get("message")
        if not msg:
            continue
        payload_lines.append(json.dumps({
            "_msg":        msg,
            "_time":       ln.get("ts") or "",
            "level":       ln.get("level") or "unknown",
            "app":         app,
            "source_file": ln.get("source_file") or "",
            "host":        "seedbox",
            **({"line_id": ln["line_id"]} if ln.get("line_id") else {}),
        }))
    if not payload_lines:
        return True, "0 non-empty"

    body = ("\n".join(payload_lines)).encode("utf-8")
    qs = urllib.parse.urlencode({
        "_stream_fields": "host,app",
        "_time_field":    "_time",
        "_msg_field":     "_msg",
    })
    url = f"http://127.0.0.1:{port}/insert/jsonline?{qs}"
    req = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/stream+json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
        return True, f"{len(payload_lines)} lines"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, str(exc)


# ── Retry dedup (QFLX-116) ───────────────────────────────────────────────────
# A POST that times out is AMBIGUOUS: vlogs may have stored the batch and only
# the answer was late. The cursor is (correctly) not advanced, so the next cycle
# re-reads the same bytes, and if the first POST did land, every line is stored
# twice. Seen 2026-11-11 00:05 UTC: `sonarr: post-failed timed out`, the 00:10
# run re-sent the same 2 lines, vlogs-time-integrity went red (2 dup groups).
#
# So a failed POST stores an `unconfirmed` record on the (un-advanced) cursor
# naming EXACTLY the bytes it carried: {inode, start, end, sha256, failed_at}.
# The retry asks vlogs which of those line_ids it already holds and sends only
# the rest, but ONLY when the same bytes are provably still there.
#
# Why the byte proof: a line_id is inode:byte-offset, which names a line only
# while the file is not rewritten in place. logrotate `copytruncate`
# (250-logrotate-install.sh) or any non-append writer keeps the inode and
# reuses the offsets, so new lines would carry the failed batch's ids and a
# plain id match would DROP them: lost logs, worse than a duplicate. Same
# inode + same start + same sha256 over [start, end) = same lines; anything
# else clears the record and the whole batch is sent (at-least-once).
_DEDUP_CHUNK = 200       # line_ids per query: keeps each LogsQL body small
_DEDUP_BUDGET_S = 60.0   # whole lookup, all chunks: never stall the cycle
_DEDUP_PAD = 120         # seconds either side of the batch's time span


def _utcnow_iso() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _failed_batch_record(span: dict) -> dict | None:
    """The persisted description of the bytes a failed POST carried."""
    if not span or "data" not in span:
        return None
    return {"inode": span["inode"], "start": span["start"], "end": span["end"],
            "sha256": hashlib.sha256(span["data"]).hexdigest(),
            "failed_at": _utcnow_iso()}


def _same_bytes_again(flag, span: dict) -> bool:
    """True only when this cycle re-read the failed batch's exact bytes: same
    inode, read started at the same offset, reached at least its end, and the
    bytes [start, end) hash the same. Anything else (old bool flag, rotation,
    truncate-and-rewrite, a different read) is False."""
    if not isinstance(flag, dict) or not span or "data" not in span:
        return False
    try:
        n = int(flag["end"]) - int(flag["start"])
        if (span["inode"] != flag["inode"] or span["start"] != int(flag["start"])
                or n <= 0 or span["end"] < int(flag["end"])):
            return False
        return hashlib.sha256(span["data"][:n]).hexdigest() == flag["sha256"]
    except (KeyError, TypeError, ValueError):
        return False


def _logsql_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _time_bounds(stamps: list[str | None],
                 failed_at: str | None = None) -> tuple[str, str]:
    """[start, end] for the dedup query, padded 2 min each side. The query
    MUST be time-bounded: unbounded, vlogs scans the whole index and hits its
    30 s limit (measured on the box 2026-11-11). A row sent without a usable
    stamp was stored on vlogs' clock at the failed POST, so it is placed at
    `failed_at` (the record's failure time); only without one, at now."""
    from datetime import datetime, timedelta, timezone

    def parse(s):
        dt = datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    try:
        fallback = parse(failed_at) if failed_at else datetime.now(timezone.utc)
    except ValueError:
        fallback = datetime.now(timezone.utc)
    parsed = []
    for s in stamps:
        try:
            parsed.append(parse(s))
        except ValueError:
            parsed.append(fallback)
    parsed = parsed or [fallback]
    pad = timedelta(seconds=_DEDUP_PAD)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return (min(parsed) - pad).strftime(fmt), (max(parsed) + pad).strftime(fmt)


def _already_stored(port: int, app: str, source_file: str, ids: list[str],
                    stamps: list[str | None] | None = None,
                    failed_at: str | None = None,
                    deadline: float | None = None) -> set[str] | None:
    """line_ids from `ids` that vlogs already holds for this app + file, looked
    up inside the time span of the batch (`stamps`, parallel to `ids`).
    None when any query fails or `deadline` (time.monotonic) passes: the caller
    cannot tell, and ships everything (at-least-once; the integrity canary
    still sees a duplicate if one lands). Never raises for a network/HTTP/JSON
    fault: an escape here would abort ingest for every app after this one."""
    if deadline is None:
        deadline = time.monotonic() + _DEDUP_BUDGET_S
    start, end = _time_bounds(stamps or [], failed_at)
    found: set[str] = set()
    for i in range(0, len(ids), _DEDUP_CHUNK):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        chunk = ids[i:i + _DEDUP_CHUNK]
        q = ("{app=%s} source_file:=%s line_id:in(%s) | uniq by (line_id)"
             % (_logsql_quote(app), _logsql_quote(source_file),
                ",".join(_logsql_quote(x) for x in chunk)))
        body = urllib.parse.urlencode({"query": q, "start": start,
                                       "end": end}).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/select/logsql/query", data=body, method="POST",
            headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=min(30.0, remaining)) as r:
                text = r.read().decode("utf-8", "replace")
            for line in text.splitlines():
                line = line.strip()
                if line:
                    lid = json.loads(line).get("line_id")
                    if lid:
                        found.add(lid)
        except (urllib.error.URLError, OSError, http.client.HTTPException,
                ValueError, AttributeError):
            # URLError/TimeoutError are OSErrors; IncompleteRead is an
            # HTTPException; a non-object JSON row has no .get.
            return None
    return found


def _id_in_batch(line_id: str, flag: dict) -> bool:
    """line_id `inode:offset` lies inside the failed batch's [start, end)."""
    try:
        ino, off = line_id.rsplit(":", 1)
        return (int(ino) == int(flag["inode"])
                and int(flag["start"]) <= int(off) < int(flag["end"]))
    except (ValueError, KeyError, TypeError):
        return False


def _drop_already_stored(port: int, app: str, lines: list[dict], flag: dict,
                         lookup=None) -> tuple[list[dict], int | None]:
    """(lines to send, how many were dropped; None = lookup failed, nothing
    dropped). Only rows whose line_id lies inside the failed batch `flag`
    can be dropped; everything else is sent regardless."""
    lookup = lookup or _already_stored
    deadline = time.monotonic() + _DEDUP_BUDGET_S
    by_file: dict[str, tuple[list[str], list]] = {}
    for ln in lines:
        if ln.get("line_id") and _id_in_batch(ln["line_id"], flag):
            ids, stamps = by_file.setdefault(ln.get("source_file") or "", ([], []))
            ids.append(ln["line_id"])
            stamps.append(ln.get("ts"))
    if not by_file:
        return lines, 0
    stored: set[tuple[str, str]] = set()
    for src, (ids, stamps) in by_file.items():
        got = lookup(port, app, src, ids, stamps,
                     failed_at=flag.get("failed_at"), deadline=deadline)
        if got is None:
            return lines, None
        stored.update((src, x) for x in got if _id_in_batch(x, flag))
    keep = [ln for ln in lines
            if not ln.get("line_id")
            or ((ln.get("source_file") or ""), ln["line_id"]) not in stored]
    return keep, len(lines) - len(keep)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--window", default="6m",
                    help="first-run bootstrap window, before an app has a cursor (default 6m)")
    ap.add_argument("--tail", type=int, default=5000,
                    help="max lines per app per cycle")
    args = ap.parse_args()

    try:
        port = _read_port()
    except (FileNotFoundError, ValueError) as exc:
        print(f"FATAL: cannot read vlogs port: {exc}", file=sys.stderr)
        return 0  # don't fail the timer

    apps = (list(logs_mod._FILE_LOGS)
            + list(getattr(logs_mod, "_GLOB_LOGS", {}))
            + list(logs_mod._SYSTEMD_LOGS))
    window_s = _parse_window_seconds(args.window)
    total_lines = 0
    failures = 0
    skipped_dormant = 0
    cursors_path = STATE_DIR / "cursors.json"
    cursors = _load_cursors(cursors_path)
    logs_mod.member_list.cache_clear()  # one read per run (QFLX-137)

    for app in apps:
        plan = logs_mod.route(app)
        new_cur = None          # file cursor to commit once the POST lands
        span: dict = {}         # bytes this cycle read (QFLX-116 retry proof)
        jcur_file = jcur_prev = None
        held = logs_mod.held_back(app)
        if held:
            # Nothing is read, so the position stays. `held` on the cursor lifts
            # the --tail cap on the next good read, so the backlog is not cut.
            print(f"{app}: {held}")
            failures += 1
            if plan.get("kind") == "file":
                cur = cursors.get(app)
                if not cur:
                    # Never seen: start at today's end of file, so what is
                    # written while held is still there afterwards.
                    cur = _read_new_lines(plan["path"], None, tail=args.tail)[1]
                    cur["path"] = plan["path"]
                cursors[app] = {**cur, "held": True}
                _save_cursors(cursors_path, cursors)
            continue
        try:
            if plan.get("kind") == "file":
                path = plan["path"]
                cur = cursors.get(app)
                if cur and cur.get("path") not in (None, path):
                    # Route moved (glob resolved to a newer file): the old
                    # offset means nothing in the new file.
                    cur = None
                line_ids: list = []
                tail = sys.maxsize if cur and cur.get("held") else args.tail
                raw, new_cur = _read_new_lines(path, cur, tail=tail, ids=line_ids,
                                               span=span)
                new_cur["path"] = path
                if span:
                    new_cur.pop("held", None)
                if raw is None:
                    # First sight of this app: one last window/tail read so the
                    # switch-over drops nothing, then the cursor (at EOF) rules.
                    if _file_is_dormant(path, max_age_s=window_s):
                        lines = []
                    else:
                        lines = logs_mod.collect_for(app, since=args.window,
                                                     tail=args.tail).get("lines") or []
                    new_cur["last_ts"] = next((ln["ts"] for ln in reversed(lines)
                                               if ln.get("ts")), None)
                else:
                    if not raw:
                        skipped_dormant += 1
                    lines, new_cur["last_ts"] = _parse_with_carry(
                        raw, source=path, last_ts=new_cur.get("last_ts"),
                        ids=line_ids)
            elif plan.get("kind") == "journalctl":
                jcur_file = STATE_DIR / f"{app}.journal-cursor"
                jcur_prev = jcur_file.read_text() if jcur_file.exists() else None
                raw = _journal_new_lines(plan["unit"], jcur_file,
                                         window=args.window, tail=args.tail)
                lines, _ = _parse_with_carry(raw, source=f"journalctl:{plan['unit']}",
                                             last_ts=None)
            else:
                continue
        except Exception as exc:
            print(f"{app}: collect-failed {exc}")
            failures += 1
            continue
        # The previous POST of these bytes failed, possibly AFTER vlogs stored
        # them (QFLX-116). The record is consumed either way: it is used only
        # when this cycle provably re-read the very same bytes.
        flag = new_cur.pop("unconfirmed", None) if new_cur is not None else None
        if flag is not None and lines:
            if _same_bytes_again(flag, span):
                lines, dropped = _drop_already_stored(port, app, lines, flag)
                if dropped is None:
                    print(f"{app}: retry-dedup lookup failed, resending whole batch")
                elif dropped:
                    print(f"{app}: retry-dedup skipped {dropped} already-stored lines")
            else:
                print(f"{app}: retry-dedup skipped: file changed since the failed "
                      f"POST, resending whole batch")
        ok, detail = _post_jsonline(port, app, lines)
        if not ok:
            print(f"{app}: post-failed {detail}")
            failures += 1
            # File cursor stays where it was (the bytes are re-read next
            # cycle) but records which bytes this POST carried, so the
            # retry can dedup against vlogs if, and only if, they are
            # still the same bytes.
            record = _failed_batch_record(span)
            if new_cur is not None and cursors.get(app) and record:
                cursors[app] = {**cursors[app], "unconfirmed": record}
                _save_cursors(cursors_path, cursors)
            # Un-advance: journalctl already rewrote its cursor file, so put
            # the old one back and these lines are retried next cycle.
            if jcur_file is not None:
                if jcur_prev is None:
                    jcur_file.unlink(missing_ok=True)
                else:
                    jcur_file.write_text(jcur_prev)
            continue
        if new_cur is not None:
            cursors[app] = new_cur
            _save_cursors(cursors_path, cursors)
        n = int(detail.split()[0]) if detail and detail.split()[0].isdigit() else 0
        total_lines += n
        if n > 0:
            print(f"{app}: {detail}")

    print(f"summary: apps={len(apps)} lines_indexed={total_lines} "
          f"failures={failures} skipped_dormant={skipped_dormant}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
