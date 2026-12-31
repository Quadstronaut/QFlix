"""Tests for scripts/mcp/log_privacy.py (QFLX-137). All identities invented."""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HERE / "scripts" / "mcp"))

import log_privacy  # noqa: E402

MEMBERS = ["Zelda Quimby", "Marigold", "bo", "Quin"]


def _make_dbs(home: Path, tautulli_rows=None, seerr_rows=None):
    tdb = home / ".apps/tautulli/tautulli.db"
    sdb = home / ".apps/seerr/db/db.sqlite3"
    tdb.parent.mkdir(parents=True)
    sdb.parent.mkdir(parents=True)
    if tautulli_rows is None:
        tautulli_rows = [
            (0, "Local", None, None, 0),
            (1, "operatorname", "Operator Person", "op@example.org", 1),
            (2, "marigold77", "Marigold", "mari@example.org", 0),
        ]
    if seerr_rows is None:
        seerr_rows = [
            (1, "op@example.org", "operatorname", "operatorname", None),
            (2, "zq@example.org", "zeldaq", "ZeldaPlex", "ZeldaJelly"),
        ]
    con = sqlite3.connect(tdb)
    con.execute("CREATE TABLE users (user_id INTEGER, username TEXT, "
                "friendly_name TEXT, email TEXT, is_admin INTEGER)")
    con.executemany("INSERT INTO users VALUES (?,?,?,?,?)", tautulli_rows)
    con.commit()
    con.close()
    con = sqlite3.connect(sdb)
    con.execute('CREATE TABLE "user" (id INTEGER PRIMARY KEY, email TEXT, '
                "username TEXT, plexUsername TEXT, jellyfinUsername TEXT)")
    con.executemany('INSERT INTO "user" VALUES (?,?,?,?,?)', seerr_rows)
    con.commit()
    con.close()
    return tdb, sdb


# -- member list --------------------------------------------------------------

def test_load_members_reads_both_and_leaves_out_the_operator(tmp_path):
    tdb, sdb = _make_dbs(tmp_path)
    names = log_privacy.load_members(tdb, sdb)
    for want in ("marigold77", "Marigold", "mari@example.org", "zq@example.org",
                 "zeldaq", "ZeldaPlex", "ZeldaJelly"):
        assert want in names
    for absent in ("operatorname", "Operator Person", "op@example.org", "Local", ""):
        assert absent not in names


@pytest.mark.parametrize("broken", ["missing", "empty", "garbage", "locked"])
@pytest.mark.parametrize("which", [0, 1])
def test_load_members_unavailable(tmp_path, broken, which):
    dbs = _make_dbs(tmp_path)
    target = dbs[which]
    lock = None
    if broken == "missing":
        target.unlink()
    elif broken == "garbage":
        target.write_bytes(b"not a database" * 100)
    else:
        con = sqlite3.connect(target)
        if broken == "empty":
            con.execute("DELETE FROM %s" % ("users" if which == 0 else '"user"'))
            con.commit()
            con.close()
        else:
            con.execute("BEGIN EXCLUSIVE")
            lock = con
    try:
        with pytest.raises(log_privacy.MemberListUnavailable) as err:
            log_privacy.load_members(*dbs)
    finally:
        if lock:
            lock.close()
    assert target.name in str(err.value)
    assert "marigold" not in str(err.value).lower()
    if broken == "missing":
        assert not target.exists()


def test_hold_back_set():
    assert log_privacy.HOLD_BACK == {"seerr", "tautulli", "plex", "listmonk", "nginx"}


# -- rules --------------------------------------------------------------------

@pytest.mark.parametrize("line,want", [
    ("mail to some.one+tag@mail.eu.example.org sent", "mail to <email> sent"),
    ("GET /x?e=some.one%40example.org HTTP", "GET /x?e=<email> HTTP"),
    ("from 8.8.8.8:443 ok", "from <ip>:443 ok"),
    ("client 8.8.8.8.", "client <ip>."),
    ("peer [2606:4700:4700::1111]:32400", "peer [<ip>]:32400"),
    ("ip:2606:4700:4700::1111 seen", "ip:<ip> seen"),
    # labels that end in, or consist of, hex letters
    ("Remote:2606:4700:4700::1111 seen", "Remote:<ip> seen"),
    ("source:2606:4700:4700::1111", "source:<ip>"),
    ("IPv6:2606:4700:4700::1111", "IPv6:<ip>"),
    ("face:2606:4700:4700::1111", "face:<ip>"),
    ("face:2606:4700:4700:0:0:0:0:1111", "face:<ip>"),
    # Plex writes the address into its host names
    ("https://8-8-8-8.%s.plex.direct:32400/x" % ("ab" * 16),
     "https://<ip>.%s.plex.direct:32400/x" % ("ab" * 16)),
    ("https://2606-4700-4700--1111.%s.plex.direct:32400" % ("ab" * 16),
     "https://<ip>.%s.plex.direct:32400" % ("ab" * 16)),
    ("MARIGOLD started playing", "<member> started playing"),
    ("request by zelda quimby.", "request by <member>."),
    ("user bo logged in", "user <member> logged in"),
    ("username='Quin' ok", "username='<member>' ok"),
    ('"friendly_name": "%s",' % "BO", '"friendly_name": "<member>",'),
])
def test_mask_replaces_identity(line, want):
    assert log_privacy.mask(line, MEMBERS) == want


def test_mask_ipv4_mapped_address():
    got = log_privacy.mask("mapped ::ffff:8.8.8.8 seen", MEMBERS)
    assert "8.8.8.8" not in got and "<ip>" in got


@pytest.mark.parametrize("line", [
    "listening on 127.0.0.1:8989 and 192.168.1.20 and 10.0.0.5",
    "tailnet 100.64.0.1 loopback ::1 link fe80::1 ula fd00::5",
    "ula fd00:2606:4700::1 link fe80:2606:4700::1",
    "https://192-168-1-20.%s.plex.direct:32400" % ("ab" * 16),
    "Sonarr version 2.3.1.4 starting",
    "updated to v2.3.1.4",
    "at 12:34:56 std::add Foo::bad mac 0a:1b:2c:3d:4e:5f",
    "Marigolds bloom",
    "a bo staff and a quin",
    "/home/operatorname/.apps/sonarr started by operatorname",
    # A systemd unit, not an address. Joined, so that the repo's own search for
    # personal addresses (test_no_pii_in_repo) does not take it for one.
    "user@" + "1000.service started",
])
def test_mask_leaves_other_text(line):
    assert log_privacy.mask(line, MEMBERS) == line


def test_mask_longest_name_first_and_without_members():
    assert log_privacy.mask("Zelda Quimby", ["Zelda", "Zelda Quimby"]) == "<member>"
    assert log_privacy.mask("Marigold a@example.org 8.8.8.8", []) == "Marigold <email> <ip>"


def test_mask_is_stable_when_repeated():
    once = log_privacy.mask("user bo a@example.org 8.8.8.8 Marigold", MEMBERS)
    assert log_privacy.mask(once, MEMBERS) == once


# -- filter command -----------------------------------------------------------

def _run_filter(home: Path, data: bytes):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    return subprocess.run(
        [sys.executable, str(HERE / "scripts" / "mcp" / "log_privacy.py"), "--filter"],
        input=data, capture_output=True, env=env, timeout=30)


def test_filter_masks_standard_input(tmp_path):
    _make_dbs(tmp_path)
    res = _run_filter(tmp_path, b"Marigold from 8.8.8.8\nzq@example.org \xff\nplain\n")
    assert res.returncode == 0, res.stderr
    assert res.stdout.decode("utf-8").splitlines() == [
        "<member> from <ip>", "<email> \ufffd", "plain"]


def test_filter_without_member_list_writes_nothing(tmp_path):
    res = _run_filter(tmp_path, b"Marigold from 8.8.8.8\n")
    assert res.returncode != 0
    assert res.stdout == b""
    assert b"tautulli.db" in res.stderr
    assert b"Marigold" not in res.stderr


# -- review agent -------------------------------------------------------------

REA_PS1 = HERE / "scripts" / "local-llm" / "qflix-rea.ps1"


def _remote_script() -> str:
    text = REA_PS1.read_text(encoding="utf-8").replace("\r\n", "\n")
    start = text.index("$bash = @'\n") + len("$bash = @'\n")
    return text[start:text.index("\n'@", start)]


def _collect_cap_source() -> str:
    script = _remote_script()
    start = script.index('MASK="')
    return script[start:script.index("\n}\n", start) + 3]


def test_rea_remote_output_is_piped_through_the_filter():
    body = _collect_cap_source()
    assert 'MASK="$HOME/scripts/mcp/log_privacy.py"' in body
    assert '( "$@" 2>&1 || true ) | python3 "$MASK" --filter > "$TMP/.masked.$name"' in body
    # every section reaches the output through that one function
    assert _remote_script().count('base64 -w0 > "$TMP/') == 1


def _git_bash():
    if os.name != "nt":
        return shutil.which("bash")
    for root, tail in (("USERPROFILE", "scoop/apps/git/current/bin/bash.exe"),
                       ("ProgramFiles", "Git/bin/bash.exe")):
        path = Path(os.environ.get(root, "")) / tail
        if path.is_file():
            return str(path)
    return None


def _run_collect_cap(home: Path, tmp: Path, cap: int, line: str) -> str:
    """One section through the shipped collect_cap; returns its decoded text."""
    bash = _git_bash()
    if bash is None:
        pytest.skip("needs Git Bash")
    mcp = home / "scripts" / "mcp"
    mcp.mkdir(parents=True)
    shutil.copy(HERE / "scripts" / "mcp" / "log_privacy.py", mcp)
    tmp.mkdir()
    script = "\n".join([
        "set -u",
        'python3() { "%s" "$@"; }' % Path(sys.executable).as_posix(),
        'TMP="%s"' % tmp.as_posix(),
        _collect_cap_source(),
        "collect_cap demo %d printf '%%s\\n' '%s'" % (cap, line),
        'base64 -d < "$TMP/demo"',
    ])
    env = dict(os.environ, HOME=home.as_posix(), USERPROFILE=str(home))
    res = subprocess.run([bash, "-s"], input=script.encode("utf-8"),
                         capture_output=True, env=env, timeout=60)
    assert res.returncode == 0, res.stderr
    return res.stdout.decode("utf-8")


def test_rea_section_is_masked(tmp_path):
    home = tmp_path / "home"
    _make_dbs(home)
    got = _run_collect_cap(home, tmp_path / "t", 3000, "Marigold from 8.8.8.8")
    assert got == "<member> from <ip>\n"


def test_rea_section_is_withheld_without_member_list(tmp_path):
    got = _run_collect_cap(tmp_path / "home", tmp_path / "t", 3000,
                           "Marigold from 8.8.8.8")
    assert got.startswith("# collector-error: section=demo")
    assert "Marigold" not in got and "8.8.8.8" not in got
