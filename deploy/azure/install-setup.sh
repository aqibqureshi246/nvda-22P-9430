#!/usr/bin/env bash
set -euo pipefail

# Run on the existing lab VM as root. Supply the digest of the private setup link.
bundle=$(cd "$(dirname "$0")" && pwd)
hash=$(cat "$bundle/setup-link.sha256")
if [[ ! "$hash" =~ ^[0-9a-f]{64}$ ]]; then
    echo 'A valid setup link digest is required.' >&2
    exit 1
fi
cd /home/azureuser/nvda-22p-9430
host=nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com
compose=(docker compose -f compose.yaml -f deploy/azure/compose.edge.yaml)
test -f .env
test -d runtime/cloud-public
curl -fsS --max-time 12 --resolve "$host:443:127.0.0.1" "https://$host/ready" >/dev/null

if ! grep -q '^      MARKET_API_AUTH:' compose.yaml; then
    sed -i '/^      MARKET_API_URL:/a\      MARKET_API_AUTH: ${MARKET_API_AUTH:-bearer}' compose.yaml
fi
"${compose[@]}" config --quiet

if ! python3 -c 'import ensurepip' 2>/dev/null; then
    apt-get -q install -y --no-install-recommends python3-venv
fi
if ! id nvda-setup >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin nvda-setup
fi
install -d -m 0755 /opt/nvda-setup
if [ ! -x /opt/nvda-setup/venv/bin/gunicorn ]; then
    python3 -m venv /opt/nvda-setup/venv
    /opt/nvda-setup/venv/bin/pip --disable-pip-version-check --no-cache-dir install 'Flask>=3.1,<4' 'gunicorn>=23,<26'
fi
chgrp -Rh nvda-setup /opt/nvda-setup/venv
chmod -R g+rX /opt/nvda-setup/venv
install -m 0644 "$bundle/setup_web.py" "$bundle/setup_service.py" /opt/nvda-setup/
install -m 0640 -g nvda-setup "$bundle/setup-link.sha256" /opt/nvda-setup/
install -m 0750 -g nvda-setup "$bundle/apply_replay.py" /usr/local/sbin/nvda-apply-replay
printf '%s\n' 'nvda-setup ALL=(root) NOPASSWD: /usr/local/sbin/nvda-apply-replay ""' > "$bundle/nvda-setup.sudoers"
visudo -cf "$bundle/nvda-setup.sudoers" >/dev/null
install -m 0440 "$bundle/nvda-setup.sudoers" /etc/sudoers.d/nvda-setup

cat > /etc/systemd/system/nvda-setup.socket <<'UNIT'
[Unit]
Description=NVDA Azure setup socket

[Socket]
ListenStream=/home/azureuser/nvda-22p-9430/runtime/cloud-public/nvda-setup.sock
SocketMode=0600
SocketUser=root
SocketGroup=root

[Install]
WantedBy=sockets.target
UNIT
cat > /etc/systemd/system/nvda-setup.service <<'UNIT'
[Unit]
Description=NVDA Azure Flask setup
Requires=nvda-setup.socket
After=nvda-setup.socket

[Service]
Type=notify
NotifyAccess=main
User=nvda-setup
Group=nvda-setup
WorkingDirectory=/opt/nvda-setup
Environment=NVDA_SETUP_HOST=nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com
Environment=PYTHONDONTWRITEBYTECODE=1
UMask=0077
PrivateTmp=true
ExecStart=/opt/nvda-setup/venv/bin/gunicorn --workers 1 --threads 2 --timeout 160 setup_service:app
UNIT
systemctl daemon-reload
systemctl reset-failed nvda-setup.service nvda-setup.socket || true
systemctl enable --now nvda-setup.socket
if systemctl is-active --quiet nvda-setup.service; then
    systemctl restart nvda-setup.service
fi
status=$(curl -sS --max-time 10 --unix-socket runtime/cloud-public/nvda-setup.sock \
    -o /dev/null -w '%{http_code}' -H "Host: $host" http://localhost/setup)
test "$status" = 200

install -d -m 0755 runtime/cloud-public/routes
umask 077
route=runtime/cloud-public/routes/setup.caddy
config=deploy/azure/Caddyfile
staged=runtime/cloud-public/.nvda-edge-candidate
cp "$config" "$bundle/edge-before"
if [ -f "$route" ]; then
    cp "$route" "$bundle/route-before"
fi
rollback() {
    if [ -f "$bundle/route-before" ]; then
        cp "$bundle/route-before" "$route"
    else
        rm -f "$route"
    fi
    cat "$bundle/edge-before" > "$config"
    "${compose[@]}" exec -T edge caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || true
}
trap 'rollback; rm -f "$staged"' ERR
cat > "$route" <<'ROUTE'
@setup path /setup /setup/access/*
handle @setup {
    header Cache-Control "no-store"
    reverse_proxy unix//srv/nvda-setup.sock {
        header_up -Authorization
    }
}
ROUTE
install -m 0600 "$bundle/Caddyfile" "$staged"
"${compose[@]}" exec -T edge caddy validate --config /srv/.nvda-edge-candidate --adapter caddyfile >/dev/null 2>&1
"${compose[@]}" exec -T edge caddy reload --config /srv/.nvda-edge-candidate --adapter caddyfile >/dev/null 2>&1
curl -fsS --max-time 12 --resolve "$host:443:127.0.0.1" "https://$host/ready" >/dev/null
status=$(curl -sS --max-time 12 --resolve "$host:443:127.0.0.1" -o /dev/null -w '%{http_code}' "https://$host/setup")
post_status=$(curl -sS --max-time 12 --resolve "$host:443:127.0.0.1" -o /dev/null -w '%{http_code}' -d '' "https://$host/setup")
if [ "$status" != 200 ] || [ "$post_status" != 403 ]; then
    rollback
    rm -f "$staged"
    echo "Setup form check failed. GET returned HTTP $status and unverified POST returned HTTP $post_status." >&2
    exit 1
fi
cat "$bundle/Caddyfile" > "$config"
rm -f "$staged"
trap - ERR
echo 'Azure setup form is reachable and rejects unverified requests. Existing public readiness passed.'
