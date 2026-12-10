"""qbit-stall canary auth secret split (QFLX-126).

~/secrets/qbittorrent.password, when non-empty, is the qBit login; otherwise
the canary keeps using the shared htpasswd.password exactly as before.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.test_canary_sab_stall_pp import FAKE_PY3, _posix

REPO = Path(__file__).resolve().parents[2]
CANARY = REPO / "scripts" / "canaries" / "qbit-stall.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

# Records the password the canary sends to qBit login.
FAKE_CURL = r'''#!/usr/bin/env bash
url=""; out=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift ;;
    password=*) printf '%s' "${1#password=}" > "$FAKE_DIR/pw.sent" ;;
    http*) url="$1" ;;
  esac
  shift
done
case "$url" in
  *auth/login*) printf 'Ok.\n' > "$out"; printf '200' ;;
  *transfer/info*) cat "$FAKE_DIR/transfer.json" ;;
  *torrents/info*) printf '[]' ;;
  *) exit 22 ;;
esac
'''


def _run(tmp: Path, secrets: dict):
    home = tmp / "home"
    (home / "secrets").mkdir(parents=True, exist_ok=True)
    for name, val in secrets.items():
        (home / "secrets" / name).write_text(val)
    fake = tmp / "fake"
    fake.mkdir(exist_ok=True)
    (fake / "transfer.json").write_text(json.dumps({"dl_info_speed": 0, "up_info_speed": 0}))
    for name, body in (("curl", FAKE_CURL),
                       ("python3", FAKE_PY3.replace("@PY@", _posix(sys.executable)))):
        p = fake / name
        p.write_text(body, newline="\n")
        p.chmod(0o755)
    marker = tmp / "host.id"
    marker.write_text("test-slot\n")
    env = dict(os.environ, HOME=_posix(home), FAKE_DIR=_posix(fake),
               QFLIX_HOST_ID_FILE=_posix(marker),
               PATH=str(fake) + os.pathsep + os.environ.get("PATH", ""))
    r = subprocess.run(["bash", _posix(CANARY)], env=env, capture_output=True,
                       text=True, timeout=60)
    sent = (fake / "pw.sent").read_text() if (fake / "pw.sent").exists() else None
    return r, sent


def test_dedicated_qbit_password_wins_when_present(tmp_path):
    r, sent = _run(tmp_path, {"htpasswd.password": "shared\n", "qbittorrent.password": "dedicated\n"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sent == "dedicated"


def test_falls_back_to_htpasswd_when_dedicated_file_absent(tmp_path):
    r, sent = _run(tmp_path, {"htpasswd.password": "shared\n"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sent == "shared"


def test_falls_back_to_htpasswd_when_dedicated_file_empty(tmp_path):
    r, sent = _run(tmp_path, {"htpasswd.password": "shared\n", "qbittorrent.password": ""})
    assert r.returncode == 0, r.stdout + r.stderr
    assert sent == "shared"
