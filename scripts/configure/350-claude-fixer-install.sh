#!/usr/bin/env bash
# Phase 350 - Claude Code for the page fixer (QFLX-139). Idempotent.
#
#   350-claude-fixer-install.sh               install the pinned binary, check the key
#   350-claude-fixer-install.sh --test-page   send one test page (run 240 first)
#
# The binary goes to ~/.apps/claude-code/claude on the box, a directory of its
# own, outside the tree the native auto-updater writes; every run of it also
# sets DISABLE_UPDATES=1. An upgrade is a change of the two pins in versions.env:
#   CLAUDE_CODE_VERSION  the release
#   CLAUDE_CODE_SHA256   platforms.linux-x64.checksum of
#       https://downloads.claude.ai/claude-code-releases/<version>/manifest.json
#     Check the signature manifest.json.sig first, with the key
#     https://downloads.claude.ai/keys/claude-code.asc, fingerprint
#     31DD DE24 DDFA B679 F42D 7BD2 BAA9 29FF 1A7E CACE (code.claude.com/docs/en/setup).
#
# The API key is the operator's to store. This script only looks at the file's
# size and mode; it never reads it.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$HERE/../.." && pwd)"
source "$HERE/../lib/ssh.sh"
source "$HERE/../lib/log.sh"

case "$#:${1:-}" in
  0:) ;;
  1:--test-page)
    # A paging monitor that is UP costs nothing: the fixer closes its job
    # without Claude. So this proves the page, the queue and the posts, not the key.
    sshm 'cd ~/scripts/maint && python3 -' <<'PY' || die "the test page failed"
import sys

sys.path.insert(0, ".")
from lib import fix_jobs, notify, paging

monitor = "Manitoba Pusher"
if not paging.should_page(monitor):
    sys.exit("%s is not in the paging set of the manifest" % monitor)
if not notify.notify("Test page of the page fixer. Nothing is wrong.", "warning", source=monitor):
    sys.exit("the test page was NOT sent, see ~/.opt/maint/notify-fail.log")
print("test page sent for monitor: " + monitor)
if fix_jobs.is_off():
    print("the off switch is SET: the page says that Claude was not called")
else:
    print("expect within 2 minutes: 'Claude: job received', then 'Claude: complete'")
PY
    exit 0
    ;;
  *) die "usage: $(basename "$0") [--test-page]" ;;
esac

pin() { sed -n "s/^$1=//p" "$REPO_ROOT/versions.env" | tail -1 | tr -d '[:space:]'; }
VERSION="$(pin CLAUDE_CODE_VERSION)"
SHA256="$(pin CLAUDE_CODE_SHA256)"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "CLAUDE_CODE_VERSION missing or malformed in versions.env"
[[ "$SHA256" =~ ^[0-9a-f]{64}$ ]] || die "CLAUDE_CODE_SHA256 missing or malformed in versions.env"

log_info "Phase 350: Claude Code $VERSION for the page fixer"

sshm "VERSION=$VERSION SHA256=$SHA256 bash -s" <<'REMOTE' || die "Claude Code $VERSION is not installed or does not start"
set -euo pipefail
dir="$HOME/.apps/claude-code"
bin="$dir/claude"
url="https://downloads.claude.ai/claude-code-releases/$VERSION/linux-x64/claude"
tmp=""
cfg=""
trap '[ -z "$tmp" ] || rm -f "$tmp"; [ -z "$cfg" ] || rm -rf "$cfg"' EXIT
pinned() { [ -f "$1" ] && sha256sum -c - >/dev/null 2>&1 <<<"$SHA256  $1"; }
mkdir -p "$dir"
if pinned "$bin"; then
  echo "binary already at the pin"
else
  tmp="$(mktemp "$dir/.download.XXXXXX")"
  curl -fsSL --retry 3 -o "$tmp" "$url"
  pinned "$tmp" || { echo "SHA-256 mismatch for $url: nothing installed" >&2; exit 1; }
  chmod 755 "$tmp"
  mv -f "$tmp" "$bin"
  tmp=""
fi
chmod 755 "$bin"
cfg="$(mktemp -d)"
got="$(CLAUDE_CONFIG_DIR="$cfg" DISABLE_UPDATES=1 "$bin" --version)"
case "$got" in
  "$VERSION "*) echo "installed: $got" ;;
  *) echo "$bin reports '$got', expected $VERSION" >&2; exit 1 ;;
esac
REMOTE

sshm 'bash -s' <<'KEYCHECK' || die "the API key is not ready; the fixer posts 'operator needed' until it is"
set -euo pipefail
key="$HOME/secrets/claude-fixer.key"
if [ ! -s "$key" ]; then
  echo "no API key: store it on the box as ~/secrets/claude-fixer.key, mode 600" >&2
  exit 1
fi
mode="$(stat -c %a "$key")"
if [ "$mode" != 600 ]; then
  echo "~/secrets/claude-fixer.key has mode $mode, want 600" >&2
  exit 1
fi
echo "API key file present, mode 600"
KEYCHECK

if sshm 'test -e ~/.opt/maint/page-fixer/off'; then
  log_warn "the off switch is SET: remove ~/.opt/maint/page-fixer/off on the box, then run --test-page"
fi
log_info "Phase 350 complete"
