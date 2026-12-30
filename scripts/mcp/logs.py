#!/usr/bin/env python3
"""scripts/mcp/logs.py — tail named app logs in structured form.

Modes: --emit-json | --cron
Args:  --app <slug>|all  --since <duration>  --tail <n>

Routes per app class:
  - UCC apps with ~/.apps/<slug>/logs/  → tail canonical log file
  - systemd-class apps                  → journalctl --user -u <unit>
  - Docker UCC apps                     → ~/.apps/<slug>/logs/ if present
  - nginx                               → ~/.apps/nginx/logs/{access,error}.log
  - Maint pipeline                      → journalctl --user -u manitoba-maint-*

Output: list of {ts, level, message, source_file}.
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import log_privacy

HOME = Path.home()

# slug → routing plan
# Paths verified against seedbox (manitoba) state — keep in sync when apps move
# or rotate. (Homarr was decommissioned 2026-07-13 — replaced by qflix-dash.)
_FILE_LOGS = {
    "sonarr":          str(HOME / ".apps/sonarr/logs/sonarr.txt"),
    "sonarr2":         str(HOME / ".apps/sonarr2/logs/sonarr.txt"),
    "radarr":          str(HOME / ".apps/radarr/logs/radarr.txt"),
    "radarr2":         str(HOME / ".apps/radarr2/logs/radarr.txt"),
    "prowlarr":        str(HOME / ".apps/prowlarr/logs/prowlarr.txt"),
    "bazarr":          str(HOME / ".apps/bazarr/log/bazarr.log"),
    "bazarr2":         str(HOME / ".apps/bazarr2/logs/bazarr2.log"),
    "tautulli":        str(HOME / ".apps/tautulli/logs/tautulli.log"),
    "seerr":           str(HOME / ".apps/seerr/logs/seerr.log"),
    "kometa":          str(HOME / ".apps/kometa/config/logs/meta.log"),
    "buildarr":        str(HOME / ".apps/buildarr/logs/buildarr.log"),
    "recyclarr":       str(HOME / ".apps/recyclarr/logs/recyclarr.log"),
    "nginx":           str(HOME / ".apps/nginx/logs/error.log"),
    # unpackerr is an s6-supervised Docker container whose stdout is
    # unreachable (no docker.sock for this user); the bind-mounted file log is
    # the ONLY audit surface. It was dark 2026-05-22..2026-08-26 because the
    # app-unpackerr conf template wraps the general settings in a bogus
    # [[general]] TOML header, which silently voids log_file — the header was
    # removed on-box 2026-08-26 (a reinstall regenerates it; the conf carries
    # a comment saying what to re-delete). Rostered here so the collector's
    # `dark` calibration pages the next time it goes quiet.
    "unpackerr":       str(HOME / ".apps/unpackerr/unpackerr.log"),
    # qbittorrent's user systemd unit pipes stdout to a file (not the journal),
    # so journalctl --user -u qbittorrent.service is empty. The real engine log
    # lives at the path below and is rotated by qbit itself.
    "qbittorrent":     str(HOME / ".local/share/qBittorrent/logs/qbittorrent.log"),
    # Plex runs in a LinuxServer.io Docker container; /config maps to the
    # host path below. The log file has a non-ISO "Mon DD, YYYY HH:MM:SS.fff"
    # timestamp that the parser normalizes via _MONTH below.
    "plex":            str(HOME / ".config/plex/Library/Application Support/Plex Media Server/Logs/Plex Media Server.log"),
    # listmonk / tdarr-server / tdarr-node were routed to journalctl until
    # 2026-08-23. Their units set StandardOutput=append:<file> (written that way
    # by 43-listmonk-install.sh and 50-tdarr-install.sh), so the journal NEVER
    # held their stdout -- only systemd's own Started/Stopped lines. That read as
    # "journal-quiet app" for months and went fully dark the moment the tdarr
    # restart flap was fixed (2026-08-21), because restart churn was the only
    # thing journalctl had ever returned for them. Route to the files the units
    # actually write.
    "listmonk":        str(HOME / ".apps/listmonk/logs/listmonk.log"),
    "tdarr-server":    str(HOME / ".apps/tdarr/logs/server.log"),
    "tdarr-node":      str(HOME / ".apps/tdarr/logs/node.log"),
    # Nightly cron output of scripts/ops/listmonk-sync.py. Unrouted until
    # 2026-10-09, and unstamped: a 502 traceback from the 2026-10-02/03
    # Postgres outage sat in it with no date and re-alerted a week later as if
    # current. The script now prefixes every line with an ISO timestamp, which
    # the Python-logging pattern above parses.
    "listmonk-sync":   str(HOME / ".apps/listmonk/logs/sync.log"),
}

# Apps with date-rotated logs (no stable filename): resolve at scan time to the
# newest matching file. Glob is relative to HOME.
_GLOB_LOGS = {}

# Only units that actually set StandardOutput=journal belong here. Check
# `systemctl --user show <unit> -p StandardOutput` before adding one: a unit
# with StandardOutput=append routes to a file and must go in _FILE_LOGS.
_SYSTEMD_LOGS = {
    "maint-pusher":  "manitoba-maint-pusher.service",
    "maint-webhook": "manitoba-maint-webhook.service",
    "maint-window":  "manitoba-maint-window.service",
}

# Order matters: most-specific patterns first. Each pattern must define named
# groups `ts` (optional), `lvl` (optional), and `msg` (rest of line).
_TS_PATTERNS = [
    # .NET *arr / bazarr pipe form. Two variants:
    #   2026-05-15 09:30:09.7|Info|RssSyncService|message       (no padding)
    #   2026-05-15 09:34:33|INFO    |root            |message|  (bazarr padded)
    re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)"
        r"\|\s*(?P<lvl>[A-Za-z]+)\s*\|[^|]*\|(?P<msg>.*)$"
    ),
    # Tautulli dash form:   2026-05-15 03:36:18 - INFO    :: thread :: message
    re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?)"
        r"\s+-\s+(?P<lvl>[A-Z]+)\s+(?P<msg>.*)$"
    ),
    # Maintainerr DD/MM/YYYY pipe form: [maintainerr]  |  15/05/2026 04:45:00  [INFO] [Comp] msg
    re.compile(
        r"^\[\w+\]\s*\|\s*(?P<ts>\d{2}/\d{2}/\d{4}\s+\d{2}:\d{2}:\d{2})"
        r"\s+\[(?P<lvl>[A-Z]+)\]\s+(?P<msg>.*)$"
    ),
    # Kometa bracket-ts form: [2026-05-15 03:33:12,510] [kometa.py:480] [INFO] msg
    re.compile(
        r"^\[(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[.,]\d+)\]"
        r"\s+.{0,80}?\[(?P<lvl>[A-Z]+)\]\s*(?P<msg>.*)$"
    ),
    # Python-logging form:  2026-05-15 04:30:13,104 mod:pid logger [INFO] message
    # An optional explicit zone (Z, +00:00, +0200) is part of ts so
    # _normalize_ts can convert it to UTC (listmonk-sync emits +00:00).
    re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[.,]\d+(?:Z|[+-]\d{2}:?\d{2})?)"
        r"\s+.{0,80}?\[(?P<lvl>[A-Z]+)\]\s*(?P<msg>.*)$"
    ),
    # Seerr (winston) form: "2026-10-10T04:42:00.036Z [info][Jobs]: msg".
    # Explicit Z. Before QFLX-44 this fell to the fallback pattern, whose ts
    # class has no "." and so dropped the fraction + Z into the message.
    re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d+Z)"
        r"\s+\[(?P<lvl>[A-Za-z]+)\](?P<msg>.*)$"
    ),
    # Unpackerr form: "[INFO] 2026/10/05 13:15:32 [Radarr] msg". Zone-less
    # Go-stdlib stamp AFTER the level; must precede the bracket-no-ts form or
    # the date is swallowed into the message and the line is stamped with the
    # ingest clock.
    re.compile(
        r"^\[(?P<lvl>[A-Z]{2,8})\]\s+(?P<ts>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2})"
        r"\s+(?P<msg>.*)$"
    ),
    # Bracket-no-ts form (recyclarr): [INF] anime: All quality profiles ...
    re.compile(r"^\[(?P<lvl>[A-Z]{2,8})\]\s*(?P<msg>.*)$"),
    # qBittorrent paren-letter form: (I) 2026-05-16T07:00:16 - WebAPI login...
    # Letter codes: I=Info, W=Warning, C=Critical, N=Notification.
    re.compile(
        r"^\((?P<lvl>[IWCN])\)\s+(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})"
        r"\s+-\s+(?P<msg>.*)$"
    ),
    # Plex Media Server form: "May 20, 2026 16:48:34.248 [tid] LEVEL - msg"
    # Levels seen: DEBUG, VERBOSE, INFO, WARN, ERROR. _normalize_ts rewrites
    # the "Mon DD, YYYY" head into ISO.
    re.compile(
        r"^(?P<ts>[A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+\d{2}:\d{2}:\d{2}\.\d{3})"
        r"\s+\[\d+\]\s+(?P<lvl>[A-Z]+)\s+-\s+(?P<msg>.*)$"
    ),
    # Go stdlib log form (listmonk): "2026/08/23 02:00:04.753761 file.go:95: msg"
    # No level token — Go's logger does not emit one, so these land as `unknown`
    # with a REAL timestamp, which is what matters: an unstamped line inherits
    # the ingest clock and resurfaces as a phantom "recent" error (see the
    # carry-forward note in collect_for).
    re.compile(
        r"^(?P<ts>\d{4}/\d{2}/\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?)"
        r"\s+(?P<msg>.*)$"
    ),
    # Fallback ts-only forms (kept for journalctl short-iso lines that the
    # bracket variants above already handle):
    re.compile(
        r"^(?P<ts>\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[Z+\-:0-9]*)"
        r"\s*\[?(?P<lvl>[A-Z][a-zA-Z]+)?\]?\s*(?P<msg>.*)$"
    ),
]

# Map captured level → canonical uppercase tag. Anything not listed passes
# through .upper() unchanged, so unknown future levels still get a real value
# rather than collapsing to 'unknown'.
_LEVEL_NORMALIZE = {
    "INFO": "INFO", "INF": "INFO",
    "WARN": "WARN", "WARNING": "WARN", "WRN": "WARN",
    "ERROR": "ERROR", "ERR": "ERROR",
    "DEBUG": "DEBUG", "DBG": "DEBUG", "TRACE": "TRACE", "TRC": "TRACE",
    "FATAL": "FATAL", "CRITICAL": "FATAL", "CRIT": "FATAL",
    # Single-letter qBittorrent codes — mapped to closest canonical level.
    "I": "INFO", "N": "INFO", "W": "WARN", "C": "FATAL",
}


def _resolve_glob(pattern: str) -> str | None:
    """Return the newest file matching the HOME-relative glob, or None."""
    import glob
    matches = glob.glob(str(HOME / pattern))
    if not matches:
        return None
    return max(matches, key=os.path.getmtime)


def route(app: str) -> dict:
    if app in _FILE_LOGS:
        return {"kind": "file", "path": _FILE_LOGS[app]}
    if app in _GLOB_LOGS:
        resolved = _resolve_glob(_GLOB_LOGS[app])
        return {"kind": "file", "path": resolved or str(HOME / _GLOB_LOGS[app])}
    if app in _SYSTEMD_LOGS:
        return {"kind": "journalctl", "unit": _SYSTEMD_LOGS[app]}
    return {"kind": "unsupported", "app": app}


def _normalize_level(raw: str | None) -> str:
    if not raw:
        return "unknown"
    up = raw.upper()
    return _LEVEL_NORMALIZE.get(up, up)


# -- Zone policy (QFLX-44) ----------------------------------------------------
# VictoriaLogs reads a zone-less _time as UTC. Several apps write zone-less
# LOCAL (box = Europe/Amsterdam, CEST +02:00) stamps, so every such line landed
# 2h in the FUTURE (the 2026-10-09 listmonk restart: 06:01 CEST stored as
# 06:01Z). Fix = say, per source, what a zone-less stamp MEANS, and convert to
# true UTC here. A stamp that carries its own zone (Z, +02:00) always wins.
#
# Values: "UTC"   zone-less stamp is already UTC
#         "LOCAL" zone-less stamp is box-local time (box_tz(), read once)
#         "ZONED" every line carries an explicit zone; the value is only
#                 consulted for a zone-less stray, which is read as UTC
#         "none"  source writes no stamp; the ingest clock stamps the line
# Classified 2026-10-10 by sampling each live file and comparing the last
# stamp against `date -u` and the file mtime (tests/unit/test_log_zones.py
# holds one fixture per format). nginx was EMPTY on the box that day; its
# error.log is documented to use the server's local time.
SOURCE_ZONE = {
    # .NET *arr + bazarr: local wall clock, no zone token.
    "sonarr": "LOCAL", "sonarr2": "LOCAL", "radarr": "LOCAL", "radarr2": "LOCAL",
    "prowlarr": "LOCAL", "bazarr": "LOCAL", "bazarr2": "LOCAL",
    # Python apps that log local time.
    "kometa": "LOCAL", "buildarr": "LOCAL",
    # Go / Node apps that log local time.
    "listmonk": "LOCAL", "unpackerr": "LOCAL", "tdarr-server": "LOCAL",
    "tdarr-node": "LOCAL", "qbittorrent": "LOCAL", "nginx": "LOCAL",
    # tautulli: the container build logged UTC; the native build (QFLX-34, swap
    # 2026-10-10 ~18:31Z) logs box-local. Stamp 10:32:27 at 08:32Z, mtime
    # 10:32:47+0200 (QFLX-51).
    "tautulli": "LOCAL",
    # Proven UTC: the stamp matched `date -u` / mtime.
    "plex": "UTC",
    # Explicit zone on every line.
    "seerr": "ZONED", "listmonk-sync": "ZONED",
    "maint-pusher": "ZONED", "maint-webhook": "ZONED", "maint-window": "ZONED",
    # No stamp in the file at all.
    "recyclarr": "none",
}
# A source missing from the table is assumed to log box-local time: the common
# case on this box, and a wrong guess is one the vlogs-time-integrity canary
# reports by name.
DEFAULT_ZONE = "LOCAL"

_UTC = timezone.utc


@functools.lru_cache(maxsize=1)
def box_tz():
    """The box's timezone, read ONCE per process.

    Order: QFLIX_LOG_TZ (tests/override), /etc/timezone, the /etc/localtime
    symlink target, timedatectl, $TZ. If none resolves we fall back to UTC and
    say so on stderr: silently guessing is how the original bug happened.
    """
    cands = [os.environ.get("QFLIX_LOG_TZ")]
    try:
        cands.append(Path("/etc/timezone").read_text().strip())
    except OSError:
        pass
    try:
        tgt = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in tgt:
            cands.append(tgt.split("zoneinfo/", 1)[1])
    except OSError:
        pass
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "Timezone", "--value"],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            cands.append(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    cands.append(os.environ.get("TZ"))
    for name in cands:
        if not name:
            continue
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            continue
    print("logs.py: box timezone unresolved, assuming UTC", file=sys.stderr)
    return _UTC


def _app_for_source(source: str) -> str | None:
    """Reverse-map a source (file path or 'journalctl:<unit>') to its app slug."""
    for app, path in _FILE_LOGS.items():
        if path == source:
            return app
    for app, unit in _SYSTEMD_LOGS.items():
        if source == f"journalctl:{unit}":
            return app
    for app, pat in _GLOB_LOGS.items():
        if source == str(HOME / pat):
            return app
    return None


def zone_policy_for(source: str) -> str:
    return SOURCE_ZONE.get(_app_for_source(source) or "", DEFAULT_ZONE)


def _tz_for_policy(policy: str):
    """tzinfo that a ZONE-LESS stamp under `policy` is expressed in. An IANA
    name is accepted too, so a future source can say 'America/New_York'."""
    if policy == "LOCAL":
        return box_tz()
    if policy in ("UTC", "ZONED", "none"):
        return _UTC
    try:
        return ZoneInfo(policy)
    except (ZoneInfoNotFoundError, ValueError):
        return box_tz()


_MONTH_ABBR = {
    "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
    "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
    "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
}


def _normalize_ts(raw: str | None, tz=None) -> str | None:
    """Coerce assorted log timestamp shapes to ISO-8601 UTC (...Z).

    Handles space-as-T, comma-millis, DD/MM/YYYY (maintainerr), 'Mon DD, YYYY
    HH:MM:SS.fff' (Plex) and Go's YYYY/MM/DD. A stamp with an explicit zone is
    converted exactly; a ZONE-LESS stamp is read in `tz` (default: box_tz())
    and converted to UTC, so the stored _time is the instant it was written.
    """
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    # Plex: "May 20, 2026 16:48:34.248" -> "2026-05-20T16:48:34.248"
    m = re.match(r"^([A-Z][a-z]{2})\s+(\d{1,2}),\s+(\d{4})\s+(\d{2}:\d{2}:\d{2}\.\d{3})$", s)
    if m:
        mon_name, day, yyyy, hms = m.groups()
        mm = _MONTH_ABBR.get(mon_name, "01")
        return _to_utc(f"{yyyy}-{mm}-{int(day):02d}T{hms}", tz)
    # Go stdlib (listmonk): "2026/08/23 02:00:04.753761" -> "2026-08-23T02:00:04.753761"
    m = re.match(r"^(\d{4})/(\d{2})/(\d{2})[T ](\d{2}:\d{2}:\d{2}.*)$", s)
    if m:
        yyyy, mm, day, rest = m.groups()
        return _to_utc(f"{yyyy}-{mm}-{day}T{rest}", tz)
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})[T ](\d{2}:\d{2}:\d{2})(.*)$", s)
    if m:
        day, mm, yyyy, hms, rest = m.groups()
        s = f"{yyyy}-{mm}-{day}T{hms}{rest}"
    if " " in s and "T" not in s:
        s = s.replace(" ", "T", 1)
    if "," in s:
        s = s.replace(",", ".", 1)
    return _to_utc(s, tz)


_ZONED = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})$")
_NAIVE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(\.\d+)?$")


def _to_utc(s: str, tz=None) -> str:
    """ISO-ish string -> '...Z' UTC. Explicit zone wins; zone-less is read in
    `tz` (None -> box_tz()). Unparseable shapes pass through untouched.

    DST: a zone-less local stamp in the spring-forward gap (02:30 on the
    transition night) takes the pre-transition offset; one in the fall-back
    overlap (02:30 occurs twice) takes the FIRST occurrence (fold=0, CEST).
    Both are inherent to a zone-less wall clock; the canary's future and
    duplicate checks bound the damage to one hour, once a year.
    """
    m = _ZONED.match(s)
    if m:
        base, frac, zone = m.groups()
        try:
            dt = datetime.strptime(base, "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return s
        if zone != "Z":
            sign = 1 if zone[0] == "+" else -1
            digits = zone[1:].replace(":", "")
            dt -= sign * timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        return dt.strftime("%Y-%m-%dT%H:%M:%S") + (frac or "") + "Z"
    m = _NAIVE.match(s)
    if not m:
        return s
    base, frac = m.groups()
    try:
        dt = datetime.strptime(base, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return s
    dt = dt.replace(tzinfo=tz if tz is not None else box_tz()).astimezone(_UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + (frac or "") + "Z"


# Tdarr colourises its log FILE, not just its tty: every line begins with a raw
# SGR escape, e.g. "\x1b[33m[2026-08-23T20:36:48.935] [WARN] Tdarr_Server - ...".
# Every _TS_PATTERNS entry is ^-anchored, so the escape alone defeated all of
# them and the whole file would have landed ts=None/level=unknown -- which the
# carry-forward in collect_for then stamps with the INGEST clock, resurfacing
# old lines as phantom-recent errors. Strip SGR first; the existing Kometa
# bracket-ts pattern then matches Tdarr exactly, with no new regex.
_ANSI_SGR = re.compile(r"\x1b\[[0-9;]*m")


# -- Member identity (QFLX-137) -----------------------------------------------

@functools.lru_cache(maxsize=1)
def member_list() -> tuple[tuple[str, ...], str | None]:
    """(member names, why they are unavailable or None), read once per run.

    The failure is cached too: parse_line asks for every line, and a locked
    database would cost its timeout each time.
    """
    try:
        return tuple(log_privacy.load_members()), None
    except log_privacy.MemberListUnavailable as exc:
        return (), str(exc)


def held_back(app: str) -> str | None:
    """Why `app`'s log must not be collected now, or None."""
    if app not in log_privacy.HOLD_BACK:
        return None
    cause = member_list()[1]
    return f"held-back member list unavailable: {cause}" if cause else None


def parse_line(line: str, *, source: str, zone: str | None = None) -> dict:
    """`zone` overrides the per-source policy for ZONE-LESS stamps (tests)."""
    tz = _tz_for_policy(zone or zone_policy_for(source))
    line = _ANSI_SGR.sub("", line.rstrip("\n"))
    for pat in _TS_PATTERNS:
        m = pat.match(line)
        if m:
            gd = m.groupdict()
            level = _normalize_level(gd.get("lvl"))
            message = gd.get("msg") or ""
            # The last pattern takes any capitalised word for the level. In a
            # line without one that can be a name or the first half of an
            # email: then everything after the time stamp is the message.
            if pat is _TS_PATTERNS[-1] and gd.get("lvl"):
                rest = line[m.end("ts"):].strip()
                word = rest[:len(rest) - len(message)]
                members = member_list()[0]
                if (log_privacy.mask(rest, members)
                        != word + log_privacy.mask(message, members)):
                    level, message = "unknown", rest
            return {
                "ts": _normalize_ts(gd.get("ts"), tz),
                "level": level,
                "message": log_privacy.mask(message, member_list()[0]),
                "source_file": source,
            }
    return {"ts": None, "level": "unknown",
            "message": log_privacy.mask(line, member_list()[0]),
            "source_file": source}


_DURATION_RE = re.compile(r"^(\d+)([smhd])$")
_DEFAULT_SINCE_S = 24 * 3600


def _since_seconds(since: str) -> int:
    """`--since` as seconds. Garbage falls back to 24h rather than to zero, so
    a malformed arg can never widen the window to "everything, forever"."""
    m = _DURATION_RE.match((since or "").strip())
    if not m:
        return _DEFAULT_SINCE_S
    return int(m.group(1)) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


def _tail_file(path: str, n: int) -> list[str]:
    if not os.path.exists(path):
        return []
    from collections import deque
    with open(path, encoding="utf-8", errors="ignore") as f:
        return list(deque(f, maxlen=n))


def _file_is_dormant(path: str, *, max_age_s: int) -> bool:
    """True iff the file exists but nothing has been appended within the window.

    WHY THIS IS LOAD-BEARING AND NOT AN OPTIMISATION. `--since` reached only the
    journalctl branch; the file branch tailed the last N lines regardless of
    age. Callers that grade an app on `len(lines)` -- qflix-collect.py's
    log-coverage ledger is one -- therefore read every file-routed app as LIVE
    for as long as its log file merely exists and is non-empty. These are
    append-only files systemd never truncates and logrotate only touches at
    50 MB, so "non-empty" is permanent: a file-routed app could die and the
    coverage ledger would never once report it dark.

    That mattered the moment three apps moved journalctl -> file on 2026-08-23:
    without this, the fix would have traded a permanent false DARK for a
    permanent false LIVE, on the exact signal used as evidence for the move.
    mtime, not per-line timestamps, on purpose -- lines carry no reliable ts
    (continuation lines carry none at all) and the file branch's whole job is to
    hand those to a parser that stamps them.
    """
    try:
        return (time.time() - os.path.getmtime(path)) > max_age_s
    except OSError:
        return False


def _journalctl(unit: str, since: str, n: int) -> list[str]:
    cmd = ["journalctl", "--user", "-u", unit, "--since", f"{since} ago",
           "-n", str(n), "--output", "short-iso", "--no-pager"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return []
    if proc.returncode != 0:
        return []
    # journalctl prints "-- No entries --" when the window is empty. That
    # placeholder line has no semantic value and otherwise lands in vlogs
    # as level=unknown noise.
    return [ln for ln in proc.stdout.splitlines()
            if ln.strip() != "-- No entries --"]


def collect_for(app: str, *, since: str, tail: int) -> dict:
    held = held_back(app)
    if held:
        return {"app": app, "error": held, "lines": []}
    plan = route(app)
    if plan["kind"] == "file":
        # Honour --since here so the file branch answers the same question the
        # journalctl branch does. Without it a dormant append-only log reads as
        # live forever. See _file_is_dormant.
        if _file_is_dormant(plan["path"], max_age_s=_since_seconds(since)):
            lines = []
        else:
            lines = _tail_file(plan["path"], tail)
        source = plan["path"]
    elif plan["kind"] == "journalctl":
        lines = _journalctl(plan["unit"], since, tail)
        source = f"journalctl:{plan['unit']}"
    else:
        return {"app": app, "error": "unsupported", "lines": []}
    # Stack-trace / continuation lines have no parseable timestamp (parse_line
    # returns ts=None). Without help the vlogs ingester stamps them with the
    # current INGEST time — so a re-tailed old exception block (e.g. a stale
    # "Connection refused (127.0.0.1:17007)") resurfaces as a phantom "recent"
    # error and corrupts the error-rate signal (this masked the 2026-06-25
    # SAB/Plex fixes and misled the council audit). Carry the preceding
    # timestamped line's ts forward so a continuation line inherits its parent
    # entry's time instead of looking brand-new on every 5-min re-tail.
    parsed: list[dict] = []
    last_ts = None
    for line in lines:
        if not line.strip():
            continue
        rec = parse_line(line, source=source)
        if rec["ts"] is None:
            rec["ts"] = last_ts
        else:
            last_ts = rec["ts"]
        parsed.append(rec)
    return {
        "app": app,
        "source": source,
        "lines": parsed,
    }


_SELF_TEST_CASES = [
    # (label, raw_line, expected_level)
    ("arr-pipe",
     "2026-05-15 09:30:09.7|Info|RssSyncService|RSS Sync Completed.",
     "INFO"),
    ("arr-pipe-warn",
     "2026-05-15 09:29:59.2|Warn|Cardigann|Request failed.",
     "WARN"),
    ("arr-pipe-error",
     "2026-05-15 01:23:45.0|Error|ImportFailedCommand|Import failed",
     "ERROR"),
    ("bazarr-pipe-padded",
     "2026-05-15 09:34:33|INFO    |root                            |Using tvsubtitles|",
     "INFO"),
    ("bazarr-pipe-padded-error",
     "2026-05-15 09:34:33|ERROR   |root                            |trailing trace|",
     "ERROR"),
    ("kometa-bracket-ts",
     "[2026-05-15 03:33:12,510] [kometa.py:480]             [INFO]     | Version 2.3.1.4 |",
     "INFO"),
    ("maintainerr-ddmmyyyy",
     "[maintainerr]  |  15/05/2026 04:45:00  [INFO] [OverlayProcessorService] Started",
     "INFO"),
    ("maintainerr-error",
     "[maintainerr]  |  15/05/2026 04:45:00  [ERROR] [SomeService] Boom",
     "ERROR"),
    ("tautulli-dash",
     "2026-05-15 03:36:18 - INFO    :: ThreadPoolExecutor-2_2 : Tautulli Config :: Writing",
     "INFO"),
    ("tautulli-warning",
     "2026-05-15 03:36:18 - WARNING :: Worker :: Slow query",
     "WARN"),
    ("buildarr-bracket",
     "2026-05-15 04:30:13,104 buildarr:2651442 buildarr.cli.run [INFO] <sonarr> done",
     "INFO"),
    ("recyclarr-no-ts",
     "[INF] anime: All quality profiles are up to date!",
     "INFO"),
    ("recyclarr-warn",
     "[WRN] partial sync skipped",
     "WARN"),
    ("qbit-info",
     "(I) 2026-05-16T07:00:16 - WebAPI login success. IP: ::ffff:127.0.0.1",
     "INFO"),
    ("qbit-notification",
     "(N) 2026-05-16T07:00:16 - Torrent removed. Torrent: \"Foo\"",
     "INFO"),
    ("qbit-warning",
     "(W) 2026-05-16T07:00:16 - Tracker error: bad gateway",
     "WARN"),
    ("qbit-critical",
     "(C) 2026-05-16T07:00:16 - Disk write failed",
     "FATAL"),
    ("plex-info",
     "May 20, 2026 16:48:34.248 [140036551703352] INFO - Plex Media Server v1.43.2.10687",
     "INFO"),
    ("plex-error",
     "May 20, 2026 16:48:34.248 [140036551703352] ERROR - Failure loading codec",
     "ERROR"),
    ("plex-warn",
     "May 20, 2026 16:48:34.248 [140036551703352] WARN - Could not refresh metadata",
     "WARN"),
    ("journalctl-iso",
     "2026-05-15T10:11:12+0000 some-host process: Started",
     "unknown"),
]


def _self_test() -> int:
    failures = []
    for label, line, expected in _SELF_TEST_CASES:
        parsed = parse_line(line, source="<test>")
        if parsed["level"] != expected:
            failures.append(
                f"  FAIL {label}: got level={parsed['level']!r} expected={expected!r} "
                f"line={line[:80]!r}"
            )
        else:
            print(f"  OK   {label}: level={parsed['level']}")
    if failures:
        print("\n".join(failures), file=sys.stderr)
        print(f"\nFAIL: {len(failures)}/{len(_SELF_TEST_CASES)} cases", file=sys.stderr)
        return 1
    print(f"\nPASS: {len(_SELF_TEST_CASES)}/{len(_SELF_TEST_CASES)} cases")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--emit-json", action="store_true")
    g.add_argument("--cron", action="store_true")
    g.add_argument("--self-test", action="store_true",
                   help="run inline regex coverage tests and exit")
    ap.add_argument("--list-apps", action="store_true",
                    help="print routing tables and exit")
    ap.add_argument("--app", help="slug or 'all'")
    ap.add_argument("--since", default="24h")
    ap.add_argument("--tail", type=int, default=5000)
    args = ap.parse_args()

    if args.self_test:
        return _self_test()

    if args.list_apps:
        out = {
            "file_apps": sorted(_FILE_LOGS.keys()),
            "glob_apps": sorted(_GLOB_LOGS.keys()),
            "systemd_apps": sorted(_SYSTEMD_LOGS.keys()),
        }
        if args.emit_json:
            json.dump(out, sys.stdout, default=str)
            sys.stdout.write("\n")
        return 0
    if not args.app:
        ap.error("--app required (unless --list-apps)")

    if args.app == "all":
        apps = list(_FILE_LOGS) + list(_GLOB_LOGS) + list(_SYSTEMD_LOGS)
        result = {a: collect_for(a, since=args.since, tail=args.tail) for a in apps}
    else:
        result = collect_for(args.app, since=args.since, tail=args.tail)

    if args.emit_json:
        json.dump(result, sys.stdout, default=str)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
