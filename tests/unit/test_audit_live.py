"""Pure-logic tests for the LIVE half (scripts/maint/qflix-audit-live.py).

The live audit cannot be exercised offline — that is the definition of classes
L-01..L-06 and the whole reason they are registered as residual. What CAN be
tested offline is its DECISION LOGIC, and that is where the interesting bugs are:
"is this snapshot stale?", "is this token missing?", "is this mode too open?".

No network, no SSH, no secrets, no live box (AC-14).
"""
from __future__ import annotations

import datetime as _dt
import importlib.util
from pathlib import Path

import subprocess

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "maint" / "qflix-audit-live.py"


@pytest.fixture(scope="module")
def live():
    spec = importlib.util.spec_from_file_location("qflix_audit_live", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_diff_unit_sets_names_both_directions(live):
    d = live.diff_unit_sets({"a.timer", "b.service"}, {"b.service", "c.timer"})
    assert d["deployed_only"] == ["c.timer"]
    assert d["repo_only"] == ["a.timer"]
    assert d["both"] == ["b.service"]


def test_secret_mode_classification(live):
    assert live.classify_secret_mode(0o600) == "ok"
    assert live.classify_secret_mode(0o400) == "ok"
    assert live.classify_secret_mode(0o644) == "too-permissive"
    assert live.classify_secret_mode(0o660) == "too-permissive"


def test_missing_push_tokens_treats_empty_string_as_missing(live):
    """The born-mute class in one assertion: an empty token is exactly how the
    reaper's forever-red and 32 mute monitors happened."""
    expected = ["QFlix Reaper", "QFlix Audit Live", "Canary Quota"]
    tokens = {"QFlix Reaper": "abc", "QFlix Audit Live": "   ", "Canary Quota": None}
    assert live.missing_push_tokens(expected, tokens) == [
        "Canary Quota", "QFlix Audit Live"]


QUOTA_OUT = ("Disk quotas for user q (uid 1):\n"
             "     Filesystem  blocks   quota   limit   grace   files   quota   limit   grace\n"
             "      /dev/sdaa1 {used}  1000000 1000000            10       0       0\n")


def test_parse_quota_pct(live):
    assert live.parse_quota_pct(QUOTA_OUT.format(used="900000")) == 90
    assert live.parse_quota_pct(QUOTA_OUT.format(used="950000*")) == 95
    assert live.parse_quota_pct("nonsense") is None
    assert live.parse_quota_pct(QUOTA_OUT.format(used="garbage")) is None


DF_OUT = {"target": "Mounted on\n/mnt/x\n", "source": "Filesystem\n/dev/sdaa1\n"}


def _df_or(cmd, quota_out):
    out = DF_OUT[cmd[1].split("=")[1]] if cmd[:1] == ["df"] else quota_out
    return subprocess.CompletedProcess(cmd, 0, out, "")


def test_l06_reads_quota_not_df(live, monkeypatch):
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        return _df_or(cmd, QUOTA_OUT.format(used="950000"))
    monkeypatch.setattr(live.subprocess, "run", fake_run)
    result = live.collect(["QFlix Reaper"])
    assert ["quota", "-w", "-p", "-f", "/mnt/x"] in seen
    assert {"class_id": "L-06", "instance_id": "home-quota",
            "detail": "quota-95pct"} in result["findings"]


def test_l06_survives_a_neighbour_disk_error(live, monkeypatch):
    """QFLX-132: an I/O error from a neighbour's disk and no line for our
    device must read as unavailable, never as another device's percentage."""
    bad = ("quota: Cannot get quota: Input/output error\n"
           "      /dev/sdzz9 999 1000 1000 0 1 0 0\n")
    monkeypatch.setattr(live.subprocess, "run",
                        lambda cmd, **kw: _df_or(cmd, bad))
    assert live._home_quota_pct() is None


def test_snapshot_staleness_uses_record_time_not_file_mtime(live):
    """C-04 applied to the auditor's own artefact. A rewritten-in-place file
    looks fresh to stat(2) while carrying week-old content."""
    now = _dt.datetime(2026, 7, 29, 12, 0, tzinfo=_dt.timezone.utc)
    fresh = {"recorded_at": "2026-07-29T11:30:00Z"}
    stale = {"recorded_at": "2026-07-27T11:30:00Z"}
    assert live.snapshot_is_stale(fresh, now, max_age_min=120) is False
    assert live.snapshot_is_stale(stale, now, max_age_min=120) is True


def test_missing_or_unparsable_record_time_counts_as_stale(live):
    now = _dt.datetime(2026, 7, 29, 12, 0, tzinfo=_dt.timezone.utc)
    assert live.snapshot_is_stale({}, now, 120) is True
    assert live.snapshot_is_stale({"recorded_at": "yesterday"}, now, 120) is True
    assert live.snapshot_is_stale(None, now, 120) is True


def test_collect_degrades_to_unavailable_not_to_clean(live, monkeypatch, tmp_path):
    """"I could not look" must never be reported as "I looked and it is fine" —
    the exact class the whole regime exists to remove."""
    monkeypatch.setattr(live, "REPO_UNITS", tmp_path / "nope")
    monkeypatch.setattr(live, "DEPLOYED_UNITS", tmp_path / "also-nope")
    monkeypatch.setattr(live, "SECRETS_DIR", tmp_path / "no-secrets")
    monkeypatch.setattr(live, "PUSH_TOKENS", tmp_path / "no-tokens.json")
    monkeypatch.setattr(live, "KUMA_DB", tmp_path / "no-kuma.db")
    # QFLX-67: hermetic - no quota binary here means L-06 unavailable, never
    # a reading of whatever disk the test happens to run on.
    real_run = live.subprocess.run

    def no_quota(cmd, *a, **kw):
        if cmd[:1] == ["quota"]:
            raise FileNotFoundError("quota")
        return real_run(cmd, *a, **kw)
    monkeypatch.setattr(live.subprocess, "run", no_quota)
    result = live.collect(["QFlix Reaper"])
    assert result["coverage"]["L-06"] == "unavailable"
    for cid in ("L-01", "L-02", "L-03", "L-04", "L-05"):
        assert result["coverage"][cid] == "unavailable"
    assert result["findings"] == []


def test_monitor_name_matches_the_self_push_registration(live):
    from lib.kuma import STANDALONE_SELF_PUSH_MONITORS
    assert live.MONITOR_NAME in STANDALONE_SELF_PUSH_MONITORS


# ---------------------------------------------------------------------------
# L-07 — stale-green push monitors (2026-08-18 storm audit)
# ---------------------------------------------------------------------------
# Kuma's push-timeout timers reset when Kuma restarts, so a push monitor whose
# beat was already overdue at restart re-greens before it ever pages. The host
# reboot proved it: reaper + torrent-janitor + audit-regime all lost their
# daily runs and sat GREEN on 36-38h-old beats. These pin the decision logic.

def _now():
    return _dt.datetime(2026, 8, 18, 19, 0, tzinfo=_dt.timezone.utc)


def test_stale_green_pusher_is_flagged(live):
    # The live shape: 25h window (90000s), beat 37.6h ago, still status=1.
    rows = [("QFlix Reaper", 90000, "2026-08-17 05:18:09.455", 1)]
    out = live.stale_green_pushers(rows, _now())
    assert len(out) == 1
    assert out[0]["class_id"] == "L-07"
    assert out[0]["instance_id"] == "QFlix Reaper"
    assert "stale-green" in out[0]["detail"]


def test_fresh_beat_within_window_is_clean(live):
    rows = [("QFlix Reaper", 90000, "2026-08-18 05:18:09.455", 1)]
    assert live.stale_green_pushers(rows, _now()) == []


def test_slack_absorbs_randomized_delay(live):
    # 26h-old beat on a 25h window is inside 1.25x slack — one slow run must
    # not page, or this becomes the flappy alert the storm channel already is.
    rows = [("QFlix Reaper", 90000, "2026-08-17 17:00:00.000", 1)]
    assert live.stale_green_pushers(rows, _now()) == []


def test_red_monitor_is_not_double_reported(live):
    # status=0 already pages through Kuma's own notification path; L-07 exists
    # for the SILENT case only.
    rows = [("QFlix Reaper", 90000, "2026-08-16 05:00:00.000", 0)]
    assert live.stale_green_pushers(rows, _now()) == []


def test_unparseable_beat_time_fails_open(live):
    rows = [("QFlix Reaper", 90000, "not-a-time", 1)]
    assert live.stale_green_pushers(rows, _now()) == []


def test_zero_interval_has_no_window(live):
    rows = [("weird", 0, "2026-08-01 00:00:00.000", 1)]
    assert live.stale_green_pushers(rows, _now()) == []


def test_text_typed_interval_fails_open_not_typeerror(live):
    # COUNCIL 2026-08-18: the first cut guarded only the timestamp parse, so a
    # TEXT interval raised TypeError at the compare and one malformed row
    # aborted the ENTIRE live audit - a detector for silence, silenced.
    rows = [("weird", "not-a-number", "2026-08-17 05:18:09.455", 1),
            ("QFlix Reaper", 90000, "2026-08-17 05:18:09.455", 1)]
    out = live.stale_green_pushers(rows, _now())
    assert [f["instance_id"] for f in out] == ["QFlix Reaper"], \
        "the bad row must be skipped and the good row still graded"


def test_numeric_string_interval_still_grades(live):
    rows = [("QFlix Reaper", "90000", "2026-08-17 05:18:09.455", 1)]
    assert len(live.stale_green_pushers(rows, _now())) == 1


def test_offset_aware_beat_is_converted_not_overwritten(live):
    # 19:00Z now; beat 18:30+02:00 = 16:30Z = 2.5h old on a 1h window -> stale.
    # replace(tzinfo=UTC) would have read it as 18:30Z (30 min old) -> clean.
    rows = [("offset", 3600, "2026-08-18T18:30:00+02:00", 1)]
    out = live.stale_green_pushers(rows, _now())
    assert len(out) == 1, "offset must be CONVERTED to UTC, not overwritten"


def test_malformed_row_shape_fails_open(live):
    rows = [("only-two-fields", 90000), None,
            ("QFlix Reaper", 90000, "2026-08-17 05:18:09.455", 1)]
    out = live.stale_green_pushers(rows, _now())
    assert [f["instance_id"] for f in out] == ["QFlix Reaper"]


def test_drift_page_renders_class_ids_not_question_marks(live):
    """COUNCIL 2026-08-18 (gen-opus-1 F-09): main() read f['class'] while every
    emitter writes 'class_id', so each live-drift page rendered '?'. Pin the
    source: the push block must read class_id and the stale key must be gone."""
    src = SCRIPT.read_text(encoding="utf-8")
    assert 'f.get("class_id", "?")' in src
    assert 'f.get("class", "?")' not in src
