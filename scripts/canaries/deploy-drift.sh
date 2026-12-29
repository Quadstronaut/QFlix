#!/usr/bin/env bash
# deploy-drift canary: assert that what is RUNNING on the box is what is in git.
#
# WHY THIS EXISTS
# The source audit reads ~/.opt/qflix-src (a git checkout). The box RUNS
# ~/scripts. Nothing compared them, so every "0 findings" was a statement about
# source code that may or may not resemble the code actually executing. Council
# entries 12 and 15 named this; the measurement on 2026-07-31 found it real:
#
#   8 deployed files stale, the oldest by ~3 months, all with git ahead.
#
# The one that mattered: post-import/prune-text-libraries.sh runs DAILY at 04:00
# from crontab, and the deployed copy predated the fix that logs Notifiarr
# delivery failures. On the box it still had `|| true`, so a Notifiarr outage on
# prune day silently dropped the digest with no operator signal. The fix had been
# in git for weeks. That is the exact failure class this canary is here to make
# impossible to sit on: not a crash, not a red monitor, just a repo that
# describes something other than reality.
#
# WHAT IT ASSERTS
#   every file under ~/scripts matching *.py / *.sh
#     -> byte-identical to the same path under scripts/ at origin/master
#
# Direction matters. Files in git but NOT deployed are fine (not everything is
# deployed). Files DEPLOYED but not in git are the interesting direction: either
# a decommission that never finished, or code running with no source of truth.
#
# WORKSTATION-RUN CONFIGURE SCRIPTS (QFLX-52)
# Most of scripts/configure/ runs FROM THE WORKSTATION. Hand copies of three of
# them sat in ~/scripts/configure and went red here on every repo edit -- drift
# no installer could ever clear. So ~/scripts/configure/<name> is compared only
# when an installer at REF ships it (copies a file TO that path; the rule lives
# in deploy_parity.shipped_configure, derived from the installers, not a hand
# list). A configure file that is deployed but NOT shipped is the same
# interesting direction as an orphan: it has a source in git but no deploy path,
# so it is reported (deploy-unshipped), never silently excluded. Fix: rm it from
# the box, or make an installer ship it if the box really runs it.
#
# GENERATED FILES
# Some deployed scripts are legitimately produced ON the box by an installer
# heredoc rather than copied from git. Those get declared in is_generated below.
# The list is deliberately explicit: an exemption is how a real drift hides, so
# each entry must name its generator. As of 2026-08-16 the list is EMPTY -- its
# only member was a rescan helper generated for the books stack, and both it and
# its generator were deleted when that stack was decommissioned. An exemption
# outliving the file it excused is itself a hiding place, so it went too.
#
# THE FAQ DOCUMENT (QFLX-138)
# ~/www/qflix-faq/index.html is outside ~/scripts, so it sat stale for months
# unseen. It is compared to scripts/data/qflix-faq.html at REF after the same
# host substitution scripts/configure/60-www-images.sh applies.
#
# Stage labels (stderr -> Kuma msg=):
#   src-missing        the source checkout is absent or not a git repo
#   fetch-failed       could not reach origin; comparison would be against a
#                      possibly-stale ref, so it is reported, never silently passed
#   deploy-drift       >=1 deployed file differs from origin/master
#   deploy-orphan      >=1 deployed file has no counterpart in git
#   deploy-unshipped   >=1 deployed configure/ script no installer ships
#                      (a hand copy; the workstation runs it, not the box)
#   deploy-faq-drift   the served FAQ is missing or differs from origin/master
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
# shellcheck source=/dev/null
source "$ROOT/scripts/lib/ssh.sh"

RES=$(sshm '
set -uo pipefail
SRC=${QFLIX_SRC_DIR:-$HOME/.opt/qflix-src}
DEPLOYED=${QFLIX_DEPLOYED_DIR:-$HOME/scripts}
REF=${QFLIX_DRIFT_REF:-origin/master}

# Deployed files that are GENERATED on the box, each with the generator that
# writes it. Not a convenience list -- anything added here stops being checked.
is_generated() {
  case "$1" in
    # (empty -- see GENERATED FILES above; add entries as "path) return 0 ;;  # generator")
    *) return 1 ;;
  esac
}

[ -d "$SRC/.git" ] || { printf "STAGE=src-missing msg=no-git-checkout-at-%s\n" "$SRC" >&2; exit 1; }

# Refresh the ref we compare against. A stale ref makes every comparison look
# clean, which is the failure this canary exists to prevent -- so a fetch failure
# is REPORTED, not swallowed.
if ! git -C "$SRC" fetch -q origin 2>/dev/null; then
  printf "STAGE=fetch-failed msg=cannot-reach-origin-comparison-would-be-stale\n" >&2
  exit 1
fi

# configure/ basenames some installer at REF ships (QFLX-52). Streamed from the
# object store like the parity leg below, so the rule of the commit under test
# runs. Empty or failed = could not decide, reported; an empty set read as
# "ship nothing" would red every configure script for the wrong reason.
SHIPPED=$(git -C "$SRC" show "$REF:scripts/maint/lib/deploy_parity.py" 2>/dev/null \
  | python3 - --src "$SRC" --ref "$REF" --shipped-configure 2>/dev/null)
if [ -z "$SHIPPED" ]; then
  printf "STAGE=deploy-parity-error msg=cannot-derive-shipped-configure-scripts-from-%s\n" "$REF" >&2
  exit 1
fi

drift=0; orphan=0; match=0; skipped=0; modedrift=0; unshipped=0
drift_list=""; orphan_list=""; modedrift_list=""; unshipped_list=""

while IFS= read -r f; do
  rel="${f#$DEPLOYED/}"
  case "$rel" in
    *.venv/*|*site-packages/*|*node_modules/*|*__pycache__/*) continue ;;
  esac
  if is_generated "$rel"; then skipped=$((skipped+1)); continue; fi
  case "$rel" in
    configure/*)
      # Exact-line match on the basename: grep -x so 80-x.sh never matches
      # 180-x.sh, -F so dots are literal.
      if ! printf "%s\n" "$SHIPPED" | grep -qxF -- "${rel#configure/}"; then
        unshipped=$((unshipped+1)); unshipped_list="$unshipped_list $rel"
        continue
      fi ;;
  esac

  if git -C "$SRC" cat-file -e "$REF:scripts/$rel" 2>/dev/null; then
    a=$(md5sum < "$f" | cut -d" " -f1)
    # NB: piped, never $(git show ...) -- command substitution strips the
    # trailing newline and made all 100 files look like drift on first run.
    b=$(git -C "$SRC" show "$REF:scripts/$rel" | md5sum | cut -d" " -f1)
    if [ "$a" = "$b" ]; then
      match=$((match+1))
    else
      drift=$((drift+1)); drift_list="$drift_list $rel"
    fi
    # THE EXEC BIT IS PART OF THE DEPLOYMENT (added 2026-08-09).
    # A deploy rsynced -a from a checkout whose index carried 100644 and
    # silently stripped +x from 230 deployed scripts. Content still matched,
    # so this canary vouched for a tree where systemd got 203/EXEC on every
    # ExecStart and the per-minute stream-cap cron ran nothing for ~9 hours.
    # Content equality is not deployment equality; git is authoritative for
    # the bit, and a 100755 file that is not executable on disk is drift.
    gmode=$(git -C "$SRC" ls-tree "$REF" -- "scripts/$rel" 2>/dev/null | cut -d" " -f1)
    if [ "$gmode" = "100755" ] && [ ! -x "$f" ]; then
      modedrift=$((modedrift+1)); modedrift_list="$modedrift_list $rel"
    fi
  else
    orphan=$((orphan+1)); orphan_list="$orphan_list $rel"
  fi
done < <(find "$DEPLOYED" -type f \( -name "*.py" -o -name "*.sh" \))

REFSHA=$(git -C "$SRC" rev-parse --short "$REF" 2>/dev/null || echo "?")

if [ "$drift" -gt 0 ]; then
  printf "STAGE=deploy-drift msg=%d-of-%d-deployed-files-differ-from-%s(%s) files=%s\n" \
    "$drift" "$((drift+match))" "$REF" "$REFSHA" "$(echo $drift_list | cut -c1-160)" >&2
  exit 1
fi
if [ "$modedrift" -gt 0 ]; then
  printf "STAGE=deploy-mode-drift msg=%d-deployed-files-lost-the-exec-bit-git-says-755 files=%s\n" \
    "$modedrift" "$(echo $modedrift_list | cut -c1-160)" >&2
  exit 1
fi
if [ "$orphan" -gt 0 ]; then
  printf "STAGE=deploy-orphan msg=%d-deployed-files-absent-from-git files=%s\n" \
    "$orphan" "$(echo $orphan_list | cut -c1-160)" >&2
  exit 1
fi
if [ "$unshipped" -gt 0 ]; then
  printf "STAGE=deploy-unshipped msg=%d-deployed-configure-scripts-no-installer-ships-rm-or-ship files=%s\n" \
    "$unshipped" "$(echo $unshipped_list | cut -c1-160)" >&2
  exit 1
fi

# QFLX-138: the served FAQ, after the host substitution of phase 60-www-images.
if git -C "$SRC" cat-file -e "$REF:scripts/data/qflix-faq.html" 2>/dev/null; then
  FAQ=${QFLIX_FAQ_DEPLOYED:-$HOME/www/qflix-faq/index.html}
  FAQ_HOST=$(cat "$HOME/secrets/seedbox.host" 2>/dev/null || echo "quadstronaut.seedbox.example.com")
  a=$(md5sum < "$FAQ" 2>/dev/null | cut -d" " -f1)
  b=$(git -C "$SRC" show "$REF:scripts/data/qflix-faq.html" \
    | sed "s/quadstronaut\.seedbox\.example\.com/$FAQ_HOST/g" | md5sum | cut -d" " -f1)
  if [ "$a" != "$b" ]; then
    printf "STAGE=deploy-faq-drift msg=served-faq-differs-from-%s(%s)-run-configure-60-www-images file=%s\n" \
      "$REF" "$REFSHA" "$FAQ" >&2
    exit 1
  fi
fi

# QFLX-20 (spec 5.8, review O-6): the loops above only see *.py / *.sh under
# ~/scripts. The deployed manifest + jobs ledger (~/.opt/maint), ~/bin/appctl
# and the user units are outside that scope, so a UCC->native flip that was
# never deployed read green. deploy_parity.py compares them to the same ref. It
# is streamed from the git object store so the logic of the commit under test
# always runs and the check needs no separate deploy step.
PARITY_ERR=$(git -C "$SRC" show "$REF:scripts/maint/lib/deploy_parity.py" 2>/dev/null \
  | python3 - --src "$SRC" --ref "$REF" 2>&1 >/dev/null)
PRC=$?
if [ "$PRC" -ne 0 ]; then
  printf "%s\n" "$(printf "%s" "$PARITY_ERR" | grep -m1 "STAGE=" || echo "STAGE=deploy-parity-error msg=no-output")" >&2
  exit 1
fi

printf "PASS: deploy-drift - %d deployed files match %s (%s); %d generated skipped; manifest+appctl+units+faq match\n" \
  "$match" "$REF" "$REFSHA" "$skipped"
') || RC=$?
RC=${RC:-0}
echo "$RES"
exit $RC
