"""QFLX-139 T4: the page fixer is wired up: timer, monitor, deploy, installer.

FR-FIX-04 (own key, off switch), FR-FIX-05 (the fixer is watched) and
FR-PAGE-01 (the line on Kuma's own channel). The installer tests run the real
350 script under bash in a throwaway HOME: `curl`, `stat` and `ssh` are stubs,
and the on-box marker makes `sshm` run locally, so no server is ever contacted.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
MAINT = REPO / "scripts" / "maint"
SYSTEMD = MAINT / "systemd"
SERVICE = SYSTEMD / "manitoba-maint-page-fixer.service"
TIMER = SYSTEMD / "manitoba-maint-page-fixer.timer"
INSTALL_240 = REPO / "scripts" / "configure" / "240-maintenance-install.sh"
INSTALL_350 = REPO / "scripts" / "configure" / "350-claude-fixer-install.sh"
VERSIONS = REPO / "versions.env"
MONITOR = "QFlix Page Fixer"

bash = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

sys.path.insert(0, str(MAINT))


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, MAINT / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _unit(path: Path) -> dict:
    """{key: [values]} of a unit file; the sections have no duplicate keys."""
    out: dict = {}
    for line in _read(path).splitlines():
        if "=" in line and not line.startswith(("#", "[")):
            key, value = line.split("=", 1)
            out.setdefault(key, []).append(value)
    return out


def _env(unit: dict) -> dict:
    return dict(v.split("=", 1) for v in unit.get("Environment", []))


# ---------------------------------------------------------------------------
# The units
# ---------------------------------------------------------------------------

def test_service_runs_one_cycle_with_what_page_fixer_needs():
    unit = _unit(SERVICE)
    assert unit["Type"] == ["oneshot"]          # one job at a time: no overlap
    assert unit["ExecStart"] == ["/usr/bin/python3 %h/scripts/maint/page-fixer.py"]
    assert unit["MemoryMax"] == ["1500M"]
    assert unit["OOMPolicy"] == ["continue"]    # a killed Claude still ends as a post
    path = _env(unit)["PATH"].split(":")
    assert {"%h/bin", "/usr/bin", "/bin"} <= set(path)
    assert _env(unit)["DISABLE_UPDATES"] == "1"
    assert not re.search(r"ANTHROPIC|claude-fixer\.key|sk-", _read(SERVICE))


def test_service_timeouts_let_a_job_run_and_be_closed():
    unit = _unit(SERVICE)
    grace = _load("page_fixer_wiring", "page-fixer.py").STOP_GRACE_S
    minutes = yaml.safe_load(_read(REPO / "manifest" / "apps.yaml"))["fixer"]["job_minutes"]
    assert int(unit["TimeoutStartSec"][0]) > minutes * 60 + 3 * grace
    # SIGINT becomes KeyboardInterrupt, so page-fixer stops Claude itself
    # (SIGINT, SIGTERM, SIGKILL with `grace` after each) before systemd kills.
    assert unit["KillSignal"] == ["SIGINT"]
    assert unit["KillMode"] == ["mixed"]
    assert int(unit["TimeoutStopSec"][0]) > 3 * grace


def test_timer_fires_every_minute():
    unit = _unit(TIMER)
    assert unit["OnCalendar"] == ["minutely UTC"]
    assert int(unit["AccuracySec"][0].rstrip("s")) <= 10    # the default is a minute
    assert unit["Unit"] == [SERVICE.name]
    assert unit["WantedBy"] == ["timers.target"]


# ---------------------------------------------------------------------------
# The monitor
# ---------------------------------------------------------------------------

def test_monitor_is_registered_with_the_key_page_fixer_pushes():
    from lib.kuma import STANDALONE_SELF_PUSH_MONITORS
    fixer = _load("page_fixer_wiring", "page-fixer.py")
    assert STANDALONE_SELF_PUSH_MONITORS[MONITOR] == fixer.KUMA_PUSH_KEY


def test_monitor_goes_down_after_ten_minutes_of_silence():
    from lib.kuma import STANDALONE_SELF_PUSH_HEARTBEATS
    boot = _load("kuma_bootstrap_fixer", "bootstrap-kuma-monitors.py")
    down_after = (STANDALONE_SELF_PUSH_HEARTBEATS[MONITOR]
                  + boot.PUSH_MAXRETRIES * boot.PUSH_RETRY_INTERVAL_S)
    assert down_after == 600


def test_jobs_ledger_ties_the_timer_to_the_monitor():
    jobs = yaml.safe_load(_read(REPO / "manifest" / "jobs.yaml"))["jobs"]
    entry = jobs["manitoba-maint-page-fixer"]
    assert entry["timer"] == TIMER.relative_to(REPO).as_posix()
    assert entry["kuma_monitor"] == MONITOR


# ---------------------------------------------------------------------------
# The line on Kuma's channel
# ---------------------------------------------------------------------------

class _NotificationApi:
    def __init__(self, **config):
        self.config = dict(config)
        self.edits = []

    def get_notification(self, nid):
        return dict(self.config, id=nid)

    def edit_notification(self, nid, **kwargs):
        self.edits.append(kwargs)
        self.config.update(kwargs)


def test_channel_gets_the_fixed_line_once():
    boot = _load("kuma_bootstrap_fixer", "bootstrap-kuma-monitors.py")
    assert "Claude" in boot.CLAUDE_LINE and "DOWN" in boot.CLAUDE_LINE
    api = _NotificationApi()
    assert boot._ensure_claude_line(api, 1)
    assert boot._ensure_claude_line(api, 1)
    # applyExisting=True would attach the channel to every monitor (QFLX-123).
    assert api.edits == [{"discordPrefixMessage": boot.CLAUDE_LINE, "applyExisting": False}]


def test_channel_line_keeps_the_text_that_is_there():
    boot = _load("kuma_bootstrap_fixer", "bootstrap-kuma-monitors.py")
    api = _NotificationApi(discordPrefixMessage="<@1> heads up")
    assert boot._ensure_claude_line(api, 1)
    assert api.config["discordPrefixMessage"] == "<@1> heads up\n" + boot.CLAUDE_LINE


def test_a_line_that_cannot_be_set_fails_the_bootstrap():
    boot = _load("kuma_bootstrap_fixer", "bootstrap-kuma-monitors.py")

    class Broken(_NotificationApi):
        def edit_notification(self, nid, **kwargs):
            raise RuntimeError("refused")

    assert boot._ensure_claude_line(Broken(), 1) is False
    main = _read(MAINT / "bootstrap-kuma-monitors.py").split("def main(")[1]
    assert "line_ok = _ensure_claude_line(api, discord_id)" in main
    assert re.search(r"if not line_ok:\s*\n\s*return 1", main)


# ---------------------------------------------------------------------------
# The deploy (240)
# ---------------------------------------------------------------------------

def _staged() -> set:
    return set(re.findall(r"^\s+((?:scripts|manifest)/\S+)\s*\\$", _read(INSTALL_240), re.M))


def test_deploy_ships_the_fixer_and_all_it_loads():
    needed = {
        "scripts/maint/lib/fix_jobs.py", "scripts/maint/page-fixer.py",
        "scripts/maint/fixer_tools.py", "scripts/mcp/dispatch.py",
        "scripts/mcp/arr_library_peek.py", "scripts/mcp/arr_disk_usage.py",
        SERVICE.relative_to(REPO).as_posix(), TIMER.relative_to(REPO).as_posix(),
    }
    assert needed <= _staged()


def test_deployed_programs_are_real_executable_files():
    # deploy-drift compares every *.py under ~/scripts, and the mode git holds.
    for rel in ("scripts/maint/page-fixer.py", "scripts/maint/fixer_tools.py",
                "scripts/mcp/dispatch.py"):
        src = _read(INSTALL_240)
        assert re.search(r'cp -f "\$STG"/%s\s+~/%s\n' % (rel, rel), src), rel
        assert re.search(r"chmod (?:755|\+x)[^\n]*~/%s\b" % rel, src), rel
        mode = subprocess.run(["git", "-C", str(REPO), "ls-files", "-s", rel],
                              capture_output=True, text=True).stdout.split()[0]
        assert mode == "100755", rel


def test_deploy_installs_enables_and_checks_the_timer():
    src = _read(INSTALL_240)
    loop = src[src.index("for unit in \\"):src.index("; do", src.index("for unit in \\"))]
    assert SERVICE.name in loop and TIMER.name in loop
    assert "systemctl --user enable --now " + TIMER.name in src
    assert "list-timers " + TIMER.name in src
    assert "d.get('qflix-page-fixer')" in src


def test_deploy_needs_no_key_and_no_claude_binary():
    src = _read(INSTALL_240)
    assert "secret_exists claude" not in src
    assert not re.search(r"^[^#\n]*350-claude-fixer-install", src, re.M)


def _off_switch_script() -> str:
    m = re.search(r"sshm 'bash -s' <<'FIXEROFF'\n(.*?)\nFIXEROFF\n", _read(INSTALL_240), re.S)
    assert m, "off switch heredoc not found in 240"
    return m.group(1)


def test_off_switch_exists_before_any_fixer_code_lands():
    src = _read(INSTALL_240)
    assert src.index("<<'FIXEROFF'") < src.index("tar -cf - \\")
    # nothing else in the deploy touches the switch
    rest = src.replace(_off_switch_script(), "")
    assert not re.search(r"^\s*(?:rm|touch)\b[^\n]*page-fixer", rest, re.M)


@bash
def test_first_deploy_sets_the_off_switch_and_later_ones_leave_it(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    script = tmp_path / "off.sh"
    script.write_text('export HOME="%s"\n%s\n' % (home.as_posix(), _off_switch_script()),
                      newline="\n")
    off = home / ".opt" / "maint" / "page-fixer" / "off"

    def deploy():
        r = subprocess.run(["bash", script.as_posix()], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    deploy()
    assert off.is_file()
    deploy()
    assert off.is_file()
    off.unlink()                    # the operator switches the fixer on
    deploy()
    assert not off.exists()


# ---------------------------------------------------------------------------
# The pin and the installer (350)
# ---------------------------------------------------------------------------

def _pins() -> dict:
    return dict(re.findall(r"^(CLAUDE_CODE_\w+)=(.*)$", _read(VERSIONS), re.M))


def test_claude_code_is_pinned_with_a_checksum():
    pins = _pins()
    assert re.fullmatch(r"\d+\.\d+\.\d+", pins["CLAUDE_CODE_VERSION"])
    assert re.fullmatch(r"[0-9a-f]{64}", pins["CLAUDE_CODE_SHA256"])


def test_installer_never_reads_the_key():
    src = _read(INSTALL_350)
    assert "stat -c %a" in src and "600" in src
    assert not re.search(r"(?:cat|head|tail|read|source|<)\s*\S*(?:claude-fixer\.key|\$key\b)", src)
    assert "ANTHROPIC_API_KEY" not in src


# Keys come in two shapes: `sk-ant-api03-...`, and since late 2026 without the part
# that names the type. So the pattern asks for nothing but the prefix and the length.
API_KEY = r"sk-ant-[A-Za-z0-9_-]{60,}"


@pytest.mark.parametrize("prefix", ["sk-ant-", "sk-ant-api03-"])
def test_both_key_shapes_are_recognised(prefix):
    assert re.search(API_KEY, prefix + "9A9aA" * 19)


def test_no_api_key_is_in_the_repo():
    out = subprocess.run(["git", "-C", str(REPO), "grep", "-lE", API_KEY],
                         capture_output=True, text=True)
    # git grep: 0 = found, 1 = nothing found, anything else = the search did not run
    assert (out.returncode, out.stdout) == (1, "")


FAKE_CLAUDE = "#!/usr/bin/env bash\necho '9.9.9 (Claude Code)'\n"
KEY_TEXT = "not-a-real-key-7f3a"


class _Box:
    """A throwaway repo and box. `sshm` runs locally because of the marker."""

    def __init__(self, tmp: Path, sha: str | None = None):
        self.repo, self.home, self.stub = tmp / "repo", tmp / "home", tmp / "stub"
        for rel in ("scripts/configure", "scripts/lib", "secrets"):
            (self.repo / rel).mkdir(parents=True)
        for rel in ("scripts/configure/350-claude-fixer-install.sh",
                    "scripts/lib/ssh.sh", "scripts/lib/log.sh"):
            shutil.copy(REPO / rel, self.repo / rel)
        (self.repo / "versions.env").write_text(
            "CLAUDE_CODE_VERSION=9.9.9\nCLAUDE_CODE_SHA256=%s\n"
            % (sha or hashlib.sha256(FAKE_CLAUDE.encode()).hexdigest()), newline="\n")
        (self.home / "secrets").mkdir(parents=True)
        self.stub.mkdir()
        (tmp / "payload").write_text(FAKE_CLAUDE, newline="\n")
        (tmp / "host.id").write_text("test\n", newline="\n")
        self.tmp = tmp
        self.calls = tmp / "curl.log"
        self._stub("curl", 'echo "$*" >> "%s"\n'
                           'while [ "$1" != -o ]; do shift; done\n'
                           'cp "%s" "$2"\n' % (self.calls.as_posix(), (tmp / "payload").as_posix()))
        self._stub("stat", 'echo "${FAKE_MODE:-600}"\n')
        self._stub("ssh", 'echo "a test tried to reach a server" >&2\nexit 99\n')
        self._stub("python3", 'exec "%s" "$@"\n' % Path(sys.executable).as_posix())

    def _stub(self, name: str, body: str):
        (self.stub / name).write_text("#!/usr/bin/env bash\n" + body, newline="\n")

    def key(self):
        (self.home / "secrets" / "claude-fixer.key").write_text(KEY_TEXT + "\n", newline="\n")

    @property
    def binary(self) -> Path:
        return self.home / ".apps" / "claude-code" / "claude"

    def run(self, *args: str, mode: str = "600"):
        wrapper = self.tmp / "run.sh"
        wrapper.write_text(
            'chmod +x "{stub}"/*\n'
            'export PATH="$(cd "{stub}" && pwd):$PATH"\n'
            'export HOME="{home}"\n'
            'export QFLIX_HOST_ID_FILE="{marker}"\n'
            'bash "{script}" "$@"\n'.format(
                stub=self.stub.as_posix(), home=self.home.as_posix(),
                marker=(self.tmp / "host.id").as_posix(),
                script=(self.repo / "scripts/configure/350-claude-fixer-install.sh").as_posix()),
            newline="\n")
        env = dict(os.environ, FAKE_MODE=mode, USERPROFILE=str(self.home))
        for name in ("MANITOBA_STATE_DIR", "MANITOBA_SECRETS_DIR", "MANITOBA_SECRETS",
                     "MANITOBA_MANIFEST", "MANITOBA_MANIFEST_PATH", "SSHM_HOST"):
            env.pop(name, None)
        r = subprocess.run(["bash", wrapper.as_posix()] + list(args), capture_output=True,
                           text=True, encoding="utf-8", timeout=120, env=env)
        assert KEY_TEXT not in r.stdout + r.stderr
        return r


@bash
def test_installer_installs_the_pinned_binary_once(tmp_path):
    box = _Box(tmp_path)
    box.key()
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert box.binary.read_bytes() == FAKE_CLAUDE.encode()
    assert ("https://downloads.claude.ai/claude-code-releases/9.9.9/linux-x64/claude"
            in box.calls.read_text())
    assert box.run().returncode == 0
    assert len(box.calls.read_text().splitlines()) == 1


@bash
def test_installer_refuses_a_wrong_checksum(tmp_path):
    box = _Box(tmp_path, sha="0" * 64)
    box.key()
    r = box.run()
    assert r.returncode != 0 and "SHA-256" in r.stderr
    assert not box.binary.exists()
    assert not list(box.binary.parent.iterdir())        # no half file left


@bash
def test_installer_fails_without_a_key_of_mode_600(tmp_path):
    box = _Box(tmp_path)
    missing = box.run()
    assert missing.returncode != 0 and "claude-fixer.key" in missing.stderr
    assert box.binary.is_file()                         # the binary is in all the same
    box.key()
    loose = box.run(mode="644")
    assert loose.returncode != 0 and "600" in loose.stderr


# Appended to the box's copy of lib/notify.py: the real notify() runs, only the
# last step writes the post to a file instead of sending it.
NO_NETWORK = """

def _try_read_webhook_url():
    return "https://discord.invalid/hook"


def _post_discord(webhook_url, message, level):
    (Path.home() / "posted.json").write_text(json.dumps(message), encoding="utf-8")
    return True, ""
"""


@bash
def test_test_page_goes_out_and_is_queued_for_the_fixer(tmp_path):
    box = _Box(tmp_path)
    lib = box.home / "scripts" / "maint" / "lib"
    shutil.copytree(MAINT / "lib", lib, ignore=shutil.ignore_patterns("__pycache__"))
    with open(lib / "notify.py", "a", encoding="utf-8", newline="\n") as fh:
        fh.write("\nimport json\nfrom pathlib import Path\n" + NO_NETWORK)
    (box.home / ".opt" / "maint").mkdir(parents=True)
    shutil.copy(REPO / "manifest" / "apps.yaml", box.home / ".opt" / "maint" / "apps.yaml")
    r = box.run("--test-page")
    assert r.returncode == 0, r.stdout + r.stderr
    posted = json.loads((box.home / "posted.json").read_text(encoding="utf-8"))
    assert "Claude has been called." in posted
    queue = box.home / ".opt" / "maint" / "page-fixer" / "queue.jsonl"
    assert json.loads(queue.read_text().splitlines()[0])["monitor"] == "Manitoba Pusher"
    assert not box.calls.exists()                       # a test page installs nothing


@bash
def test_installer_refuses_an_unknown_argument(tmp_path):
    r = _Box(tmp_path).run("--test-pgae")
    assert r.returncode != 0 and "usage" in r.stderr.lower()
