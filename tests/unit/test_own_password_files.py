"""QFLX-126: a service with its own password file is never logged in to with the shared one.

qBittorrent, Uptime Kuma, SABnzbd and the web server stopped sharing one password
in December 2026. These scripts were missed at first and kept using the shared file.
"""
import importlib.util
import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "maint"))

KUMA_CHANNELS = REPO / "scripts/migrate/kuma_channels.py"

# script -> (own file, the variable that ends up holding the password)
SHELL_READERS = {
    "scripts/ops/tautulli-gate-watch.sh": ("uptimekuma.password", "kpw"),
    "scripts/configure/43-listmonk-install.sh": ("listmonk.admin_password", "ADMIN_PASS"),
    "scripts/configure/90-sabnzbd-usenet-install.sh": ("sabnzbd.password", "P"),
}


def _kuma_channels():
    spec = importlib.util.spec_from_file_location("kuma_channels_qflx126", KUMA_CHANNELS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_kuma_channels_uses_the_same_order_as_the_other_kuma_scripts():
    from lib.kuma_auth import KUMA_PASSWORD_NAMES
    assert tuple(_kuma_channels().KUMA_PASSWORD_NAMES) == KUMA_PASSWORD_NAMES


@pytest.mark.parametrize("files,expected", [
    ({"uptimekuma.password": "own", "htpasswd.password": "shared"}, "own"),
    ({"htpasswd.password": "shared"}, "shared"),
    ({"uptimekuma.password": "  \n", "htpasswd.password": "shared"}, "shared"),
])
def test_kuma_channels_login(tmp_path, monkeypatch, capsys, files, expected):
    mod = _kuma_channels()
    secrets = tmp_path / "secrets"
    secrets.mkdir()
    (secrets / "uptimekuma.port").write_text("1\n")
    for name, value in files.items():
        (secrets / name).write_text(value + "\n")
    monkeypatch.setattr(mod.Path, "home", staticmethod(lambda: tmp_path))
    tried = []

    class Api:
        def __init__(self, url):
            pass

        def login(self, user, password):
            tried.append(password)
            if password != expected:
                raise RuntimeError("bad login")

        def get_notifications(self):
            return []

        def get_monitors(self):
            return []

        def disconnect(self):
            pass

    monkeypatch.setitem(sys.modules, "uptime_kuma_api", types.SimpleNamespace(UptimeKumaApi=Api))
    assert mod.main(["status"]) == 0
    assert tried == [expected]                 # first try is right: no failed logins in Kuma
    out = capsys.readouterr()
    assert expected not in out.out + out.err   # a password is never printed


@pytest.mark.parametrize("script", SHELL_READERS)
@pytest.mark.parametrize("own,expected", [("own-pw", "own-pw"), (None, "shared-pw"), ("", "shared-pw")])
def test_shell_scripts_prefer_the_own_file(tmp_path, script, own, expected):
    """Run the real lines of the script that pick the password, against temporary files."""
    name, var = SHELL_READERS[script]
    text = (REPO / script).read_text(encoding="utf-8")
    block = re.search(r"# BEGIN password-choice\n(.*?)# END password-choice", text, re.S)
    assert block, f"{script}: password-choice block is missing"
    home = tmp_path / "secrets"
    home.mkdir()
    (home / "htpasswd.password").write_text("shared-pw\n")
    if own is not None:
        (home / name).write_text(own + ("\n" if own else ""))
    body = block.group(1).replace("local ", "")
    # sshm runs its argument on the box; here it only has to print the value it would use
    prelude = (
        'SECRETS=secrets; SECRETS_DIR=secrets\n'
        'die() { echo "die: $*" >&2; exit 1; }\n'
        'secret_read() { tr -d "[:space:]" < "secrets/$1"; }\n'
        'app-sabnzbd() { printf "%s" "$3"; }\n'
        'sshm() { HOME=.; eval "$1"; }\n'
    )
    tail = "" if var == "P" else f'printf "%s" "${var}"\n'
    run = subprocess.run(["bash", "-c", prelude + body + tail], cwd=tmp_path,
                         capture_output=True, text=True, timeout=30)
    assert run.stdout.strip() == expected, run.stderr


def test_a_new_box_gets_every_own_password_file():
    text = (REPO / "scripts/migrate/15-bootstrap-new.sh").read_text(encoding="utf-8")
    listed = re.search(r"IDENTITY_SECRETS=\((.*?)\n\)", text, re.S).group(1).split()
    for name in ("qbittorrent.password", "uptimekuma.password", "sabnzbd.password",
                 "listmonk.admin_password", "htpasswd.password"):
        assert name in listed
