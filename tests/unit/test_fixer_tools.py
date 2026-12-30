"""QFLX-139 FR-FIX-03: the one program an unattended Claude may run.

What is pinned here: the exact list of actions, the refused logs, the start
grace, the read-only monitors, that no shell character gets through, that every
call is recorded, and that nothing secret is printed.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "maint" / "fixer_tools.py"
MANIFEST = REPO / "manifest" / "apps.yaml"

READING = {"help", "status", "quota", "unit", "logs"}
ACTING = {"canary", "recover", "restart", "restart-kuma", "restart-pusher",
          "search", "unstick"}
READ_ONLY = ("QFlix Entitlement Gate", "Canary Quota", "Canary REA Liveness")

# One valid call per acting action.
VALID_ACTS = (["canary", "movie"], ["recover", "sonarr"], ["restart", "sonarr"],
              ["restart-kuma"], ["restart-pusher"], ["search", "sonarr"],
              ["unstick", "sonarr", "7"])


def _load():
    spec = importlib.util.spec_from_file_location("fixer_tools_under_test", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


ft = _load()

from lib import lifecycle, recovery, runtime_parity, suppression  # noqa: E402

REAL_RECOVERY_RUN = recovery.run


@pytest.fixture
def box(monkeypatch):
    """A job on a normal monitor, outside the window, with every way to touch
    the machine replaced. `box.calls` holds what would have been run."""
    monkeypatch.setenv("MANITOBA_MANIFEST", str(MANIFEST))
    monkeypatch.setenv(ft.JOB_ENV, "job-1")
    monkeypatch.setenv(ft.MONITORS_ENV, json.dumps(["Seerr"]))
    monkeypatch.setattr(ft, "_in_window", lambda: False)
    monkeypatch.setattr(lifecycle, "start_age_s", lambda app: None)
    monkeypatch.setattr(runtime_parity, "check", lambda app, **kw: [])

    state = SimpleNamespace(calls=[], result=(0, "", ""), show=(0, "", ""), queue=[],
                            monkeypatch=monkeypatch)

    def fake_run(cmd, **kw):
        assert isinstance(cmd, list), "a command must be an argument list"
        assert not kw.get("shell"), "no shell"
        assert kw.get("timeout"), "every command needs a time limit"
        state.calls.append(list(cmd))
        rc, out, err = state.show if "show" in cmd else state.result
        return subprocess.CompletedProcess(cmd, rc, out, err)

    def fake_dispatch(argv):
        state.calls.append(["dispatch"] + list(argv))
        return {"ok": True, "verb": argv[0], "target": None, "verdict": "done",
                "lines": [], "elapsed_s": 0.0}

    def fake_recover(name, *, manifest=None):
        state.calls.append(["recovery.run", name])
        return {"app": name, "event": "recovered", "attempts": 1,
                "final_health": "ok", "kuma_status": "up"}

    monkeypatch.setattr(ft.subprocess, "run", fake_run)
    monkeypatch.setattr(ft._dispatch(), "dispatch", fake_dispatch)
    monkeypatch.setattr(recovery, "run", fake_recover)
    monkeypatch.setattr(ft, "_queue_items", lambda slug: state.queue)
    monkeypatch.setattr(ft, "_kuma_restart_argv", lambda: ["app-uptimekuma", "restart"])
    return state


def records():
    path = Path(os.environ["MANITOBA_STATE_DIR"]) / "page-fixer" / "actions.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def acted(box):
    """The calls that change something (systemctl show only reads)."""
    return [c for c in box.calls if "show" not in c]


# --- the list ---------------------------------------------------------------

def test_exact_list_of_actions():
    assert set(ft.ACTIONS) == READING | ACTING
    assert {n for n, a in ft.ACTIONS.items() if a.kind == "read"} == READING
    assert {n for n, a in ft.ACTIONS.items() if a.kind == "act"} == ACTING


@pytest.mark.parametrize("name", [
    "start", "stop", "app.start", "app.stop", "app.restart", "starr", "delete",
    "reap", "upgrade", "downgrade", "deploy", "bash", "sh", "cat", "edit",
    "secret", "env", "--help", "-c", "", "help;id", "STATUS",
])
def test_anything_else_is_refused(box, name):
    ans = ft.run([name])
    assert ans["refused"] and not ans["ok"]
    assert box.calls == []
    assert any(line.startswith("restart-kuma") for line in ans["lines"]), "shows the list"


def test_no_argument_means_help(box):
    ans = ft.run([])
    assert ans["ok"] and ans["verb"] == "help"
    text = "\n".join(ans["lines"])
    for name in ft.ACTIONS:
        assert name in text
    assert "operator needed" in text, "a code defect is reported, not repaired"


def test_the_program_never_uses_a_shell():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword):
            assert node.arg != "shell"
        if isinstance(node, ast.Attribute):
            assert node.attr not in ("system", "popen", "Popen", "getoutput", "execv")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("eval", "exec")


# --- arguments --------------------------------------------------------------

HOSTILE = [
    "sonarr;id", "sonarr id", "$(id)", "`id`", "sonarr|id", "sonarr&&id", "sonarr\n",
    "sonarr\nid", "../sonarr", "/etc/passwd", "--slug", "-h", "son*rr", "sonarr>x",
    "sonarr'", 'sonarr"', "sonarr\\", "~", "", "SONARR", "sonarr\x00", "x" * 200,
]


@pytest.mark.parametrize("bad", HOSTILE)
def test_no_shell_character_passes(box, bad):
    for name, action in ft.ACTIONS.items():
        for i in range(len(action.params)):
            good = ["sonarr", "7"][:len(action.params)]
            ans = ft.run([name] + good[:i] + [bad] + good[i + 1:])
            # Stopped by the argument check itself, not later by an unknown name.
            assert ans["refused"] and "wrong arguments" in ans["verdict"], (name, bad)
            if len(bad) > 1 and bad not in ("--slug", "SONARR", "-h"):
                shown = " | ".join([ans["verdict"], str(ans["target"])] + ans["lines"])
                assert bad not in shown, "a bad argument is not echoed"
    assert box.calls == []


@pytest.mark.parametrize("argv", [
    ["unstick", "sonarr"], ["unstick", "sonarr", "7", "8"], ["unstick", "sonarr", "x"],
    ["unstick", "sonarr", "-7"], ["restart"], ["restart", "sonarr", "radarr"],
    ["quota", "x"], ["restart-kuma", "now"], ["logs", "sonarr", "x"],
    ["logs", "sonarr", "--tail"], ["logs", "sonarr", "٣"], ["status", "sonarr", "x"],
])
def test_wrong_number_or_kind_of_arguments(box, argv):
    assert ft.run(argv)["refused"]
    assert box.calls == []


# --- logs -------------------------------------------------------------------

@pytest.mark.parametrize("app", ["plex", "seerr", "tautulli", "listmonk", "nginx"])
def test_logs_with_member_identity_are_refused(box, app):
    # Refused here on its own account, also if the phone's list ever grows.
    box.monkeypatch.setattr(ft._dispatch(), "LOG_SAFE_APPS",
                            ft._dispatch().LOG_SAFE_APPS + (app,))
    ans = ft.run(["logs", app])
    assert ans["refused"] and "member" in ans["verdict"]
    assert box.calls == []


@pytest.mark.parametrize("app", ["qflix-newsletter", "postgres", "entitlement", "nope"])
def test_logs_outside_the_safe_list_are_refused(box, app):
    assert ft.run(["logs", app])["refused"]
    assert box.calls == []


def test_safe_logs_are_shown(box):
    assert ft.run(["logs", "sonarr", "50"])["ok"]
    assert ft.run(["logs", "maint-pusher"])["ok"]
    assert box.calls[0] == ["dispatch", "logs", "sonarr", "--tail", "50"]
    assert box.calls[1][:3] == ["dispatch", "logs", "maint-pusher"]


# --- status and unit --------------------------------------------------------

def test_status_and_quota_use_the_phone_handlers(box):
    assert ft.run(["status"])["ok"] and ft.run(["quota"])["ok"]
    assert box.calls == [["dispatch", "status"], ["dispatch", "quota"]]


def test_status_hides_the_host_name(box):
    box.monkeypatch.setattr(ft._dispatch(), "dispatch", lambda argv: {
        "ok": True, "verdict": "x", "lines": [], "doc": {"meta": {"host": "seedbox"}, "quota": {}}})
    assert ft.run(["status"])["doc"] == {"meta": {}, "quota": {}}


QUEUE = [
    {"id": 7, "title": "Dead.Release", "status": "warning",
     "errorMessage": "The download is stalled with no connections"},
    {"id": 8, "title": "Good.Release", "status": "downloading", "trackedDownloadStatus": "ok"},
    {"id": 9, "title": "Not.Imported", "status": "completed", "trackedDownloadStatus": "warning",
     "statusMessages": [{"title": "x", "messages": ["Not an upgrade"]}]},
    {"id": 10, "title": "Client.Down", "status": "downloadClientUnavailable",
     "errorMessage": "Unable to communicate with qBittorrent"},
]


def test_status_of_an_arr_gives_the_queue_ids(box):
    box.queue = QUEUE
    ans = ft.run(["status", "sonarr"])
    text = "\n".join(ans["lines"])
    assert ans["ok"] and "2 of 4" in ans["verdict"]
    assert "7 Dead.Release" in text and "stalled" in text
    assert "9 Not.Imported" in text and "Not an upgrade" in text
    assert "Good.Release" not in text and "Client.Down" not in text
    assert ft.run(["status", "plex"])["refused"]


def test_unit_reads_only_harmless_properties(box):
    box.show = (0, "Id=qflix-seerr.service\nActiveState=failed\nSubState=failed\n"
                   "Result=oom-kill\n", "")
    ans = ft.run(["unit", "seerr"])
    assert ans["ok"] and "failed" in ans["verdict"]
    cmd = box.calls[0]
    assert cmd[:3] == ["systemctl", "--user", "show"] and "qflix-seerr.service" in cmd
    # `systemctl status` prints log lines; ExecStart and Environment can hold a secret.
    joined = " ".join(cmd)
    for word in ("Environment", "ExecStart", "StatusText", "--all"):
        assert word not in joined
    assert "status" not in cmd


@pytest.mark.parametrize("name,unit", [
    ("maint-pusher", "manitoba-maint-pusher.service"),
    ("entitlement", "manitoba-maint-entitlement.timer"),
    ("canary-quota", "manitoba-maint-canary-quota.timer"),
    ("canary-rea-liveness", "manitoba-maint-canary-rea-liveness.service"),
    ("kometa", "kometa.timer"),
])
def test_unit_knows_the_units_behind_the_monitors(box, name, unit):
    ft.run(["unit", name])
    assert unit in box.calls[0]


def test_unit_of_unknown_name_or_without_unit(box):
    for name in ("nope", "canary-nope", "python-plexapi"):
        assert ft.run(["unit", name])["refused"], name
    assert box.calls == []


def test_unit_of_plex_uses_the_panel(box):
    box.monkeypatch.setattr(lifecycle, "status", lambda app: lifecycle.LifecycleResult(
        False, 0.1, "", "", "version 1; port 1 not listening"))
    ans = ft.run(["unit", "plex"])
    assert ans["ok"] and "not listening" in ans["verdict"]


# --- read-only monitors -----------------------------------------------------

@pytest.mark.parametrize("monitor", READ_ONLY)
@pytest.mark.parametrize("argv", VALID_ACTS, ids=lambda a: a[0])
def test_read_only_monitors_offer_no_repair(box, monitor, argv):
    box.queue = QUEUE
    for monitors in ([monitor], ["Seerr", monitor], [" %s " % monitor.lower()]):
        box.monkeypatch.setenv(ft.MONITORS_ENV, json.dumps(monitors))
        ans = ft.run(argv)
        assert ans["refused"] and "report the cause" in ans["verdict"]
    assert box.calls == []
    assert ft.run(["status"])["ok"] and ft.run(["quota"])["ok"]


def test_offered_actions():
    assert set(ft.offered_actions(["Plex"])) == READING | ACTING
    assert set(ft.offered_actions(["Plex", "Canary Quota"])) == READING
    assert set(ft.offered_actions([])) == READING


def test_the_manifest_can_add_a_read_only_monitor(box, tmp_path):
    doc = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    doc["fixer"] = {"read_only_monitors": ["Plex"]}      # does not remove the fixed three
    path = tmp_path / "apps.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    box.monkeypatch.setenv("MANITOBA_MANIFEST", str(path))
    assert set(ft.offered_actions(["Plex"])) == READING
    assert set(ft.offered_actions(["Canary Quota"])) == READING
    assert set(ft.offered_actions(["Seerr"])) == READING | ACTING


def test_an_unreadable_manifest_offers_no_repair(box, tmp_path):
    path = tmp_path / "apps.yaml"
    path.write_text("{", encoding="utf-8")
    box.monkeypatch.setenv("MANITOBA_MANIFEST", str(path))
    assert ft.run(["restart-pusher"])["refused"]
    assert box.calls == []


@pytest.mark.parametrize("raw", [None, "", "Seerr", "[]", '[""]', "[1]", '{"a": 1}', '"Seerr"'])
def test_without_a_known_monitor_nothing_is_repaired(box, raw):
    if raw is None:
        box.monkeypatch.delenv(ft.MONITORS_ENV)
    else:
        box.monkeypatch.setenv(ft.MONITORS_ENV, raw)
    for argv in VALID_ACTS:
        assert ft.run(argv)["refused"]
    assert box.calls == []
    assert ft.run(["status"])["ok"]


@pytest.mark.parametrize("job", [None, "", "a b", "x" * 200])
def test_without_a_job_id_nothing_is_repaired(box, job):
    if job is None:
        box.monkeypatch.delenv(ft.JOB_ENV)
    else:
        box.monkeypatch.setenv(ft.JOB_ENV, job)
    assert ft.run(["restart", "sonarr"])["refused"]
    assert box.calls == []


def test_nothing_is_repaired_in_the_maintenance_window(box):
    box.monkeypatch.setattr(ft, "_in_window", lambda: True)
    for argv in VALID_ACTS:
        ans = ft.run(argv)
        assert ans["refused"] and "maintenance window" in ans["verdict"]
    assert box.calls == []


# --- restart and recover ----------------------------------------------------

@pytest.mark.parametrize("verb", ["restart", "recover"])
def test_start_grace_refuses_a_restart(box, verb):
    ages = {"sonarr": 599.0, "qbittorrent": 179.0}
    box.monkeypatch.setattr(lifecycle, "start_age_s", lambda app: ages[app.name])
    for app in ages:
        ans = ft.run([verb, app])
        assert ans["refused"] and "start grace" in ans["verdict"]
    assert box.calls == []
    ages.update(sonarr=601.0, qbittorrent=181.0)       # qBittorrent's grace is 180 s
    for app in ages:
        assert ft.run([verb, app])["ok"]
    assert len(box.calls) == 2


def test_plex_has_a_start_grace_after_its_own_restart(box):
    # Plex is a provider container: systemd cannot tell its age, the record can.
    assert ft.run(["restart", "plex"])["ok"]
    for verb in ("restart", "recover"):
        assert "start grace" in ft.run([verb, "plex"])["verdict"]
    assert box.calls == [["dispatch", "app.restart", "plex"]]
    later = time.time() + 601
    box.monkeypatch.setattr(ft.time, "time", lambda: later)
    assert ft.run(["restart", "plex"])["ok"]


def test_restart_and_recover_do_it(box):
    assert ft.run(["restart", "seerr"])["ok"]
    ans = ft.run(["recover", "seerr"])
    assert ans["ok"] and "recovered" in ans["verdict"]
    assert box.calls == [["dispatch", "app.restart", "seerr"], ["recovery.run", "seerr"]]


@pytest.mark.parametrize("event,ok", [
    ("recovered", True), ("healthy_locally_kuma_down", True),
    ("failed", False), ("crash_looping", False),
    ("duplicate_recovery_dropped", False), ("unknown_app", False)])
def test_recover_tells_the_real_result(box, event, ok):
    box.monkeypatch.setattr(recovery, "run", lambda name, *, manifest=None: {
        "app": name, "event": event, "attempts": 3, "final_health": "x", "kuma_status": "y"})
    ans = ft.run(["recover", "seerr"])
    assert ans["ok"] is ok and event in ans["verdict"]


def test_recover_never_installs_the_previous_release(box, tmp_path):
    """The real recovery.run(), with a previous release on record: self-heal
    would roll back here, Claude's recover ends in "failed"."""
    m = box.monkeypatch
    rollback = recovery._attempt_auto_downgrade
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"apps": {"seerr": {"previous_version": "1.0.0"}}}), encoding="utf-8")
    m.setattr(recovery, "_STATE_PATH", state)
    m.setattr(recovery, "run", REAL_RECOVERY_RUN)
    m.setattr(recovery.time, "sleep", lambda s: None)
    m.setattr(recovery.notify, "notify", lambda *a, **k: None)
    m.setattr(recovery.health, "probe", lambda app, **k: SimpleNamespace(ok=False, reason="down", latency_ms=1))
    m.setattr(recovery.lifecycle, "restart", lambda app, **k: SimpleNamespace(
        ok=True, reason="", stdout="", stderr=""))
    downgrades = []
    m.setattr(recovery.lifecycle, "downgrade", lambda app, version: downgrades.append(version)
              or SimpleNamespace(ok=True, reason=""))
    ans = ft.run(["recover", "seerr"])
    assert not ans["ok"] and "failed" in ans["verdict"] and downgrades == []
    assert recovery._attempt_auto_downgrade is rollback, "self-heal keeps its rollback"
    recovery.run("seerr", manifest=ft._dispatch()._load_manifest())
    assert downgrades == ["1.0.0"], "the test must reach the rollback without the guard"


@pytest.mark.parametrize("app", [
    "nope", "python-plexapi",
    # Restarting one of these runs it: a mail to members, or new *arr settings.
    "qflix-newsletter", "buildarr", "recyclarr", "kometa"])
def test_only_running_services_are_restarted(box, app):
    assert ft.run(["restart", app])["refused"]
    assert ft.run(["recover", app])["refused"]
    assert box.calls == []


def test_the_rules_of_self_heal_apply(box):
    m = box.monkeypatch
    with m.context() as c:
        c.setattr(suppression, "recovery_suppressed", lambda app: True)
        assert ft.run(["restart", "sonarr"])["refused"]
    with m.context() as c:
        c.setattr(suppression, "in_pause_window", lambda app: True)
        assert ft.run(["restart", "sonarr"])["refused"]
    with m.context() as c:
        c.setattr(runtime_parity, "check", lambda app, **kw: ["dormant container woken"])
        ans = ft.run(["recover", "sonarr"])
        assert ans["refused"] and "operator needed" in ans["verdict"]
    with m.context() as c:
        man = ft._dispatch()._load_manifest()
        man.app("sonarr").parked = True
        c.setattr(ft._dispatch(), "_load_manifest", lambda: man)
        assert ft.run(["restart", "sonarr"])["refused"]
    assert box.calls == []


# --- canaries ---------------------------------------------------------------

def test_canaries_are_the_paging_ones_without_the_read_only_ones():
    man = ft._dispatch()._load_manifest()
    doc = yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))
    paging = set(doc["paging"]) - set(READ_ONLY)
    assert set(ft.CANARIES) == {c.name for c in man.canaries() if c.kuma_monitor in paging}


def test_no_allowed_canary_deletes_media_or_writes_configuration():
    man = ft._dispatch()._load_manifest()
    for name in ft.CANARIES:
        code = "\n".join(
            line for line in (REPO / man.canary(name).script).read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#"))
        for word in ("reaper", "--execute", "utc-pin", "daemon-reload"):
            assert word not in code, (name, word)
    # The one that starts the reaper must never be reachable.
    assert "reaper" in (REPO / "scripts/canaries/quota.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", ["quota", "rea-liveness", "timer-liveness", "nope"])
def test_other_canaries_are_refused(box, name):
    assert ft.run(["canary", name])["refused"]
    assert box.calls == []


@pytest.mark.parametrize("rc,ok,word", [(0, True, "passed"), (2, False, "FAILED"),
                                        (1, False, "could not run")])
def test_canary_run(box, rc, ok, word):
    box.result = (rc, "", "canary 'movie' FAILED: x")
    ans = ft.run(["canary", "movie"])
    assert ans["ok"] is ok and word in ans["verdict"]
    cmd = acted(box)[0]
    assert cmd[0] == sys.executable and cmd[1].endswith("manitoba-maint")
    assert cmd[2:] == ["canary", "push", "movie"]


def test_a_canary_that_runs_already_or_is_muted_is_refused(box):
    box.show = (0, "Id=manitoba-maint-canary-movie.service\nActiveState=activating\n", "")
    assert "already running" in ft.run(["canary", "movie"])["verdict"]
    box.monkeypatch.setattr(suppression, "push_suppressed",
                            lambda n: "planned" if n == "canary-anime" else None)
    assert "muted" in ft.run(["canary", "anime"])["verdict"]
    assert acted(box) == []


def test_the_canary_that_can_restart_the_dashboard_honours_its_start_grace(box):
    box.monkeypatch.setattr(lifecycle, "start_age_s", lambda app: 30.0)
    assert "start grace" in ft.run(["canary", "dash-asset-integrity"])["verdict"]
    assert acted(box) == []
    assert ft.run(["canary", "mobile-ux"])["ok"]


# --- Kuma, pusher, search, unstick ------------------------------------------

def test_restart_kuma(box):
    assert ft.run(["restart-kuma"])["ok"]
    assert box.calls == [["app-uptimekuma", "restart"]]
    assert "start grace" in ft.run(["restart-kuma"])["verdict"]
    assert len(box.calls) == 1


def test_restart_kuma_without_a_command_for_this_host(box):
    box.monkeypatch.setattr(ft, "_kuma_restart_argv", lambda: None)
    assert "operator needed" in ft.run(["restart-kuma"])["verdict"]
    assert box.calls == []


def test_restart_pusher(box):
    assert ft.run(["restart-pusher"])["ok"]
    unit = "manitoba-maint-pusher.service"
    assert box.calls == [["systemctl", "--user", "reset-failed", unit],
                         ["systemctl", "--user", "restart", unit]]
    box.result = (1, "", "boom")
    assert not ft.run(["restart-pusher"])["ok"]


def test_search(box):
    assert ft.run(["search", "radarr2"])["ok"]
    assert box.calls == [["dispatch", "arr.search_wanted", "radarr2"]]
    assert ft.run(["search", "plex"])["refused"]


def test_only_a_stuck_download_is_removed(box):
    box.queue = QUEUE
    assert "not stuck" in ft.run(["unstick", "sonarr", "8"])["verdict"]
    assert "not stuck" in ft.run(["unstick", "sonarr", "10"])["verdict"]
    assert "no download" in ft.run(["unstick", "sonarr", "99"])["verdict"]
    assert ft.run(["unstick", "plex", "7"])["refused"]
    assert box.calls == []
    assert ft.run(["unstick", "sonarr", "7"])["ok"]
    assert box.calls == [["dispatch", "unstick", "sonarr", "7"]]


def test_an_unreadable_queue_removes_nothing(box):
    def broken(slug):
        raise RuntimeError("sonarr queue could not be read (HTTP 0)")
    box.monkeypatch.setattr(ft, "_queue_items", broken)
    assert not ft.run(["unstick", "sonarr", "7"])["ok"]
    assert box.calls == []


def test_queue_pages_are_all_read(monkeypatch):
    ft._dispatch()
    from lib import arr_client
    asked = []

    def get(self, path, *, query="", timeout=None):
        asked.append((path, query))
        page = len(asked)
        return 200, {"totalRecords": 3, "records": [{"id": page * 10 + i} for i in range(2)][:3 - (page - 1) * 2]}
    monkeypatch.setattr(arr_client.ArrClient, "get", get)
    assert [q["id"] for q in ft._queue_items("sonarr")] == [10, 11, 20]
    assert len(asked) == 2 and asked[0][0] == "/queue"
    monkeypatch.setattr(arr_client.ArrClient, "get", lambda self, p, **kw: (0, {"error": "x"}))
    with pytest.raises(RuntimeError):
        ft._queue_items("sonarr")


# --- nothing secret comes out -----------------------------------------------

# Not a secret: a placeholder that stands where a secret would be.
FAKE = "example" * 3

MASKED = [
    "GET /api/v3/queue?apikey=%s&page=1",
    "X-Api-Key: %s",
    "X-Plex-Token=%s",
    '{"sonarr_api_key": "%s"}',
    "Authorization: Bearer %s",
    "password = %s",
    "Cookie: SID=%s",
    "http://127.0.0.1:42005/api/push/%s?status=up",
    "https://discord.com/api/webhooks/123/%s",
    "postgres://dbuser:%s@127.0.0.1/x",
    "https://tracker.example/announce?passkey=%s",
    "key sk-ant-%s",
    "request by %s@example.com",
    '{"body": "{\\"apiKey\\":\\"%s\\"}"}',
    "login?user=x&pwd=%s",
    "pass=%s",
]
SECRETS = [(line % FAKE, FAKE) for line in MASKED] + [
    ("peer 8.8.8.8 refused", "8.8.8.8"),
    ("Connection from 8.8.8.8.", "8.8.8.8"),
    ("Remote:2606:4700:4700::1111 refused", "2606:4700"),
    ("[2606:4700:4700::1111]:32400", "2606:4700"),
    ("peer 2606:4700:4700::1111: refused", "2606:4700"),
    ("header " + "ab" * 16, "ab" * 16),
    # The cut of a long line must not leave half an address behind.
    ("x " * 993 + "some.one.long@example.com", "some.one"),
]


@pytest.mark.parametrize("line,secret", SECRETS)
def test_secrets_and_addresses_are_masked(box, line, secret):
    box.monkeypatch.setattr(ft._dispatch(), "dispatch", lambda argv: {
        "ok": True, "verdict": line, "lines": [line], "doc": {"red": [{"msg": line}]}})
    ans = ft.run(["status"])
    assert secret not in json.dumps(ans)
    assert secret not in json.dumps(records())


def test_masking_keeps_what_is_needed_to_diagnose():
    for text in ("connect to 127.0.0.1:42005 refused", "Sonarr 4.0.9.2244 started",
                 "3 tokens: ok", "10.0.0.5 timed out", "2026-12-30 20:26:15 bypass on",
                 "loopback ::1 and fd00::5 and fe80::1", "commit " + "ab" * 20):
        assert ft.redact(text) == text


def test_text_printed_by_a_library_is_masked_too(box, capsys):
    def noisy(name, *, manifest=None):
        print("apikey=" + FAKE)
        sys.stderr.write("token=" + FAKE + "\n")
        raise RuntimeError("password=" + FAKE)
    box.monkeypatch.setattr(recovery, "run", noisy)
    assert ft.main(["recover", "seerr"]) == 0
    out = capsys.readouterr()
    assert FAKE not in out.out + out.err
    ans = json.loads(out.out)
    assert not ans["ok"] and "RuntimeError" in ans["verdict"]
    assert "apikey=<redacted>" in ans["lines"], "but the text itself helps to diagnose"


def test_long_lines_are_cut(box):
    box.monkeypatch.setattr(ft._dispatch(), "dispatch", lambda argv: {
        "ok": True, "verdict": "x", "lines": ["y" * 100000] * 3})
    assert len(json.dumps(ft.run(["logs", "sonarr"]))) < 3000


# --- the record -------------------------------------------------------------

def test_every_action_is_recorded(box):
    ft.run(["status"])
    ft.run(["restart", "sonarr"])
    ft.run(["logs", "plex"])
    ft.run(["rm", "-rf;id"])
    got = [(r["action"], r["args"], r["phase"]) for r in records()]
    assert got == [("status", [], "done"),
                   ("restart", ["sonarr"], "start"), ("restart", ["sonarr"], "done"),
                   ("logs", ["plex"], "refused"),
                   ("unknown", ["-rf?id"], "refused")]
    for r in records():
        assert r["job"] == "job-1" and r["monitors"] == ["Seerr"] and r["ts"].endswith("Z")
    assert records()[2]["ok"] is True and records()[2]["verdict"] == "done"


def test_an_action_is_recorded_before_it_is_done(box):
    seen = []
    box.monkeypatch.setattr(ft._dispatch(), "dispatch", lambda argv: (
        seen.extend(r["phase"] for r in records()),
        {"ok": True, "verdict": "x", "lines": []})[1])
    ft.run(["restart", "sonarr"])
    assert seen == ["start"]


def test_what_cannot_be_recorded_is_not_done(box):
    (Path(os.environ["MANITOBA_STATE_DIR"]) / "page-fixer" / "actions.jsonl").mkdir(parents=True)
    ans = ft.run(["restart", "sonarr"])
    assert ans["refused"] and "recorded" in ans["verdict"]
    assert box.calls == []
    ans = ft.run(["status"])                 # reading still helps, for example on a full disk
    assert ans["ok"] and ans["recorded"] is False


@pytest.mark.skipif(os.name != "posix", reason="needs fcntl")
def test_two_repairs_never_run_at_once(box):
    def nested(argv):
        assert "still running" in ft.run(["restart", "radarr"])["verdict"]
        return {"ok": True, "verdict": "x", "lines": []}
    box.monkeypatch.setattr(ft._dispatch(), "dispatch", nested)
    assert ft.run(["restart", "sonarr"])["ok"]


# --- the program itself -----------------------------------------------------

def test_it_runs_as_a_program(tmp_path):
    env = dict(os.environ, MANITOBA_STATE_DIR=str(tmp_path / "s"), MANITOBA_MANIFEST=str(MANIFEST))
    env.pop(ft.MONITORS_ENV, None)
    for argv, refused in ((["help"], False), (["restart", "sonarr"], True)):
        proc = subprocess.run([sys.executable, str(SCRIPT)] + argv, env=env, cwd=str(tmp_path),
                              capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        assert json.loads(proc.stdout)["refused"] is refused
        assert proc.stderr == ""
    assert SCRIPT.read_text(encoding="utf-8").startswith("#!/usr/bin/env python3\n")
