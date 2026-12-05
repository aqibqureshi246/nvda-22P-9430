# Azure deployment

The deployment uses Azure for Students in **Korea Central**. Azure CLI confirmed the location is allowed, `Standard_B2ls_v2` was eligible, and the subscription spending limit was on. The VM uses Ubuntu 24.04 LTS x64, 2 vCPUs, 4 GiB RAM, a 32 GiB Standard SSD, and one public IPv4 address. The estimated seven-day base is USD 10.13 in student credit, with a USD 14 allowance that also covers disk operations and rounding under the included egress allowance.

- [Public readiness](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/ready)
- [Public deployment and uptime record](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/deployment.json)
- [Azure replay setup form](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/setup)

The availability window begins at the first successful external HTTPS check. The uptime record identifies the deployed Git revision, image digest, start time, earliest end of the seven-day window, and latest VM-local HTTPS probe. A systemd timer records probes every 15 minutes. Verify the elapsed week from actual observations after the window ends.

## Start the instructor replay on Azure

Open the Azure setup form when the instructor announces replay. Enter only the instructor's Market API HTTPS base URL and click **Start replay**. Azure reads the session ID from `GET /v1/session` and verifies that the server reports an active NVDA replay. The URL-only replay client then submits predictions and evidence without a bearer token. The monitoring and HTTPS services stay in place, and the lab stays offline until replay starts.

The VM operator records the official `market_api_url` without a trailing slash or `/v1` in the root-owned `/opt/nvda-setup/approved-replay.json`. The private operator link also works. Before enabling replay, pull the verified URL-only image by digest and record its `git_revision` and `image_digest` in the root-owned `/opt/nvda-setup/replay-image.json`. Staging the image leaves the existing offline container running. The setup service switches only the API container when session discovery succeeds, then stores the discovered session in the VM's private `.env`.

## Recreate the deployment

On the approved VM, check out the desired commit and run `sudo bash deploy/azure/bootstrap.sh`. Copy `.env.example` to `.env`, set `PUBLIC_HOST` to the Azure DNS hostname and `NVDA_IMAGE` to the verified GHCR image for that revision, and set a private Grafana password. Start with `DATA_MODE=offline`. Use the Azure setup flow above for the instructor's URL-only replay.

```sh
sudo docker compose -f compose.yaml -f deploy/azure/compose.edge.yaml config --quiet
sudo docker compose -f compose.yaml -f deploy/azure/compose.edge.yaml pull
sudo docker compose -f compose.yaml -f deploy/azure/compose.edge.yaml up --no-build -d
sudo docker compose -f compose.yaml -f deploy/azure/compose.edge.yaml ps
```

Caddy terminates HTTPS and exposes public readiness and the redacted uptime record. Operator services and diagnostics use loopback or SSH. The network security group limits SSH ingress to the operator IP. The stack persists state and starts after a VM reboot. The runtime `.env`, SSH keys, complete replay responses, and receipts stay private. The repository provides the development datasets and verification evidence. [Azure for Students offer](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p/)
