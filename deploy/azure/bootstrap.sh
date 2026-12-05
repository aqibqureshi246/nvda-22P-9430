#!/usr/bin/env bash
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo 'Run this script as root on the Ubuntu VM.' >&2
    exit 1
fi

cloud-init status --wait
export DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=4 update
apt-get -o Acquire::Retries=4 install -y --no-install-recommends \
    ca-certificates curl docker.io docker-compose-v2 git
systemctl enable --now docker
docker compose version
