#!/usr/bin/env bash
# Phase 19 — Listmonk 6.1.0 install. Idempotent.
#  - DB create on existing Postgres 17.9 (127.0.0.1:42009)
#  - binary into ~/.apps/listmonk/bin/
#  - config.toml with admin user/pass (secrets/listmonk.admin_password, else htpasswd.password)
#  - --install --idempotent --yes (schema bootstrap)
#  - user-systemd service + heartbeat cron
#  - nginx /listmonk/ fragment
#  - Root URL set via API (operator UI step eliminated)
#  - SMTP wired via API (Gmail App Password from secrets/listmonk.smtp_password)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../lib/ssh.sh"
source "$HERE/../lib/log.sh"
source "$HERE/../lib/secrets.sh"
source "$HERE/../lib/ports.sh"

LM_VER="6.1.0"
LM_URL="https://github.com/knadh/listmonk/releases/download/v${LM_VER}/listmonk_${LM_VER}_linux_amd64.tar.gz"
# Hard requirement — the sanitized placeholder must NEVER reach a live curl,
# nginx config, or Listmonk root_url. secret_read dies if absent.
PUBLIC_HOST="$(secret_read seedbox.host)"
ROOT_URL="https://${PUBLIC_HOST}/listmonk"
# from_email + hello_hostname are operator-specific; gate behind dedicated
# secrets rather than baking in a placeholder that would silently break
# deliverability if the operator forgot to override it.
FROM_EMAIL="$(secret_read listmonk.from_email)"
SMTP_USER="$(secret_read listmonk.smtp_user)"
SMTP_HELLO_HOST="${PUBLIC_HOST}"

# ── Step 1: claim port ──────────────────────────────────────────────────────
claim_port listmonk.port
PORT=$(secret_read listmonk.port)
log_info "listmonk port = $PORT"

# ── Step 2: admin user/pw (own file first, else the shared password) ────────
secret_exists listmonk.admin_user || secret_write listmonk.admin_user "quadstronaut"
[ -f secrets/listmonk.smtp_password ] || die "missing secrets/listmonk.smtp_password"
ADMIN_USER=$(secret_read listmonk.admin_user)
# The web server password changed on 2026-12-30, Listmonk's did not (QFLX-126).
# BEGIN password-choice
if [ -s secrets/listmonk.admin_password ]; then
  ADMIN_PASS=$(secret_read listmonk.admin_password)
else
  [ -f secrets/htpasswd.password ] || die "missing secrets/htpasswd.password"
  ADMIN_PASS=$(secret_read htpasswd.password)
fi
# END password-choice
SMTP_PASS=$(secret_read listmonk.smtp_password)

# ── Step 3: decode postgres password ────────────────────────────────────────
PG_PASS=$(sshm 'base64 -d ~/.apps/postgres/.encoded.dat | head -c 24')
[ -n "$PG_PASS" ] || die "could not decode postgres password"

# ── Step 4: create DB if absent ─────────────────────────────────────────────
# PGPASSWORD passed via stdin-fed env, never on the command line — argv is
# visible to every user via `ps -ef` on the seedbox.
sshm "PG_PASS=$(printf %q "$PG_PASS") bash -s" <<'EOF'
export PGPASSWORD="$PG_PASS"
psql -h 127.0.0.1 -p 42009 -U quadstronaut -d postgres -tc \
  "SELECT 1 FROM pg_database WHERE datname = 'listmonk'" | grep -q 1 \
  || psql -h 127.0.0.1 -p 42009 -U quadstronaut -d postgres \
       -c 'CREATE DATABASE listmonk OWNER quadstronaut'
EOF
log_info "listmonk DB ready"

# ── Step 5: download binary (skip if already at correct version) ────────────
sshm "bash -s" <<EOF
set -euo pipefail
mkdir -p ~/.apps/listmonk/{bin,etc,logs,uploads}
NEED_DL=1
if [ -x ~/.apps/listmonk/bin/listmonk ]; then
  V=\$(~/.apps/listmonk/bin/listmonk --version 2>&1 | grep -oE 'v?[0-9]+\.[0-9]+\.[0-9]+' | head -1 | tr -d v)
  [ "\$V" = "${LM_VER}" ] && NEED_DL=0
fi
if [ "\$NEED_DL" = "1" ]; then
  cd /tmp
  curl -fsSL "${LM_URL}" -o listmonk.tgz
  tar -xzf listmonk.tgz
  mv listmonk ~/.apps/listmonk/bin/listmonk
  rm -f listmonk.tgz config.toml.sample 2>/dev/null || true
  chmod +x ~/.apps/listmonk/bin/listmonk
fi
~/.apps/listmonk/bin/listmonk --version 2>&1 | head -1
EOF

# ── Step 6: write config.toml ───────────────────────────────────────────────
sshm "PORT='${PORT}' ADMIN_USER='${ADMIN_USER}' ADMIN_PASS='${ADMIN_PASS}' PG_PASS='${PG_PASS}' bash -s" <<'CFGSCRIPT'
cat > ~/.apps/listmonk/etc/config.toml <<TOML
[app]
address = "127.0.0.1:${PORT}"
admin_username = "${ADMIN_USER}"
admin_password = "${ADMIN_PASS}"

[db]
host = "127.0.0.1"
port = 42009
user = "quadstronaut"
password = "${PG_PASS}"
database = "listmonk"
ssl_mode = "disable"
max_open = 25
max_idle = 25
max_lifetime = "300s"
TOML
chmod 600 ~/.apps/listmonk/etc/config.toml
CFGSCRIPT

# ── Step 7: --install schema (idempotent) ───────────────────────────────────
sshm "cd ~/.apps/listmonk && \
  LISTMONK_ADMIN_USER='${ADMIN_USER}' \
  LISTMONK_ADMIN_PASSWORD='${ADMIN_PASS}' \
  ./bin/listmonk --config etc/config.toml --install --idempotent --yes 2>&1 | tail -20"
log_info "listmonk schema bootstrapped"

# ── Step 8: user-systemd service ────────────────────────────────────────────
# Deploy the pre-start resume-resend guard first — listmonk.service's
# ExecStartPre references it, and it must be on disk before the unit starts.
sshm 'mkdir -p ~/scripts/ops'
scpm_to "$HERE/../ops/listmonk-cancel-running.sh" '~/scripts/ops/listmonk-cancel-running.sh'
sshm 'chmod +x ~/scripts/ops/listmonk-cancel-running.sh'

sshm "bash -s" <<'UNITSCRIPT'
set -euo pipefail
cat > ~/.config/systemd/user/listmonk.service <<'UNIT'
[Unit]
Description=Listmonk newsletter / mailing list manager
# QFLX-100: order after the native Postgres unit. After= alone is not enough:
# qflix-postgres is Type=simple, so systemd calls it "started" the instant the
# postmaster forks, while it is still replaying WAL. On the 2026-11-03 reboot
# listmonk connected 26s later, got "the database system is starting up",
# exited and paged REA before Restart= recovered it.
After=network-online.target qflix-postgres.service
Wants=network-online.target qflix-postgres.service

[Service]
Type=simple
WorkingDirectory=%h/.apps/listmonk
# Readiness wait: poll pg_isready (accepting connections, not just listening)
# for up to 60s. Fails OPEN - after 60s listmonk starts anyway and Restart=
# remains the backstop - so a moved port or missing binary can never wedge
# the newsletter. $$ is systemd's escape for a literal $.
ExecStartPre=-/bin/sh -c 'i=0; while [ $$i -lt 60 ]; do /usr/bin/pg_isready -q -h 127.0.0.1 -p 42009 && exit 0; i=$$((i+1)); sleep 1; done; exit 0'
# Pre-start guard: cancel any campaign left `running` so a crash/restart
# mid-send cannot auto-resume and re-send the whole list (root cause of the
# 2026-05-18 + 2026-05-11 double-sends). Leading `-` = never blocks startup.
# Runs AFTER the readiness wait, so it can actually reach the DB at boot.
ExecStartPre=-%h/scripts/ops/listmonk-cancel-running.sh
ExecStart=%h/.apps/listmonk/bin/listmonk --config %h/.apps/listmonk/etc/config.toml
Restart=on-failure
RestartSec=5s
TimeoutStopSec=20
StandardOutput=append:%h/.apps/listmonk/logs/listmonk.log
StandardError=append:%h/.apps/listmonk/logs/listmonk.err

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable listmonk.service
systemctl --user restart listmonk.service
UNITSCRIPT
sleep 4
sshm 'systemctl --user is-active listmonk.service' | grep -q active || die "listmonk not active"
log_info "listmonk.service active"

# ── Step 9: heartbeat cron ──────────────────────────────────────────────────
sshm 'mkdir -p ~/scripts/ops'
scpm_to "$HERE/../ops/heartbeat-listmonk.sh" '~/scripts/ops/heartbeat-listmonk.sh'
sshm 'chmod +x ~/scripts/ops/heartbeat-listmonk.sh && (crontab -l 2>/dev/null | grep -v heartbeat-listmonk; echo "*/5 * * * * $HOME/scripts/ops/heartbeat-listmonk.sh") | crontab -'
log_info "heartbeat cron installed"

# ── Step 10: nginx /listmonk/ fragment ──────────────────────────────────────
sshm "PORT=${PORT} bash -s" <<'NGXSCRIPT'
cat > ~/.apps/nginx/proxy.d/listmonk.conf <<NGX
location /listmonk/ {
    # Listmonk handles its own auth on admin paths; public unsubscribe paths
    # (/subscription/*, /uc/*) MUST be reachable without htpasswd.
    auth_basic off;

    proxy_pass http://127.0.0.1:${PORT}/;
    proxy_http_version 1.1;
    proxy_set_header Host \$host;
    proxy_set_header X-Real-IP \$remote_addr;
    proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto \$scheme;
    proxy_set_header X-Forwarded-Prefix /listmonk;

    # Listmonk redirects (e.g. /admin/ -> /admin/login) emit a Location header
    # without the subpath prefix; rewrite so users stay inside /listmonk/.
    proxy_redirect / /listmonk/;

    # v6.1.0 public-site templates hard-code absolute "/public/..." asset paths
    # (baked into the Go binary, ignores app.root_url). Rewrite on the fly so
    # CSS/JS/images resolve under /listmonk/. Upstream: knadh/listmonk#824.
    proxy_set_header Accept-Encoding "";
    sub_filter_once off;
    sub_filter 'href="/public/' 'href="/listmonk/public/';
    sub_filter 'src="/public/'  'src="/listmonk/public/';
}
NGX
/usr/sbin/nginx -p ~/.apps/nginx/ -c nginx.conf -t
systemctl --user reload nginx
NGXSCRIPT
log_info "nginx /listmonk/ fragment live"

# ── Step 11: wait for HTTP, then set Root URL via API ───────────────────────
sleep 2
for i in 1 2 3 4 5 6 7 8; do
  if curl -sfk -m 5 -u "${ADMIN_USER}:${ADMIN_PASS}" \
       "https://${PUBLIC_HOST}/listmonk/api/health" >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
HEALTH=$(curl -sfk -m 5 -u "${ADMIN_USER}:${ADMIN_PASS}" "https://${PUBLIC_HOST}/listmonk/api/health" || true)
echo "$HEALTH" | grep -q '"data":true' \
  && log_info "✓ listmonk /api/health = ok" \
  || die "listmonk health check failed: $HEALTH"

# ── Step 12: configure Root URL + SMTP via API ──────────────────────────────
# GET current settings, mutate root URL + SMTP block, POST back.
TMP_SETTINGS=$(mktemp)
trap 'rm -f "$TMP_SETTINGS"' EXIT
curl -sfk -m 10 -u "${ADMIN_USER}:${ADMIN_PASS}" \
     "https://${PUBLIC_HOST}/listmonk/api/settings" -o "$TMP_SETTINGS"
[ -s "$TMP_SETTINGS" ] || die "could not GET listmonk settings"

python3 - "$TMP_SETTINGS" "$ROOT_URL" "$SMTP_PASS" "$FROM_EMAIL" "$SMTP_USER" "$SMTP_HELLO_HOST" <<'PY' > "$TMP_SETTINGS.new"
import json, sys
path, root_url, smtp_pass, from_email, smtp_user, smtp_hello = sys.argv[1:7]
data = json.load(open(path))["data"]
data["app.root_url"] = root_url
data["app.from_email"] = from_email
data["smtp"] = [{
    "uuid": "00000000-0000-0000-0000-000000000001",
    "enabled": True,
    "host": "smtp.gmail.com",
    "port": 587,
    "auth_protocol": "login",
    "username": smtp_user,
    "password": smtp_pass,
    "email_headers": [],
    "hello_hostname": smtp_hello,
    "max_conns": 10,
    "max_msg_retries": 2,
    "idle_timeout": "15s",
    "wait_timeout": "5s",
    "send_timeout": "10s",
    "tls_type": "STARTTLS",
    "tls_skip_verify": False,
}]
print(json.dumps(data))
PY

curl -sfk -m 15 -u "${ADMIN_USER}:${ADMIN_PASS}" -X PUT \
     -H "Content-Type: application/json" \
     --data-binary "@${TMP_SETTINGS}.new" \
     "https://${PUBLIC_HOST}/listmonk/api/settings" \
  | grep -q '"data":true' \
  && log_info "✓ Root URL + SMTP settings applied via API" \
  || log_warn "settings PUT did not return data:true — check admin UI"
rm -f "${TMP_SETTINGS}.new"

# Listmonk requires reload after settings change.
sshm 'systemctl --user restart listmonk.service'
sleep 3
sshm 'systemctl --user is-active listmonk.service' | grep -q active || die "listmonk did not restart cleanly"

# ── Step 13: provision API user + per-list role binding ────────────────────
# Listmonk v6+ requires:
#   - an api-type user (HTTP Basic with username:token works for /api/*)
#   - the user must be bound to a list-type role with explicit per-list grants
#     (lists:manage_all on the user role is NOT enough — the server enforces
#     per-list permissions at every subscriber/campaign operation)
# The legacy config.toml admin_user/admin_pass auth has no list_role_id and
# is rejected for list ops. After provisioning, we strip admin creds from
# config.toml so future restarts use the DB user model exclusively.

if ! secret_exists listmonk.api_token; then
  log_info "provisioning Listmonk API user..."

  # Step 13a: create the parent list-role + per-list children + bind to web user (id=1)
  # PGPASSWORD piped via stdin to avoid argv exposure (visible in `ps -ef`).
  PG_PASS_LM="$PG_PASS"
  sshm "PG_PASS=$(printf %q "$PG_PASS_LM") bash -s" <<'PSQLSCRIPT'
export PGPASSWORD="$PG_PASS"
psql -h 127.0.0.1 -p 42009 -U quadstronaut -d listmonk <<'SQL'
DO $$
DECLARE
  list_role_id INT;
BEGIN
  -- Find or create the parent list role (idempotent on name).
  SELECT id INTO list_role_id FROM roles WHERE type='list' AND name='Manitoba List Access';
  IF list_role_id IS NULL THEN
    INSERT INTO roles (type, parent_id, list_id, permissions, name)
    VALUES ('list', NULL, NULL, '{}', 'Manitoba List Access')
    RETURNING id INTO list_role_id;
  END IF;

  -- Ensure each list has a child grant under that role.
  INSERT INTO roles (type, parent_id, list_id, permissions, name)
  SELECT 'list', list_role_id, l.id, '{list:get,list:manage}', NULL
  FROM lists l
  WHERE NOT EXISTS (
    SELECT 1 FROM roles r
    WHERE r.type='list' AND r.parent_id=list_role_id AND r.list_id=l.id
  );

  -- Bind the web user (the one created by --install) to this list role.
  UPDATE users SET list_role_id = list_role_id WHERE username = 'quadstronaut' AND list_role_id IS NULL;
END $$;
SELECT 'list_role_id=' || list_role_id FROM roles WHERE type='list' AND name='Manitoba List Access';
SQL
PSQLSCRIPT

  # Step 13b: temporarily restore config.toml admin creds so we can call /api/users.
  # Idempotent: dedup any prior admin lines, then append the canonical block.
  # Atomic write via mv-into-place; never leaves a half-edited config visible to the running daemon.
  sshm "ADMIN_USER=$(printf %q "$ADMIN_USER") ADMIN_PASS=$(printf %q "$ADMIN_PASS") bash -s" <<'EOF'
set -euo pipefail
CFG=~/.apps/listmonk/etc/config.toml
TMP="${CFG}.bootstrap.$$"
grep -vE '^(admin_username|admin_password)\s*=' "$CFG" > "$TMP"
{
  echo "admin_username = \"${ADMIN_USER}\""
  echo "admin_password = \"${ADMIN_PASS}\""
} >> "$TMP"
chmod 600 "$TMP"
mv "$TMP" "$CFG"
systemctl --user restart listmonk.service
EOF
  sleep 4

  # Step 13c: create the api-type user; Listmonk returns the token in the response
  # PGPASSWORD via stdin/env, not argv.
  LIST_ROLE_ID=$(sshm "PG_PASS=$(printf %q "$PG_PASS_LM") bash -s" <<'EOF'
export PGPASSWORD="$PG_PASS"
psql -h 127.0.0.1 -p 42009 -U quadstronaut -d listmonk -tA -c \
  "SELECT id FROM roles WHERE type='list' AND name='Manitoba List Access'"
EOF
)
  [ -n "$LIST_ROLE_ID" ] || die "could not find list role id"

  CREATE_OUT=$(curl -sfk -m 15 -u "${ADMIN_USER}:${ADMIN_PASS}" -X POST \
    -H "Content-Type: application/json" \
    -d "{\"username\":\"api-bootstrap\",\"email\":\"api-bootstrap@manitoba.local\",\"name\":\"API bootstrap\",\"status\":\"enabled\",\"type\":\"api\",\"user_role_id\":1,\"list_role_id\":${LIST_ROLE_ID}}" \
    "https://${PUBLIC_HOST}/listmonk/api/users")
  TOKEN=$(echo "$CREATE_OUT" | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['password'])")
  [ -n "$TOKEN" ] && [ "$TOKEN" != "null" ] || die "API user create failed: $CREATE_OUT"

  secret_write listmonk.api_user "api-bootstrap"
  secret_write listmonk.api_token "$TOKEN"
  log_info "API user provisioned, token saved to secrets/listmonk.api_token"
fi

# Step 13d: ensure config.toml has NO admin creds (every install ends here)
sshm "sed -i '/^admin_username/d; /^admin_password/d' ~/.apps/listmonk/etc/config.toml; systemctl --user restart listmonk.service"
sleep 3
sshm 'systemctl --user is-active listmonk.service' | grep -q active || die "listmonk did not restart cleanly after admin-strip"

log_info "Phase 19 complete — Listmonk admin: ${ROOT_URL}/admin (user: ${ADMIN_USER})"
