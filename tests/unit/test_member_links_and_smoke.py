"""FR-DEP-01 (QFLX-138): the member status link, FAQ deploy drift, and smoke
tests that never stop a member stream."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PLACEHOLDER = "quadstronaut.seedbox.example.com"
STATUS_URL = f"https://uptimekuma-{PLACEHOLDER}/status/public"


def _read(rel):
    return (REPO / rel).read_text(encoding="utf-8")


def test_faq_status_links_open_the_live_status_page():
    links = re.findall(r'href="([^"]*/status/[^"]*)"', _read("scripts/data/qflix-faq.html"))
    assert len(links) >= 2
    assert set(links) == {STATUS_URL}


@pytest.mark.parametrize("rel", ["README.md", "docs/internal-app-tunnels.md"])
def test_docs_do_not_send_readers_to_the_dead_status_path(rel):
    text = _read(rel)
    assert "/status/manitoba" not in text
    assert "/status/public" in text


def test_every_kill_stream_call_in_a_smoke_test_is_a_dry_run():
    calls = []
    for script in sorted((REPO / "scripts").glob("smoke-test*.sh")):
        for line in script.read_text(encoding="utf-8").splitlines():
            code = line.strip()
            if code.startswith(("#", "echo ")):
                continue
            if re.search(r"kill_stream\.(sh|py)\b", code):
                calls.append(code)
    assert calls
    assert all("--dry-run" in c for c in calls), calls


def test_deploy_drift_canary_compares_the_faq():
    sh = _read("scripts/canaries/deploy-drift.sh")
    body = sh.split("RES=$(sshm '", 1)[1].split("') || RC=$?", 1)[0]
    assert "$REF:scripts/data/qflix-faq.html" in body
    assert "STAGE=deploy-faq-drift" in body
    # The whole remote script sits inside sshm '...': an apostrophe would end it.
    assert "'" not in body


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


_TOOLS = all(shutil.which(t) for t in ("git", "bash", "md5sum", "python3"))


@pytest.mark.skipif(os.name != "posix" or not _TOOLS, reason="runs the canary body; needs posix bash")
def test_canary_body_reports_a_stale_faq(tmp_path):
    repo, home = tmp_path / "src", tmp_path / "home"
    inst = "scripts/configure/240-maintenance-install.sh"
    files = {
        inst: f'cp -f "$STG"/{inst} ~/{inst}\n',
        "scripts/maint/lib/deploy_parity.py": _read("scripts/maint/lib/deploy_parity.py"),
        "scripts/data/qflix-faq.html": f'<a href="{STATUS_URL}">status</a>\n',
    }
    for rel, content in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content.encode())
    subprocess.run(["git", "init", "-q", "-b", "master", str(repo)], check=True)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "box")
    _git(repo, "remote", "add", "origin", str(repo))
    (home / "scripts").mkdir(parents=True)
    (home / "secrets").mkdir()
    (home / "secrets" / "seedbox.host").write_text("slot.example.net\n")
    faq = home / "www" / "qflix-faq" / "index.html"
    faq.parent.mkdir(parents=True)

    body = _read("scripts/canaries/deploy-drift.sh").split(
        "RES=$(sshm '", 1)[1].split("') || RC=$?", 1)[0]
    env = {**os.environ, "HOME": str(home), "QFLIX_SRC_DIR": str(repo),
           "QFLIX_DEPLOYED_DIR": str(home / "scripts"), "QFLIX_DRIFT_REF": "master"}

    def run():
        return subprocess.run(["bash", "-c", body], env=env, capture_output=True, text=True)

    r = run()  # never deployed
    assert r.returncode == 1 and "STAGE=deploy-faq-drift" in r.stderr, r.stderr

    current = files["scripts/data/qflix-faq.html"].replace(PLACEHOLDER, "slot.example.net")
    faq.write_bytes(current.encode())
    # The fixture has no manifest, so a current FAQ is proven by the canary
    # getting past it to the parity leg that follows.
    r = run()
    assert "deploy-faq-drift" not in r.stderr and "STAGE=deploy-parity" in r.stderr, r.stderr

    faq.write_bytes((current + "<p>old</p>\n").encode())
    r = run()
    assert r.returncode == 1 and "STAGE=deploy-faq-drift" in r.stderr, r.stderr
