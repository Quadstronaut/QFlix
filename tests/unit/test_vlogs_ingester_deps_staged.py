"""QFLX-50: every file the vlogs ingester imports from ~/scripts must be shipped
by the routine 240 deploy (and covered by deploy-drift), else a 240 run leaves
the box stale and the canary goes red.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from lib import deploy_parity

REPO = Path(__file__).resolve().parents[2]
INGESTER = REPO / "scripts" / "maint" / "qflix-vlogs-ingest.py"
INSTALL_240 = REPO / "scripts" / "configure" / "240-maintenance-install.sh"
INSTALL_80 = REPO / "scripts" / "configure" / "80-vlogs-install.sh"
DRIFT = REPO / "scripts" / "canaries" / "deploy-drift.sh"


def _repo_local_imports() -> set[str]:
    """Repo paths of modules the ingester imports from scripts/mcp or
    scripts/maint, directly or through another of them (everything else is
    stdlib)."""
    out: set[str] = set()
    todo = [INGESTER]
    while todo:
        tree = ast.parse(todo.pop().read_text(encoding="utf-8"))
        names = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                names |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0:
                names.add(n.module.split(".")[0])
        for name in names:
            for d in ("mcp", "maint"):
                rel = f"scripts/{d}/{name}.py"
                if rel not in out and (REPO / rel).is_file():
                    out.add(rel)
                    todo.append(REPO / rel)
    return out


def _staged(text: str) -> set[str]:
    return set(re.findall(r"^\s*(scripts/[\w./-]+?)\s*\\?$", text, re.M))


def _need() -> set[str]:
    return _repo_local_imports() | {"scripts/maint/qflix-vlogs-ingest.py"}


def test_ingester_imports_resolve_to_something():
    assert "scripts/mcp/logs.py" in _repo_local_imports()
    # QFLX-137: reached only through logs.py.
    assert "scripts/mcp/log_privacy.py" in _repo_local_imports()


def test_240_stages_and_copies_ingester_and_every_import():
    text = INSTALL_240.read_text(encoding="utf-8")
    missing = _need() - _staged(text)
    assert not missing, f"240 does not stage: {sorted(missing)}"
    for rel in _need():
        assert f'"$STG"/{rel} ' in text, f"240 stages but never copies {rel}"


def test_80_stages_every_import_for_first_install():
    missing = _need() - _staged(INSTALL_80.read_text(encoding="utf-8"))
    assert not missing, f"80 does not stage: {sorted(missing)}"


def test_240_does_not_restart_victorialogs():
    assert "restart victorialogs" not in INSTALL_240.read_text(encoding="utf-8")


def _drift_covered() -> set[str]:
    """Repo paths deploy-drift actually byte-compares after a 240 deploy,
    derived by deploy-drift's OWN rule (QFLX-52): what 240 stages, narrowed to
    the canary's walk (in_drift_scope) and, under configure/, to what an
    installer ships. Text-matching "*.py" in the canary proved nothing."""
    inst = INSTALL_240.read_text(encoding="utf-8")
    shipped = deploy_parity.shipped_configure_from_text(inst)
    out = set()
    for rel in _staged(inst):
        sub = rel[len("scripts/"):]
        if not deploy_parity.in_drift_scope(sub):
            continue
        if sub.startswith("configure/") and sub[len("configure/"):] not in shipped:
            continue
        out.add(rel)
    return out


def test_deploy_drift_covers_ingester_and_every_import():
    covered = _drift_covered()
    assert len(covered) >= 50, f"covered-set derivation found only {len(covered)}"
    missing = _need() - covered
    assert not missing, f"deploy-drift does not compare: {sorted(missing)}"
    # The canary walk is the one deploy_parity mirrors (pinned in test_deploy_parity).
    assert "--shipped-configure" in DRIFT.read_text(encoding="utf-8")
