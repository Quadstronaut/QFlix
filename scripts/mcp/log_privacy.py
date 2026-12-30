#!/usr/bin/env python3
"""scripts/mcp/log_privacy.py: mask member identity in log text (QFLX-137).

Command: --filter reads standard input and writes masked lines.

The member list is read from the live Tautulli and Seerr databases, held only
in memory, and never written anywhere.
"""
from __future__ import annotations

import argparse
import functools
import ipaddress
import re
import sqlite3
import sys
from pathlib import Path

# Apps whose logs are not collected while the member list cannot be read.
HOLD_BACK = {"seerr", "tautulli", "plex", "listmonk", "nginx"}

# Names shorter than this are masked only next to a word that marks a user.
_SHORT = 5


class MemberListUnavailable(Exception):
    """The member list cannot be read. The text names a file, never content."""


# -- Member list --------------------------------------------------------------

# Each query yields (is_operator, name, name, ...).
_TAUTULLI_SQL = ("SELECT IFNULL(is_admin, 0) = 1, username, friendly_name, email "
                 "FROM users")
_SEERR_SQL = ('SELECT id = 1, email, username, plexUsername, jellyfinUsername '
              'FROM "user"')

# Tautulli's built-in placeholder row, not a person.
_PLACEHOLDERS = {"local"}


def _read(path: Path, sql: str) -> tuple[set, set]:
    """(member names, operator names) from one database."""
    members: set = set()
    operator: set = set()
    try:
        con = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True,
                              timeout=5)
        try:
            for is_operator, *names in con.execute(sql):
                clean = {str(n).strip() for n in names if n}
                clean = {n for n in clean if n and n.lower() not in _PLACEHOLDERS}
                (operator if is_operator else members).update(clean)
        finally:
            con.close()
    except (sqlite3.Error, OSError) as exc:
        # The exception text can quote a cell value: report the type only.
        raise MemberListUnavailable(
            "cannot read %s (%s)" % (path.name, type(exc).__name__)) from None
    if not members:
        raise MemberListUnavailable("no members in %s" % path.name)
    return members, operator


@functools.lru_cache(maxsize=4)
def _load(tautulli_db: Path, seerr_db: Path) -> tuple:
    t_members, t_operator = _read(tautulli_db, _TAUTULLI_SQL)
    s_members, s_operator = _read(seerr_db, _SEERR_SQL)
    operator = {n.lower() for n in t_operator | s_operator}
    return tuple(sorted(n for n in t_members | s_members
                        if n.lower() not in operator))


def load_members(tautulli_db: Path | None = None,
                 seerr_db: Path | None = None) -> list[str]:
    """Names and emails of members, read once per process.

    Raises MemberListUnavailable. A failure is not remembered.
    """
    apps = Path.home() / ".apps"
    return list(_load(Path(tautulli_db or apps / "tautulli" / "tautulli.db"),
                      Path(seerr_db or apps / "seerr" / "db" / "db.sqlite3")))


# -- Rules --------------------------------------------------------------------

# "%40" covers query strings. The excluded endings are systemd units and
# image file names, which have the same shape.
_EMAIL = re.compile(
    r"[\w.+'%-]+(?:@|%40)(?:[\w-]+\.)+(?!(?:service|png|jpg)\b)[^\W\d_]{2,}",
    re.IGNORECASE)

# Any run holding two colons; ipaddress decides whether it is an address.
_IPV6 = re.compile(
    r"(?<![0-9A-Fa-f:.])[0-9A-Fa-f.]*:[0-9A-Fa-f.]*:[0-9A-Fa-f:.]*(?!\w)")
_IPV6_GLOBAL = ipaddress.ip_network("2000::/3")

# Plex host names carry the address with dashes: 8-8-8-8.<hash>.plex.direct
_PLEX_DIRECT = re.compile(
    r"(?<![\w-])([0-9a-f]{0,4}(?:-[0-9a-f]{0,4}){2,7})(?=\.[0-9a-f]{32}\.plex\.direct)",
    re.IGNORECASE)

_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
_VERSION_BEFORE = re.compile(
    r"(?:\bversion[\"']?\s*[:=]?\s*[\"']?|(?<![A-Za-z])v)$", re.IGNORECASE)

_MARKER = (r"(?:user|username|user_name|friendly_name|friendlyname|plexusername"
           r"|jellyfinusername|displayname|requestedby|requested by)")


def _is_public(text: str) -> bool:
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    # ::/8 and the like would turn "Foo::add" into an address.
    if ip.version == 6 and ip not in _IPV6_GLOBAL:
        return False
    return ip.is_global


def _sub_ipv6(match: re.Match) -> str:
    text = match.group(0)
    head = tail = ""
    # A single colon or a dot at either end is punctuation; "::" is address.
    while text.startswith(".") or (text.startswith(":")
                                   and not text.startswith("::")):
        head, text = head + text[0], text[1:]
    while text.endswith(".") or (text.endswith(":") and not text.endswith("::")):
        tail, text = text[-1] + tail, text[:-1]
    if _is_public(text):
        return head + "<ip>" + tail
    # "Remote:2606:..." matches from the label's last hex letter on. Drop that
    # first group and look again, but never on a real private address, whose
    # rest could look public (fd00:2606::1).
    label, colon, rest = text.partition(":")
    if label and _starts_with_label(match, text) and _is_public(rest):
        return head + label + colon + "<ip>" + tail
    return match.group(0)


def _starts_with_label(match: re.Match, text: str) -> bool:
    if match.start() and re.match(r"\w", match.string[match.start() - 1]):
        return True
    try:
        return ipaddress.ip_address(text).is_reserved
    except ValueError:
        return True


def _sub_plex_direct(match: re.Match) -> str:
    text = match.group(1)
    if _is_public(text.replace("-", ".")) or _is_public(text.replace("-", ":")):
        return "<ip>"
    return match.group(0)


def _sub_ipv4(match: re.Match) -> str:
    before = match.string[max(0, match.start() - 16):match.start()]
    if _VERSION_BEFORE.search(before) or not _is_public(match.group(0)):
        return match.group(0)
    return "<ip>"


@functools.lru_cache(maxsize=4)
def _name_patterns(members: tuple) -> tuple:
    """(pattern, replacement) pairs for the names, longest name first."""
    out = []
    for name in sorted({m for m in members if m}, key=lambda n: (-len(n), n)):
        word = r"(?<!\w)" + re.escape(name) + r"(?!\w)"
        if len(name) >= _SHORT:
            out.append((re.compile(word, re.IGNORECASE), "<member>"))
            continue
        # Marker before the name: "user bo", "username='bo'".
        out.append((re.compile(
            r"((?<![A-Za-z])" + _MARKER + r"(?![A-Za-z])[\s\"':=(\[]{0,6})" + word,
            re.IGNORECASE), r"\1<member>"))
        # Marker after the name: "bo (user)".
        out.append((re.compile(
            word + r"(?=[\s\"')\](]{1,4}" + _MARKER + r"(?![A-Za-z]))",
            re.IGNORECASE), "<member>"))
    return tuple(out)


def mask(text: str, members: list[str]) -> str:
    """Replace emails, then public addresses, then member names."""
    text = _EMAIL.sub("<email>", text)
    text = _PLEX_DIRECT.sub(_sub_plex_direct, text)
    text = _IPV6.sub(_sub_ipv6, text)
    text = _IPV4.sub(_sub_ipv4, text)
    for pattern, replacement in _name_patterns(tuple(members)):
        text = pattern.sub(replacement, text)
    return text


# -- Filter command -----------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--filter", action="store_true", required=True,
                    help="mask standard input")
    ap.parse_args(argv)
    try:
        members = load_members()
    except MemberListUnavailable as exc:
        # Nothing is written: unmasked text must never pass through.
        print("log_privacy: member list unavailable: %s" % exc, file=sys.stderr)
        return 1
    for raw in sys.stdin.buffer:
        line = raw.decode("utf-8", errors="replace")
        sys.stdout.buffer.write(mask(line, members).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
