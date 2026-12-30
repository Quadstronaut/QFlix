#!/usr/bin/env python3
"""kuma_channels.py -- mute or un-mute ONE box's Kuma human channels (I-1).

Invariant I-1: exactly one side pages a human at any moment. On each box, a
Kuma monitor pages a human through every DEFAULT notification channel except
the auto-heal webhook (which targets that box's own maint daemon, not a person,
so it stays attached on a muted side. It has never actually delivered a POST:
the Kuma container cannot reach the daemon, and auto-heal runs from the pusher).

Runs ON the box, fed over ssh stdin, so nothing has to be deployed first:

    ssh <box> "python3 - status" < scripts/migrate/kuma_channels.py
    ssh <box> "python3 - mute"   < scripts/migrate/kuma_channels.py
    ssh <box> "python3 - loud"   < scripts/migrate/kuma_channels.py

status prints one JSON object: reachable, monitors, human_ids,
monitors_with_human, monitors_without_human, paging_expected. mute/loud are
idempotent and end with the same JSON (re-read after the edit, never trusted
from the write).

QFLX-123: "loud" no longer means "every monitor pages a human". Only the
member-facing set (the `paging:` block of the box's DEPLOYED manifest,
~/.opt/maint/apps.yaml) carries a human channel; every other monitor keeps only
auto-heal. So loud attaches humans to exactly that set and strips them from the
rest, and `paging_expected` lets migrate_manifest.py check the loud side against
the set instead of "no monitor is quiet". If the manifest is unreadable or has
no paging block, loud falls back to every monitor (paging_expected null): a
too-loud side is noisy, a silent one is an outage nobody hears about.

Kuma on the box: port from ~/secrets/uptimekuma.port, login quadstronaut with
the first that works of ~/secrets/{uptimekuma,htpasswd,shared-admin}.password (the
same order as maint/lib/kuma_auth.py). Exit 0 ok, 1 edit failed, 2 Kuma
unreachable / client library missing (could-not-assert).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Set

AUTOHEAL = "Manitoba auto-heal webhook"
USER = "quadstronaut"
# Mirror of scripts/maint/lib/paging.py's reader. This file is fed to the box
# over ssh stdin and cannot import from the repo; tests/unit/test_paging.py
# pins that both read the same set from the real manifest.
DEPLOYED_MANIFEST = Path.home() / ".opt" / "maint" / "apps.yaml"


def paging_names(path: Path = DEPLOYED_MANIFEST) -> Optional[Set[str]]:
    """Member-facing monitor names from the manifest `paging:` block, or None
    when that cannot be determined (fail loud: the caller pages everything)."""
    try:
        import yaml  # system python3 on the box ships pyyaml (lib.manifest needs it)
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write("paging block unreadable (%s): %s\n" % (path, type(exc).__name__))
        return None
    block = (data or {}).get("paging") if isinstance(data, dict) else None
    if not isinstance(block, dict) or not block:
        return None
    return {str(k) for k in block}


def human_ids(notifications: Iterable[dict]) -> Set[int]:
    """Default channels that reach a person: every isDefault one but auto-heal."""
    return {int(n["id"]) for n in notifications
            if n.get("isDefault") and n.get("name") != AUTOHEAL}


def attached(monitor: dict) -> Set[int]:
    raw = monitor.get("notificationIDList") or {}
    if isinstance(raw, dict):
        return {int(k) for k, v in raw.items() if v}
    return {int(x) for x in raw}


def plan(monitors: Iterable[dict], humans: Set[int], action: str,
         paging: Optional[Set[str]] = None) -> List[tuple]:
    """[(monitor_id, new_id_set)] for monitors that need an edit.

    loud + `paging`: humans on exactly the member-facing names, off the rest.
    loud without it: humans on every monitor (the pre-QFLX-123 fallback)."""
    out = []
    for m in monitors:
        cur = attached(m)
        if action == "mute":
            new = cur - humans
        elif paging is not None and m.get("name") not in paging:
            new = cur - humans
        else:
            new = cur | humans
        if new != cur:
            out.append((m["id"], new))
    return out


def summary(monitors: List[dict], humans: Set[int],
            paging: Optional[Set[str]] = None) -> dict:
    with_h = sum(1 for m in monitors if attached(m) & humans)
    return {"reachable": True, "monitors": len(monitors), "human_ids": sorted(humans),
            "monitors_with_human": with_h, "monitors_without_human": len(monitors) - with_h,
            "paging_expected": (len(paging) if paging is not None else None)}


# Same order as scripts/maint/lib/kuma_auth.py. Kept here because this file also runs
# on a new box before the maint library is in place; a test compares the two (QFLX-126).
KUMA_PASSWORD_NAMES = ("uptimekuma.password", "htpasswd.password", "shared-admin.password")


def _secret(name: str) -> str:
    return (Path.home() / "secrets" / name).read_text(encoding="utf-8").strip()


def main(argv: List[str]) -> int:
    action = argv[0] if argv else "status"
    if action not in ("status", "mute", "loud"):
        sys.stderr.write("STAGE=usage msg=kuma_channels-action-must-be-status|mute|loud\n")
        return 2
    try:
        from uptime_kuma_api import UptimeKumaApi
    except ImportError:
        print(json.dumps({"reachable": False, "error": "uptime_kuma_api-missing"}))
        return 2
    try:
        port = _secret("uptimekuma.port")
    except OSError:
        print(json.dumps({"reachable": False, "error": "no-uptimekuma.port-secret"}))
        return 2
    api = None
    try:
        api = UptimeKumaApi("http://127.0.0.1:%s" % port)
        logged = False
        for pw in KUMA_PASSWORD_NAMES:
            try:
                value = _secret(pw)
                if not value:          # an empty file must not hide the shared password
                    continue
                api.login(USER, value)
                logged = True
                break
            except Exception as exc:  # wrong/missing password: try the next one
                sys.stderr.write("kuma login with %s failed: %s\n" % (pw, type(exc).__name__))
        if not logged:
            print(json.dumps({"reachable": False, "error": "login-failed"}))
            return 2
        humans = human_ids(api.get_notifications())
        paging = paging_names()
        if action != "status":
            for mid, ids in plan(api.get_monitors(), humans, action, paging):
                api.edit_monitor(mid, notificationIDList={str(i): True for i in sorted(ids)})
        print(json.dumps(summary(api.get_monitors(), humans, paging)))
        return 0
    except Exception as exc:
        print(json.dumps({"reachable": False, "error": "%s:%s" % (type(exc).__name__, exc)}))
        return 1 if action != "status" else 2
    finally:
        if api is not None:
            try:
                api.disconnect()
            except Exception as exc:
                sys.stderr.write("kuma disconnect: %s\n" % exc)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
