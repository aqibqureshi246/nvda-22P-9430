#!/bin/sh
set -eu
config=/etc/alertmanager/local.yml
if [ -n "${SLACK_WEBHOOK_URL:-}" ]; then
    umask 077
    printf '%s' "$SLACK_WEBHOOK_URL" > /tmp/nvda-slack-webhook
    unset SLACK_WEBHOOK_URL
    config=/etc/alertmanager/alertmanager.yml
fi
exec /bin/alertmanager --config.file="$config" --storage.path=/alertmanager
