"""Kuma login-candidate order (QFLX-126): test names carry kuma_password."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts" / "maint"))

from lib.kuma_auth import kuma_password_candidates  # noqa: E402


def _reader(files):
    def read(name):
        if name not in files:
            raise FileNotFoundError(name)
        return files[name]
    return read


def test_kuma_password_dedicated_file_is_tried_first():
    got = kuma_password_candidates(_reader(
        {"uptimekuma.password": "k", "htpasswd.password": "h", "shared-admin.password": "s"}))
    assert [n for n, _ in got] == ["uptimekuma.password", "htpasswd.password", "shared-admin.password"]


def test_kuma_password_order_unchanged_when_dedicated_file_absent():
    got = kuma_password_candidates(_reader({"htpasswd.password": "h", "shared-admin.password": "s"}))
    assert [n for n, _ in got] == ["htpasswd.password", "shared-admin.password"]


def test_kuma_password_empty_dedicated_file_is_skipped():
    got = kuma_password_candidates(_reader({"uptimekuma.password": "", "htpasswd.password": "h"}))
    assert [n for n, _ in got] == ["htpasswd.password"]


def test_kuma_password_none_present_is_empty():
    assert kuma_password_candidates(_reader({})) == []


@pytest.mark.parametrize("rel", [
    "scripts/maint/bootstrap-kuma-monitors.py",
    "scripts/configure/72-mcp-workstation-kuma-monitor.py",
    "scripts/maint/audit-kuma-state.py",
])
def test_kuma_password_every_script_uses_the_shared_order(rel):
    src = (REPO / rel).read_text(encoding="utf-8")
    assert "kuma_password_candidates" in src
    assert 'for pw_name in ("htpasswd.password"' not in src
