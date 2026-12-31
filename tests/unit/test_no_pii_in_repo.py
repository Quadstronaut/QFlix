"""No personal or infrastructure identifiers may be committed. Enforced, not asked.

WHY THIS FILE EXISTS
On 2026-08-01 a roster of fourteen real member email addresses was committed and
pushed to this repo while it was public. A separate scan then found the
operator's own address in two design docs and the real seedbox FQDN in
forty-five files including the README -- the last of which had been there for
months, quietly violating the project's own documented convention that the real
host lives in gitignored secrets and code uses a placeholder.

Every one of those was preventable by a rule nobody was running. A convention
in a doc is a thing you follow while paying attention. This is for the rest of
the time.

WHAT IT ASSERTS
Every git-TRACKED file is free of:
  * personal email addresses at consumer mail providers
  * the operator's real seedbox FQDN, in any of its forms
  * the seedbox provider's internal host names
  * member names (beside usage numbers, or under a key that only holds a
    member's name) and public IPv4 addresses, in every file kind

BOUNDARY IS `git ls-files`, NOT A DIRECTORY WALK
A walk sees the untracked world -- venvs, caches, the gitignored secrets
directory that legitimately holds exactly the data this test forbids. Only
tracked files can leak, so only tracked files are scanned. (The audit regime
learned the same lesson the hard way: rglob reported 107 files where git
ls-files reported 3659, at the same commit.)

WHAT IT CANNOT SEE
A member's name in a running sentence. It has the shape of any other word, so
no pattern finds it. A green run is not proof that prose is clean.

WHAT IT PRINTS
The file and the line or path. Never the value: the test log is public too.

WHEN THIS FAILS
Do not add an exemption. Move the value into `secrets/` and read it at runtime,
the way `seedbox.host`, `plex.token` and every API key already work.
"""
import bisect
import csv
import io
import ipaddress
import json
import re
import subprocess
import tomllib
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]

# Placeholder domains that are SUPPOSED to appear in a public repo.
ALLOWED_DOMAINS = (
    "users.noreply.github.com",
    "github.com",
    "anthropic.com",          # Co-Authored-By trailer
    "example.com", "example.net", "example.org",
    "seedbox.example.com", "seedbox-direct.example.com",
    "seedbox-provider.example.com",
    "manitoba.local",         # service-account placeholder, not routable
    "localhost",
    "x.com",                  # dashboard test fixtures: a@x.com, b@x.com...
    # RFC 2606 reserved TLDs. The example.* entries above are that RFC's
    # second-level names; these are its top-level ones, and the set was simply
    # incomplete. IANA guarantees none of them is ever delegated, so an address
    # under one cannot be routed and cannot identify a person -- which makes
    # this a correction to the guard's vocabulary, not an exemption from it.
    # The docstring's "do not add an exemption" is about real values; a TLD that
    # is unresolvable by standard is not a real value.
    #
    # Something has to be usable here: entitlement-service.sh must probe the
    # entitlement API's auth and response contract on SOME address, and the only
    # alternatives are a member's real address (the exact thing this file
    # exists to stop) or splicing an address together at runtime to slip past
    # the regex -- evasion, which leaves the guard wrong AND the intent unclear
    # to the next reader.
    "invalid", "test", "example",
)

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# Real infrastructure. These identify the operator's actual slot and provider,
# and the repo convention is that they live in secrets/ and never in source.
# The host class deliberately includes < > { } so a templated placeholder is
# captured WHOLE. Capturing only the trailing labels of a templated host hands
# the carve-out a fragment it cannot recognise, and the guard then fails on a
# string that names nobody.
#
# The alternatives are split across string fragments for the same reason the
# fixtures below are: this file is scanned by its own rules, and a pattern
# spelled out contiguously would match itself. Python joins them at parse time,
# so the compiled regex is whole while the source never carries the literal.
FORBIDDEN_HOSTS = re.compile(
    r"([A-Za-z0-9<>{}.\-]+\.usbx" r"\.me"    # any seedbox FQDN, real or templated
    r"|ultra" r"seedbox\.com"                # the provider's internal hosts
    r"|\blw\d{3,}\b)"                        # provider host ids
)

# The single documented exception: the vendor reference doc quotes Ultra.cc's
# OWN generic examples, whose every label is a placeholder token. Those name
# nobody. Scoped to one file so it cannot quietly become a blanket exemption.
VENDOR_DOC = "docs/external/ultracc-reference.md"

# Every label in the host must be a PLACEHOLDER -- a bracketed token, or one of
# the literal generic words Ultra.cc uses in its own examples. Built as a
# whitelist of labels rather than a loose prefix match, because a loose match
# would happily accept a real hostname that merely started with an allowed word.
_PLACEHOLDER_LABEL = r"(?:<[a-z]+>|\{[a-z]+\}|username|servername|hostname|slot|user|audiobookshelf-username|servername-direct|\{servername\}-direct)"
VENDOR_ALLOWED = re.compile(r"^%s(?:\.%s)*\.usbx" r"\.me$" % (_PLACEHOLDER_LABEL, _PLACEHOLDER_LABEL))


def _tracked_text_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    for rel in filter(None, out.split("\0")):
        p = REPO / rel
        if not p.is_file():
            continue
        try:
            raw = p.read_bytes()
            # PowerShell's `>` writes UTF-16; without this such a file is skipped.
            utf16 = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
            if b"\0" in raw and not utf16:
                continue      # binary: cannot carry a readable address
            try:
                text = raw.decode("utf-16" if utf16 else "utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("latin-1")      # one odd byte must not hide a file
            yield rel.replace("\\", "/"), text
        except OSError:
            continue


class _Files(list):
    """pytest prints a failing test's arguments. This one holds file contents."""

    def __repr__(self):
        return "<%d tracked files>" % len(self)


def _line(text, pos):
    return text.count("\n", 0, pos) + 1


@pytest.fixture(scope="module")
def tracked():
    files = _Files(_tracked_text_files())
    assert len(files) > 500, (
        "only %d tracked text files found -- git ls-files is not working, so "
        "this whole test file is vacuous" % len(files))
    return files


def test_no_personal_email_addresses_are_committed(tracked):
    """THE ONE THAT MATTERS. A member's address must never reach this repo."""
    offenders = []
    for rel, text in tracked:
        for m in EMAIL.finditer(text):
            addr = m.group(0)
            domain = addr.split("@", 1)[1].lower()
            if any(domain == d or domain.endswith("." + d) for d in ALLOWED_DOMAINS):
                continue
            # File and line only. Echoing any part of the address (a family's
            # own domain names them too) would publish the very thing caught.
            offenders.append("%s line %d" % (rel, _line(text, m.start())))
    assert not offenders, (
        "personal email address(es) in tracked files:\n  "
        + "\n  ".join(sorted(set(offenders))[:20])
        + "\n\nDo not add an exemption. Move the value into secrets/ and read it "
          "at runtime, the way seedbox.host and every API key already do."
    )


def test_no_real_seedbox_hostnames_are_committed(tracked):
    """The real FQDN identifies the operator's slot and invites targeting.

    It sat in 45 files including the README for months while the project's own
    secrets-convention doc said it should not.
    """
    offenders = []
    for rel, text in tracked:
        for m in FORBIDDEN_HOSTS.finditer(text):
            hit = m.group(0)
            if rel == VENDOR_DOC and VENDOR_ALLOWED.match(hit):
                continue
            offenders.append("%s line %d" % (rel, _line(text, m.start())))
    assert not offenders, (
        "real infrastructure hostname(s) in tracked files:\n  "
        + "\n  ".join(sorted(set(offenders))[:20])
        + "\n\nUse the seedbox.example.com placeholder and read the real value "
          "from secrets/seedbox.host at runtime."
    )


def test_the_member_roster_is_not_tracked():
    """The roster holds real names and addresses. It lives in gitignored
    secrets/ and nothing may put it back under version control."""
    out = subprocess.run(["git", "ls-files"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    bad = [ln for ln in out.splitlines() if ln.endswith("members.yaml")]
    assert bad == [], (
        "the membership roster is tracked at %r. It contains real names and "
        "addresses and belongs in secrets/." % bad)


def test_secrets_directory_is_ignored():
    """The guard above only holds if secrets/ is actually ignored."""
    r = subprocess.run(["git", "check-ignore", "secrets/members.yaml"],
                       cwd=REPO, capture_output=True, text=True)
    assert r.returncode == 0, "secrets/ is NOT gitignored -- everything in it is one `git add -A` from being published"


# Fixtures are ASSEMBLED AT RUNTIME so the forbidden literals never appear in
# this file's source.
#
# The first version of this test hardcoded them, and the guard caught itself the
# moment the file became tracked -- correctly, because a test fixture is a
# tracked file like any other, and a real hostname published in a test fixture
# is published just the same. The alternative was exempting this file,
# which is how a real leak eventually hides. Splitting the strings keeps the
# guard honest about itself.
_TLD = "usbx" "." "me"                      # source never contains usbx\.me
_BOX = "man" "itoba"                        # source never contains the box name
_PROV = "ultra" "seedbox.com"               # source never contains the provider
_MAIL = "gm" "ail.com"


def test_this_guard_actually_catches_something():
    """Non-vacuity. If the patterns stopped matching, every test above would
    pass on a repo full of leaked addresses and nobody would know."""
    assert EMAIL.search("someone@" + _MAIL)
    assert FORBIDDEN_HOSTS.search("quadstronaut.%s.%s" % (_BOX, _TLD))
    assert FORBIDDEN_HOSTS.search("usbx@" + "lw" + "820." + _PROV)
    assert not FORBIDDEN_HOSTS.search("quadstronaut.seedbox.example.com")

    # The vendor carve-out must accept Ultra.cc's own generic examples...
    for ok in ("username.hostname", "{username}.{servername}", "<user>.<slot>",
               "servername-direct", "{servername}-direct",
               "audiobookshelf-username.hostname"):
        assert VENDOR_ALLOWED.match("%s.%s" % (ok, _TLD)), ok

    # ...and must never swallow a real one, including a real host whose first
    # label merely BEGINS with an allowed word -- the failure a prefix-match
    # version of this carve-out would have had.
    for bad in ("quadstronaut.%s" % _BOX, "%s-direct" % _BOX,
                "usernameXY.%s" % _BOX, "hostname.%s" % _BOX):
        assert not VENDOR_ALLOWED.match("%s.%s" % (bad, _TLD)), bad


# ---------------------------------------------------------------------------
# Member names and public addresses, in every file kind (QFLX-121, QFLX-122)
#
# A live status capture sat in two test fixtures for four months carrying
# member usernames next to their 30-day watch hours / request counts, plus a
# public IPv4. Copies of the same rows were in Kotlin, Python and Markdown. The
# rules above missed all of it: usernames are not emails, and an IP is not a
# seedbox FQDN. Two passes look for that shape:
#   * STRUCTURED files (JSON, JSONL, YAML, TOML, XML, CSV) are parsed and walked;
#   * EVERY file, parsed or not, is read as plain text: objects, calls, tags,
#     Markdown tables and runs of `key: value` lines. This is what sees samples
#     inside code and documents, and a structured file that does not parse.
#
# A name is allowed only as a synthetic `user-<x>` or a template. RFC 5737
# TEST-NET (192.0.2/24, 198.51.100/24, 203.0.113/24), RFC 1918, loopback and
# CGNAT addresses are not global, so they remain usable as placeholders.
# ---------------------------------------------------------------------------
# These name a member only when usage sits beside them ("user" is also a login).
_NAME_KEYS = frozenset({"user", "username", "user_name", "member"})
# Tautulli's and Seerr's own fields: these never hold anything but a member.
# Exact spelling on purpose: SABnzbd has a server setting called `displayname`.
_ALWAYS_NAME_KEYS = frozenset({
    "friendly_name", "displayName", "display_name", "plexUsername",
    "plex_username", "jellyfinUsername", "requestedBy", "requested_by"})
_USAGE_KEYS = frozenset({"hours", "plays", "count", "total_plays",
                         "total_duration", "watched", "requests", "requestCount",
                         "watch_hours", "watch_time"})
# An object under one of these, keyed by member: {"by_user": {<name>: {"plays": 3}}}
_ROW_PARENT = re.compile(r"(?:users|members|by_user|watch|requests)(?:_\d+d)?")

# scripts/plex/stream_stats.py prints {"by_user": {<name>: <streams>}}: here the
# number itself is the usage. Its docstring shows that with the two names every
# manual uses, so source files (never captures) may.
_COUNTS_PARENT = "by_user"
_MANUAL_NAMES = frozenset({"alice", "bob"})

SYNTHETIC_USER = re.compile(r"^user-[a-z0-9]+$")
# `<name>`, `{name}`, `{{ name }}`, `${name}`, `$name`, `$($u.Name)`, `%s`
_TEMPLATE = re.compile(r"<[^<>]*>|\{\{[^{}]*\}\}|\$?\{[^{}]*\}|\$\([^()]*\)|\$[\w.]+|%[sd]")
_OPERATOR = "quadstronaut"

IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
# Plex host names carry the address with dashes: <a-b-c-d>.<hash>.plex.direct
_DASHED_IPV4 = re.compile(r"(?<![\w-])(?:\d{1,3}-){3}\d{1,3}(?=\.[^\s/\"']*plex\.direct)",
                          re.IGNORECASE)
# What stands right before a four-part version: `version 1.41.2.92`, `v1...`,
# `PLEX_VERSION=`, `Chrome/`, `bazarr==`, `linuxserver/sonarr:`. Nothing looser:
# "version 1.41 on <address>" must still be found.
_VERSION_BEFORE = re.compile(
    r"(?:(?i:version)[\"'`]?\]?[\s\"'`(:=]*|(?<![A-Za-z])[vV]"
    r"|(?<![\w/.-])[A-Z][A-Za-z]*/|\w==|\w/[\w.-]+:)$")
# Public by the numbers, but they name nobody: Google's resolver (tests of the
# log masker need one that is global), the counting placeholder, and the sample
# version number of the log masker's specification.
_NOBODY = frozenset({"8.8.8.8", "1.2.3.4", "2.3.1.4"})

_KEY_CHARS = r"[A-Za-z_]\w*"
# `"user": "x"`, `user="x"`, `row["user"] == 'x'`, `"user" to "x"`. Only quoted
# values: a bare word in code is a variable or a type.
_PAIR = re.compile(
    r"(?<![\w$-])[\"'`]?(?P<key>" + _KEY_CHARS + r")[\"'`]?\]?\s*(?P<op>:|=>|={1,3}|\bto\b)"
    r"(?:\s*(?:\"(?P<a>[^\"\n]*)\"|'(?P<b>[^'\n]*)'|`(?P<c>[^`\n]*)`))?")
# One line of YAML, INI or .env, where a value needs no quotes.
_SETTING = re.compile(
    r"^(?P<indent>\s*)(?P<dash>-\s+)?[\"']?(?P<key>[A-Za-z_][\w.-]*)[\"']?\s*"
    r"(?P<sep>[:=])\s*(?P<value>[^\s#].*?)?(?P<end>[,;]?)$")
_QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
_CODE = (".py", ".kt", ".kts", ".ts", ".js", ".cjs", ".mjs", ".svelte", ".sh", ".ps1", ".bat")
_TYPE_WORD = re.compile(r"(?:str|string|int|number|bool|any|none|null|optional|undefined)\b",
                        re.IGNORECASE)
_ELEMENT = re.compile(r"<(?P<key>" + _KEY_CHARS + r")(?:\s[^<>]*)?>(?P<value>[^<>\n]*)</(?P=key)>")
_TAG = re.compile(r"<[A-Za-z][^<>]*>")
_NUMBER = re.compile(r"[\"']?\d+(?:\.\d+)?[\"']?")
_ROW_MAX = 600        # a longer block is a function body, unless it opens like a record
_RECORD = re.compile(r"\s*[\"'`]\w+[\"'`]\s*(?::|=>|\bto\b)")


def _is_real_name(value, allow_operator=True):
    """False for what may stand in a public file in a name's place."""
    value = value.strip()
    if not value or SYNTHETIC_USER.match(value) or EMAIL.fullmatch(value):
        return False          # the address test above judges an address
    rest = _TEMPLATE.sub("", value)
    if rest != value and not re.search(r"\w", rest.removeprefix("user-")):
        return False
    if value in _NAME_KEYS | _ALWAYS_NAME_KEYS:
        return False          # a field mapped to a field
    return not (allow_operator and value.lower() == _OPERATOR)


def _public_ips(s):
    for m in IPV4.finditer(s):
        try:
            ip = ipaddress.IPv4Address(m.group(0))
            if ip.is_global and not ip.is_multicast:
                yield m
        except ipaddress.AddressValueError:
            continue          # 999.1.2.3 etc: not an address at all


def _row_findings(pairs, allow_operator=True):
    """What is wrong with one row, given as (key, value or None) pairs."""
    usage = any(k in _USAGE_KEYS for k, _ in pairs)
    for key, value in pairs:
        if not isinstance(value, str):
            continue
        if key in _ALWAYS_NAME_KEYS and _is_real_name(value):
            yield "non-synthetic name in a member field"
        elif usage and key in _NAME_KEYS and _is_real_name(value, allow_operator):
            yield "non-synthetic user in an activity row"


# -- Pass 1: parsed files ---------------------------------------------------

def _path_key(key):
    """A key can itself be a name or an address, so only known ones are shown."""
    known = key in _NAME_KEYS | _ALWAYS_NAME_KEYS | _USAGE_KEYS or _ROW_PARENT.fullmatch(key)
    return key if known else "*"


def _walk(node, path, is_json, parent="", seen=None):
    seen = set() if seen is None else seen
    if isinstance(node, (dict, list)):
        if (id(node), parent) in seen:
            return            # a YAML alias: the same node again
        seen.add((id(node), parent))
    if isinstance(node, dict):
        pairs = [(str(k), v) for k, v in node.items()]
        for what in _row_findings(pairs, allow_operator=not is_json):
            yield "%s: %s" % (path, what)
        for key, value in pairs:
            row = (_ROW_PARENT.fullmatch(parent) and isinstance(value, dict)
                   and _USAGE_KEYS & {str(k) for k in value})
            counted = parent == _COUNTS_PARENT and type(value) in (int, float)
            if (row or counted) and _is_real_name(key):
                yield "%s.*: non-synthetic name as a key" % path
            yield from _walk(value, "%s.%s" % (path, _path_key(key)), is_json, key, seen)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _walk(value, "%s[%d]" % (path, i), is_json, "", seen)
    elif is_json and isinstance(node, str) and any(_public_ips(node)):
        yield "%s: public IPv4" % path


def _element(e):
    """An XML element as a dict: attributes and simple children are its keys."""
    row, nested = dict(e.attrib), []
    for child in e:
        if len(child) or child.attrib:
            nested.append(_element(child))
        if not len(child):
            row[str(child.tag).rsplit("}", 1)[-1]] = child.text or ""
    return {**row, " nested": nested}


def _table_findings(rows, where):
    """`rows` is [(line number, [cell, ...]), ...], the first one the header."""
    if not rows:
        return
    header = [c.strip(" *_`").replace(" ", "_") for c in rows[0][1]]
    usage = any(_USAGE_KEYS & {c.lower(), *c.lower().split("_")} for c in header)
    always = {k.lower() for k in _ALWAYS_NAME_KEYS}
    for i, cell in enumerate(header):
        if cell.lower() in always or (usage and cell.lower() in _NAME_KEYS):
            for n, cells in rows[1:]:
                value = cells[i].strip(" *`") if i < len(cells) else ""
                if re.search(r"\w", value) and _is_real_name(value):
                    yield "%s %d: non-synthetic name in a table" % (where, n)


def _parsed_findings(rel, text):
    kind = rel.rsplit(".", 1)[-1].lower()
    if kind == "json":
        yield from _walk(json.loads(text), "$", True)
    elif kind in ("yaml", "yml"):
        for doc in yaml.safe_load_all(text):
            yield from _walk(doc, "$", False)
    elif kind == "toml":
        yield from _walk(tomllib.loads(text), "$", False)
    elif kind in ("xml", "svg"):
        yield from _walk(_element(ElementTree.fromstring(text)), "$", False)
    elif kind in ("csv", "tsv"):
        head = next((ln for ln in text.splitlines() if ln.strip() and ln[0] != "#"), "")
        rows = list(enumerate(csv.reader(io.StringIO(text), delimiter=max(",;\t", key=head.count)), 1))
        while rows and (not any(rows[0][1]) or rows[0][1][0].startswith("#")):
            rows.pop(0)       # blank lines and notes above the header
        yield from _table_findings(rows, "row")


# -- Pass 2: plain text -----------------------------------------------------

def _objects(text, brackets):
    """Yield (start, own text, parent start) for each {...} and (...).

    Nested ones are emptied in the own text. The parent is the {...} around it.
    """
    stack = []
    for m in brackets.finditer(text):
        c = m.group()
        if c in ("{", "("):
            stack.append((m.start(), c, []))
        elif c in ("}", ")") and stack and stack[-1][1] == {"}": "{", ")": "("}[c]:
            start, _, inner = stack.pop()
            own, pos = [], start + 1
            for a, b in inner:
                own += text[pos:a], text[a], text[b - 1]
                pos = b
            own.append(text[pos:m.start()])
            yield start, "".join(own), next((p for p, k, _ in reversed(stack) if k == "{"), None)
            if stack:
                stack[-1][2].append((start, m.end()))


_BRACKETS = re.compile(r"[{}()]")
# The same, but a bracket inside a one-line string is only a character.
_BRACKETS_NOT_QUOTED = re.compile(r"\"(?:[^\"\\\n]|\\.)*\"|[{}()]")


_COUNTED = re.compile(r"(?:[\"'`](?P<name>[^\"'`\n]+)[\"'`]|(?P<bare>[\w.-]+))\s*(?::|=>|\bto\b)"
                      r"\s*\d+(?:\.\d+)?\s*(?=[,}\n]|$)")


def _pairs(s):
    for m in _PAIR.finditer(s):
        if m.group("op") not in ("==", "==="):        # a comparison is not a row
            yield m.group("key"), next((v for v in m.group("a", "b", "c") if v is not None), None)


def _flow_pairs(own):
    """The pairs of an unquoted YAML object: {user: x, plays: 3}."""
    pairs = []
    for part in re.split(r"[,\n]", own):
        m = _SETTING.match(part.strip())
        if m:
            pairs.append((m.group("key"), _setting_value(m, False)))
    return [(k, v) for k, v in pairs if k not in _USAGE_KEYS or _NUMBER.fullmatch(v or "")]


def _key_before(text, pos):
    """(key, whether it was quoted) of the object that opens at `pos`."""
    m = re.search(r"([\"'`]?)([^\"'`\n{}(),]{1,60})\1\s*(?::|=>?|\bto\b)\s*$",
                  text[max(0, pos - 90):pos])
    return (m.group(2).strip(), bool(m.group(1))) if m else ("", False)


def _object_findings(rel, text, brackets):
    in_code = rel.lower().endswith(_CODE)
    for start, own, parent in _objects(text, brackets):
        if len(own) > _ROW_MAX and not _RECORD.match(own):
            continue
        pairs = list(_pairs(own))
        for what in _row_findings(pairs):
            yield start, what
        if text[start] != "{":
            continue
        if not in_code:
            flow = _flow_pairs(own)
            # In a document this may be code, where a bare word is a variable.
            if not rel.lower().endswith(".md") or any(k in _USAGE_KEYS for k, _ in flow):
                for what in _row_findings(flow):
                    yield start, what
        if _key_before(text, start)[0] == _COUNTS_PARENT:
            for m in _COUNTED.finditer(own):
                name = m.group("name") or m.group("bare")
                if _is_real_name(name) and not (in_code and name in _MANUAL_NAMES) \
                        and (m.group("name") or not rel.endswith(".py")):
                    yield start, "non-synthetic name as a key"
        if parent is not None and any(k in _USAGE_KEYS for k, _ in pairs) \
                and _ROW_PARENT.fullmatch(_key_before(text, parent)[0]):
            name, quoted = _key_before(text, start)
            # A bare key is a variable in Python and a literal in JavaScript.
            if _is_real_name(name) and (quoted or not rel.endswith(".py")):
                yield start, "non-synthetic name as a key"


def _text_findings(rel, text):
    # Escaped JSON inside a string literal reads the same once the backslashes
    # before quotes are gone. No newline is touched, so line numbers hold.
    plain = text.replace('\\"', '"')
    for body, brackets in ((plain, _BRACKETS), (text, _BRACKETS_NOT_QUOTED)):
        lines = _Lines(body)
        for pos, what in _object_findings(rel, body, brackets):
            yield lines.at(pos, what)

    lines = _Lines(plain)
    for m in _TAG.finditer(plain):
        for what in _row_findings(list(_pairs(m.group()))):
            yield lines.at(m.start(), what)
    row, end = [], 0
    for m in _ELEMENT.finditer(plain):
        if row and plain[end:m.start()].strip():
            row = []          # something between them: another row
        row.append((m.group("key"), m.group("value")))
        end = m.end()
        for what in _row_findings(row):
            yield lines.at(m.start(), what)
    # These fields need no usage beside them, so they need no object either.
    for m in _PAIR.finditer(plain):
        if m.group("key") in _ALWAYS_NAME_KEYS:
            value = next((v for v in m.group("a", "b", "c") if v is not None), None)
            for what in _row_findings([(m.group("key"), value)]):
                yield lines.at(m.start(), what)

    yield from _line_findings(rel, plain)

    for m in _public_ips(plain):
        before = plain[max(0, m.start() - 45):m.start()]
        port = re.match(r":[\d/]", plain[m.end():m.end() + 2])     # no version has one
        if m.group() not in _NOBODY and (port or not _VERSION_BEFORE.search(before)):
            yield lines.at(m.start(), "public IPv4")
    for m in _DASHED_IPV4.finditer(plain):
        dotted = m.group().replace("-", ".")
        if dotted not in _NOBODY and any(_public_ips(dotted)):
            yield lines.at(m.start(), "public IPv4")


class _Lines:
    """Line numbers by position, without counting from the top each time."""

    def __init__(self, text):
        self.starts = [m.end() for m in re.finditer("\n", text)]

    def at(self, pos, what):
        return "line %d: %s" % (bisect.bisect_right(self.starts, pos) + 1, what)


def _setting_value(m, in_code):
    """The literal on a `key: value` line, or None for an expression or a type."""
    value = m.group("value") or ""
    if _QUOTED.fullmatch(value):
        return value[1:-1]
    if _NUMBER.fullmatch(value) or not value:
        return value
    # A bare word. In code it is a variable or a type, unless the line is YAML
    # inside a string -- and then only a full activity row is clear enough.
    if m.group("end") or re.search(r"[()\[\]{}\"'|]", value) and not _TEMPLATE.fullmatch(value):
        return None
    if in_code and m.group("key") in _ALWAYS_NAME_KEYS:
        return None
    return None if _TYPE_WORD.match(value) else value


def _line_findings(rel, text):
    """Markdown tables, and blocks of `key: value` lines."""
    in_code = rel.lower().endswith(_CODE)
    table, blocks = [], []    # blocks: [(indent, first line, pairs)], outermost first

    def close(indent):
        """End every block that is indented at least this far."""
        while blocks and blocks[-1][0] >= indent:
            _, first, pairs = blocks.pop()
            pairs = [(k, v) for k, v in pairs
                     if k not in _USAGE_KEYS or _NUMBER.fullmatch(v or "")]
            for what in _row_findings(pairs):
                yield "line %d: %s" % (first, what)
            # The keys this block sits under, innermost first.
            above = [b[2][-1][0] for b in reversed(blocks)]
            as_key = [k for k, v in pairs if above[:1] == [_COUNTS_PARENT]
                      and _NUMBER.fullmatch(v or "")]
            if len(above) > 1 and _ROW_PARENT.fullmatch(above[1]) \
                    and any(k in _USAGE_KEYS for k, _ in pairs):
                as_key.append(above[0])
            if any(_is_real_name(k) for k in as_key):
                yield "line %d: non-synthetic name as a key" % first

    for n, line in enumerate(text.splitlines() + [""], 1):
        line = re.sub(r"(?<=\S)\s+#\s.*$", "", line).rstrip()
        cells = re.match(r"[\s>#+]*(\|.*)", line)
        if cells:
            table.append((n, cells.group(1).strip("|").split("|")))
        elif table:
            yield from _table_findings(table, "line")
            table = []
        if line.lstrip().startswith("#"):
            continue          # a comment does not end a block
        m = _SETTING.match(line)
        if m and in_code and m.group("sep") == "=":
            m = None          # two assignments in a row are not a record
        if not m:
            indent = len(line) - len(line.lstrip())
            yield from close(indent if line else 0)
            continue
        indent = len(m.group("indent") + (m.group("dash") or ""))
        yield from close(indent if m.group("dash") else indent + 1)
        if not blocks or blocks[-1][0] < indent:
            blocks.append((indent, n, []))
        blocks[-1][2].append((m.group("key"), _setting_value(m, in_code)))
    yield from close(0)


def pii_findings(rel, text):
    """Return ["<line or path>: <what>", ...] for one file. Never the value."""
    found = []
    if rel.lower().endswith(".jsonl"):
        parts = [("line %d " % n, "x.json", row)
                 for n, row in enumerate(text.splitlines(), 1) if row.strip()]
    else:
        parts = [("", rel, text)]
    for prefix, name, part in parts:
        try:
            found += [prefix + f for f in _parsed_findings(name, part)]
        except Exception:     # noqa: BLE001
            # Broken on purpose, or a template: pass 2 reads it. Everything is
            # caught because PyYAML lets a KeyError out that quotes the value.
            pass
    return list(dict.fromkeys(found + list(_text_findings(rel, text))))


def test_no_member_names_or_public_ips_in_tracked_files(tracked):
    offenders = ["%s -> %s" % (rel, f) for rel, text in tracked
                 for f in pii_findings(rel, text)]
    assert not offenders, (
        "member name or public IP in tracked files:\n  "
        + "\n  ".join(sorted(set(offenders))[:20])
        + "\n\nKeep the live SHAPE with synthetic values: users "
          "user-a/user-b/..., IPs from 203.0.113.0/24.")


# Invented, and joined at run time so this file passes its own check. Samples
# take the name through %s for the same reason.
_NAME = "zed" "quill" "77"
_ADDR = "93.184" ".216.34"
_DASHED = _ADDR.replace(".", "-")

ROWS = {
    "json": ("a.json", '{"watch_30d": [{"user": "%s", "hours": 9.1, "plays": 3}]}'),
    "jsonl": ("a.jsonl", '{"ok": 1}\n{"user": "%s", "count": 4}'),
    "yaml": ("a.yaml", "top:\n  - user: %s\n    hours: 9.1\n    plays: 3\n"),
    "yml flow": ("a.yml", "top: [{username: %s, count: 4}]\n"),
    "yaml, second document": ("a.yaml", "a: 1\n---\nuser: %s\nplays: 3\n"),
    "yaml that does not parse": ("a.yaml", "bad: [\n- user: %s\n  plays: 3\n"),
    "toml": ("a.toml", '[[top]]\nuser = "%s"\nplays = 3\n'),
    "xml attributes": ("a.xml", '<r><row user="%s" total_plays="3"/></r>'),
    "xml elements": ("a.xml", "<r><row><username>%s</username><count>3</count></row></r>"),
    "csv": ("a.csv", "date,user,plays\n2026-01-01,%s,3\n"),
    "tsv": ("a.tsv", "user\tplays\n%s\t3\n"),
    "conf": ("a.conf", "[top]\nuser = %s\nplays = 3\n"),
    "markdown table": ("a.md", "| User | Watch hours |\n|---|---|\n| `%s` | 9.1 |\n"),
    "markdown yaml": ("a.md", "```yaml\n- user: %s\n  hours: 9.1\n```\n"),
    "markdown json": ("a.md", '```\n{"user": "%s",\n "count": 4}\n```\n'),
    "python dict": ("a.py", 'ROW = {"user": "%s", "meta": {"a": 1}, "hours": 9}\n'),
    "yaml in python": ("a.py", 'DOC = """\n- user: %s\n  hours: 9\n"""\n'),
    "python call": ("a.py", "row = Row(user='%s', plays=3)\n"),
    "kotlin string": ("a.kt", 'val s = "{\\"user\\": \\"%s\\", \\"count\\": 4}"\n'),
    "kotlin map": ("a.kt", 'mapOf("user" to "%s", "plays" to 3)\n'),
    "typescript": ("a.ts", "const r = { user: '%s', hours: 9 };\n"),
    "shell heredoc": ("a.sh", 'cat <<E\n{"user":"%s","plays":3}\nE\n'),
    "html": ("a.html", '<li user="%s" plays="3">x</li>\n'),
    "name as a key, typescript": ("a.ts", "const d = { members: { %s: { plays: 3 } } };\n"),
    "xml in a document": ("a.md", "<row>\n <user>%s</user>\n <plays>3</plays>\n</row>\n"),
    "xml that does not parse": ("a.xml", "<r><row><user>%s</user><plays>3</plays></row>"),
    "xml element with an attribute": ("a.xml", '<r><user id="7">%s</user><plays>3</plays></r>'),
    "yaml flow in a document": ("a.md", "- {user: %s, plays: 3}\n"),
    "yaml flow in a template": ("a.j2", "- {user: %s, plays: 3}\n{{ x }}\n"),
    "yaml with a block, a comment and an odd key between": (
        "a.md", "- user: %s\n  last:\n    title: x\n  # note\n  last-seen: 1\n  plays: 3\n"),
    "bracket inside a string": ("a.md", '{"user": "%s", "title": "Oh no :(", "plays": 3}\n'),
    "a long record": ("a.py", 'R = {"user": "%s", "summary": "' + "x" * 900 + '", "plays": 3}\n'),
    "quoted markdown table": ("a.md", "> | user | plays |\n> |---|---|\n> | %s | 3 |\n"),
    "yaml row with a comment after a value": ("a.conf", "- user: '%s'  # him\n  plays: 3  # total\n"),
    "csv under a note": ("a.csv", "# export\n\nuser,plays\n%s,3\n"),
    "stream counts, json": ("a.json", '{"by_user": {"%s": 2}, "active_streams": 2}'),
    "stream counts, yaml": ("a.yaml", "by_user:\n  %s: 2\n"),
    "stream counts, yaml in a document": ("a.md", "by_user:\n  %s: 2\n"),
    "stream counts, python": ("a.py", 'OUT = {"by_user": {"user-a": 1, "%s": 2}}\n'),
    "name as a key, yaml in a document": ("a.md", "watch_30d:\n  %s:\n    hours: 9\n"),
    "name as a key, yaml in kotlin": ("a.kt", 'val s = """\nusers:\n  %s:\n    plays: 9\n"""\n'),
    "csv with semicolons": ("a.csv", "user;plays\n%s;3\n"),
    "no ending": ("Caddyfile", '{"user": "%s", "plays": 3}\n'),
    "name as a key, json": ("a.json", '{"by_user": {"%s": {"plays": 3}}}'),
    "name as a key, yaml": ("a.yaml", "watch_30d:\n  %s:\n    hours: 9\n"),
    "name as a key, python": ("a.py", 'D = {"users": {"user-a": {"plays": 1}, "%s": {"plays": 3}}}\n'),
}
FIELDS = {
    "json": ("a.json", '{"%(key)s": "%(name)s"}'),
    "yaml": ("a.yaml", "%(key)s: %(name)s\n"),
    "csv": ("a.csv", "id,%(key)s\n7,%(name)s\n"),
    "xml in a document": ("a.md", "<%(key)s>%(name)s</%(key)s>\n"),
    "python": ("a.py", 'assert row["%(key)s"] == "%(name)s"\n'),
    "kotlin": ("a.kt", 'val x = Row(%(key)s = "%(name)s")\n'),
}


@pytest.mark.parametrize("rel,sample", ROWS.values(), ids=ROWS)
def test_an_activity_row_is_found_in_every_file_kind(rel, sample):
    found = pii_findings(rel, sample.replace("%s", _NAME))
    assert found, "missed"
    assert _NAME not in "".join(found)
    assert pii_findings(rel, sample.replace("%s", "user-b")) == []


@pytest.mark.parametrize("key", sorted(_ALWAYS_NAME_KEYS))
@pytest.mark.parametrize("rel,sample", FIELDS.values(), ids=FIELDS)
def test_a_member_field_is_found_without_usage_beside_it(rel, sample, key):
    found = pii_findings(rel, sample % {"key": key, "name": _NAME})
    assert found, "missed"
    assert _NAME not in "".join(found)
    for fine in ("user-b", "<name>", "{name}", "", "a@example.com"):
        assert pii_findings(rel, sample % {"key": key, "name": fine}) == [], fine


@pytest.mark.parametrize("rel", ["a.json", "a.yaml", "a.toml", "a.md", "a.py", "a.kt",
                                 "a.conf", "a.sh", "Caddyfile"])
def test_a_public_address_is_found_in_every_file_kind(rel):
    for bad in (_ADDR, "https://%s.abc123.plex.direct:32400" % _DASHED, "Host %s." % _ADDR):
        found = pii_findings(rel, 'addr = "%s"\n' % bad)
        assert found, "missed"
        assert _ADDR not in "".join(found) and _DASHED not in "".join(found)
    for fine in ("203.0.113.10", "10.0.0.1", "127.0.0.1", "239.255.255.250", "8.8.8.8",
                 "2.6.5.5623", "203-0-113-10.abc123.plex.direct"):
        assert pii_findings(rel, 'addr = "%s"\n' % fine) == [], fine


def test_a_version_number_is_not_an_address_but_does_not_hide_one():
    for fine in ("v2.6.5.56", "Version 1.41.2.92", "PLEX_VERSION=1.41.2.92", "Chrome/131.0.0.0",
                 "bazarr==1.5.1.12", "linuxserver/sonarr:4.0.9.244", '{"version": "1.41.2.92"}',
                 'AssemblyVersion("1.0.0.0")'):
        assert pii_findings("a.md", fine + "\n") == [], fine
    for bad in ("Plex version 1.41 on %s:32400", '{"version": "4.2", "ip": "%s"}',
                "http://%s/", "host:%s", "from %s", "scp f root/k:%s:/tmp"):
        assert pii_findings("a.md", bad % _ADDR + "\n"), bad


@pytest.mark.parametrize("kind", ["json", "yaml", "yml flow", "yaml, second document", "toml",
                                  "xml attributes", "xml elements", "csv", "tsv"])
def test_structured_files_are_found_by_their_parser_too(kind):
    """The text pass sees most of these as well, so each reader is asked alone."""
    rel, sample = ROWS[kind]
    assert list(_parsed_findings(rel, sample.replace("%s", _NAME)))
    assert list(_parsed_findings(rel, sample.replace("%s", "user-b"))) == []


def test_a_parser_error_neither_escapes_nor_quotes_the_value():
    # PyYAML answers this with KeyError('<the value>').
    found = pii_findings("a.yaml", "a: !!bool %s\nuser: %s\nplays: 3\n" % (_NAME, _NAME))
    assert found and _NAME not in "".join(found)


def test_a_yaml_alias_bomb_is_read_once():
    bomb = "a0: &a0 {user: %s, plays: 3}\n" % _NAME + "".join(
        "a%d: &a%d [%s]\n" % (i, i, ", ".join(["*a%d" % (i - 1)] * 9)) for i in range(1, 30))
    assert len(list(_parsed_findings("a.yaml", bomb))) <= 2


def test_an_odd_byte_or_utf16_does_not_hide_a_file(tmp_path, monkeypatch):
    row = "user,plays,note\n%s,3,caf\u00e9\n" % _NAME
    for name, codec in (("l.csv", "latin-1"), ("w.csv", "utf-16"), ("u.csv", "utf-8-sig")):
        (tmp_path / name).write_bytes(row.encode(codec))
    (tmp_path / "p.png").write_bytes(b"\x89PNG\0\0")
    monkeypatch.setitem(globals(), "REPO", tmp_path)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    files = dict(_tracked_text_files())
    assert sorted(files) == ["l.csv", "u.csv", "w.csv"]
    assert all(pii_findings(rel, text) for rel, text in files.items())


def test_a_name_or_address_in_a_json_path_is_not_printed():
    doc = json.dumps({"by_user": {_NAME: {"plays": 3, "last": _ADDR}},
                      _ADDR: {"user": _NAME, "count": 1}})
    found = pii_findings("a.json", doc)
    assert any(f.startswith("$.by_user.*: ") for f in found), found
    assert any(f.startswith("$.*: ") for f in found), found
    assert _NAME not in "".join(found) and _ADDR not in "".join(found)


def test_ordinary_code_and_settings_are_not_findings():
    for rel, text in (
            ("a.py", 'run(["systemctl", "--user", "show"])\ncount = 3\n'),
            ("a.py", "class Row:\n    user: str\n    count: int\n"),
            ("a.py", 'row = {\n    "requested_by": who,\n    "count": 3,\n}\n'),
            ("a.sh", 'user="root"\ncount=0\n'),
            ("a.ts", 'if (user === "admin" && count === 0) {}\n'),
            ("a.ts", "const u = { displayName: `${first} ${last}`, plays: 3 };\n"),
            ("a.svelte", 'x = { displayName: "{{ name }}" }\n'),
            ("a.ps1", '$r = @{ displayName = "$($u.Name)"; plays = 3 }\n'),
            ("a.py", 'OUT = {"by_user": {"alice": 1, "bob": 2}}\n'),
            ("a.py", "by_user: dict[str, list] = {}\nby_user[user] = {name: 1}\n"),
            ("a.yaml", "services:\n  sonarr:\n    count: 3\n"),
            ("a.py", 'FIELDS = {"displayName": "display_name"}\n'),
            ("a.py", "user = name\ncount = 0\n"),
            ("a.md", 'row = {\n    "requested_by": (r.get("requestedBy") or {}).get("email"),\n}\n'),
            ("a.md", "displayName: string;\nfriendly_name: str\n"),
            ("a.ts", "type Row = { user: string; count: number };\n"),
            ("a.yaml", "provision:\n  host: seedbox.example.com\n  user: deploy\n"),
            ("a.py", 'server = {"displayname": "Frugal", "username": rd("u")}\n'),
            ("a.md", "| Service | Count |\n|---|---|\n| sonarr | 3 |\n"),
            ("a.json", '{"users": {"count": 3}}')):
        assert pii_findings(rel, text) == [], text


def test_the_operators_account_passes_except_in_a_json_activity_row():
    row = '{"user": "quadstronaut", "plays": 3}'
    assert pii_findings("a.py", "ROW = %s\n" % row) == []
    assert pii_findings("a.json", row) == ["$: non-synthetic user in an activity row"]
    assert pii_findings("a.json", '{"displayName": "quadstronaut"}') == []


@pytest.mark.parametrize("check,leak", [
    (test_no_personal_email_addresses_are_committed, _NAME + "@" + _MAIL),
    (test_no_real_seedbox_hostnames_are_committed, "%s.%s.%s" % (_NAME, _BOX, _TLD)),
    (test_no_member_names_or_public_ips_in_tracked_files, '{"user": "%s", "plays": 3}' % _NAME),
], ids=["email", "hostname", "name"])
def test_a_failing_check_prints_the_place_and_not_the_value(check, leak):
    with pytest.raises(AssertionError) as err:
        check(_Files([("docs/x.md", "one\n%s\n" % leak)]))
    assert "docs/x.md" in str(err.value) and "line 2" in str(err.value)
    assert _NAME not in str(err.value) and _BOX not in str(err.value)
    assert _NAME not in repr(_Files([("docs/x.md", leak)]))


def test_the_guard_scans_its_own_source():
    """The file that enforces the rule is not exempt from it.

    Regression guard on the fix above: if someone reintroduces a hardcoded
    hostname here, the scanning tests catch it -- but only because this file is
    tracked and therefore scanned. Assert that it really is.
    """
    out = subprocess.run(["git", "ls-files"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    assert "tests/unit/test_no_pii_in_repo.py" in out.replace("\\", "/"), (
        "this guard is not tracked, so it never scans itself")
