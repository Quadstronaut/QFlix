"""QFLX-131: the quota canary must ask only for the filesystem that holds $HOME.

The box is a shared host. A bare `quota` walks every quota filesystem on it.
On 2026-11-24 and again on 2026-12-10 one of the OTHER disks answered the
kernel quota call with `Input/output error`; `quota` then printed only that
error and no device line, and the canary paged
`quota-parse-fail msg=no-dev-line-in-quota-output` while our own disk was
healthy at 22% of its limit.

These tests RUN quota.sh in on-host mode (QFLIX_HOST_ID_FILE marker, so sshm
runs the body locally) against a fake `quota` and a fake `df` on PATH, the same
harness idea as test_canary_movie_stage.py. The fake `quota` behaves like the
real one did on the bad day: without `-f` it fails with the I/O error and
prints no device line; with `-f <our mount>` it answers for that filesystem.
A text-only assertion on the script would not prove the canary still parses.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

# Our filesystem and a neighbour's. Neither is a real device name from the box.
HOME_DEV = "/dev/sdzz1"
HOME_FS = "/homeNN"

# args: every word is checked, so the test also pins `-f <mount>` to the mount
# that df named. blocks/quota/limit are 1 KiB units, as in real `quota -p`.
FAKE_QUOTA = r'''#!/usr/bin/env bash
fs=""; prev=""
for a in "$@"; do
  [ "$prev" = "-f" ] && fs="$a"
  prev="$a"
done
printf '%s\n' "$*" >> "$FAKE_DIR/quota.calls"
if [ -z "$fs" ]; then
  # The bad day: a neighbour's disk fails and NOTHING is printed for ours.
  echo "quota: Cannot get quota for user 1000 from kernel on /dev/sdyy1: Input/output error" >&2
  exit 1
fi
if [ "$fs" != "@FS@" ]; then
  echo "quota: Mountpoint (or device) $fs not found or has no quota enabled." >&2
  exit 1
fi
used=$(cat "$FAKE_DIR/used")
echo "Disk quotas for user tester (uid 1000): "
echo "     Filesystem  blocks   quota   limit   grace   files   quota   limit   grace"
# A second line for another device proves the canary keeps only its own.
[ -f "$FAKE_DIR/extra_line" ] && echo "     /dev/sdyy1 1  100 100       0  1       0       0       0"
echo "     @DEV@ ${used}  1000000 1000000       0  325585       0       0       0"
'''

FAKE_DF = r'''#!/usr/bin/env bash
# Only the two shapes the canary uses: --output=target|source <path>.
case "$1" in
  --output=target) echo "Mounted on"; echo "@FS@" ;;
  --output=source) echo "Filesystem"; echo "@DEV@" ;;
  *) exit 2 ;;
esac
'''


def _posix(p) -> str:
    """Path for bash. Git Bash on Windows needs forward slashes; Linux is unchanged."""
    return str(p).replace("\\", "/")


def _run(tmp: Path, *, used: str, extra_line: bool = False, df_ok: bool = True):
    fake = tmp / "fake"
    fake.mkdir()
    (fake / "used").write_text(used)
    if extra_line:
        (fake / "extra_line").write_text("1")
    docs = {"quota": FAKE_QUOTA}
    if df_ok:
        docs["df"] = FAKE_DF
    else:
        docs["df"] = "#!/usr/bin/env bash\nexit 1\n"
    for name, body in docs.items():
        p = fake / name
        p.write_text(body.replace("@FS@", HOME_FS).replace("@DEV@", HOME_DEV), newline="\n")
        p.chmod(0o755)
    marker = tmp / "host.id"
    marker.write_text("test-slot\n")
    # ssh.sh resolves <root>/secrets with a `cd`; run from a copied tree that
    # has one, exactly as on the box (same reason as test_canary_movie_stage).
    root = tmp / "root"
    for rel in ("scripts/canaries/quota.sh", "scripts/lib/ssh.sh"):
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / rel, dst)
    (root / "secrets").mkdir()
    home = tmp / "home"
    home.mkdir()
    env = dict(os.environ, HOME=_posix(home), FAKE_DIR=_posix(fake),
               QFLIX_HOST_ID_FILE=_posix(marker),
               PATH=str(fake) + os.pathsep + os.environ.get("PATH", ""))
    res = subprocess.run(["bash", _posix(root / "scripts" / "canaries" / "quota.sh")],
                         env=env, capture_output=True, text=True, timeout=120)
    calls = (fake / "quota.calls").read_text() if (fake / "quota.calls").exists() else ""
    return res, calls


def test_a_failing_neighbour_disk_does_not_fail_the_canary(tmp_path):
    # 220000 of 1000000 KiB = 22.0%, the real figure on 2026-12-10.
    res, calls = _run(tmp_path, used="220000")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS: quota=22.0%" in res.stdout, res.stdout + res.stderr
    assert "quota-parse-fail" not in res.stdout + res.stderr


def test_every_quota_call_names_the_home_filesystem(tmp_path):
    _res, calls = _run(tmp_path, used="220000")
    lines = [ln for ln in calls.splitlines() if ln.strip()]
    assert lines, "the canary did not call quota at all"
    for ln in lines:
        assert f"-f {HOME_FS}" in ln, f"unfiltered quota call: {ln!r}"


def test_only_the_line_of_the_home_device_is_parsed(tmp_path):
    # The neighbour line says 1 of 100 KiB (1.0%); ours says 85.0%. A parser
    # that took the first /dev line, or both, would not report 85.0%.
    res, _calls = _run(tmp_path, used="850000", extra_line=True)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS-WARN: quota=85.0%" in res.stdout, res.stdout + res.stderr


def test_grace_marker_on_the_used_column_is_still_parsed(tmp_path):
    # `quota` appends '*' to blocks once the grace period has started.
    res, _calls = _run(tmp_path, used="810000*")
    assert res.returncode == 0, res.stdout + res.stderr
    assert "PASS-WARN: quota=81.0%" in res.stdout, res.stdout + res.stderr


def test_df_failure_is_a_named_parse_fail_not_a_silent_pass(tmp_path):
    res, calls = _run(tmp_path, used="220000", df_ok=False)
    assert res.returncode != 0
    assert "STAGE=quota-parse-fail msg=df-could-not-name-the-home-filesystem" in res.stderr, res.stderr
    assert calls == "", "quota must not be called when the home filesystem is unknown"
