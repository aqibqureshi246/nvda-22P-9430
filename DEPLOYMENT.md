# Cloud deployment record

Cloud provisioning is pending. The instructor's written specification requires Docker Compose, and the verbal requirement supplied during the lab is availability for at least seven days. No cloud provider or VM access has been supplied. Do not record uptime before the service is reachable.

An institution-provided Linux VM is the first option. A CPU VM with approximately 2 vCPUs and 4 GB RAM gives the Compose stack room for monitoring and retraining. An eligible, active Azure for Students subscription with its spending limit intact is a fallback if the VM, disk, and address are covered for the full period. Check coverage in the account before provisioning. Do not enable paid overages.

On the approved Linux VM, install Docker Engine with Compose, clone the public submission repo, and check out the submitted SHA. Copy the sample config with safe runtime credentials. Start in offline mode and keep Compose restart policies and persistent volumes enabled.

```sh
git clone https://github.com/aqibqureshi246/nvda-22P-9430.git
cd nvda-22P-9430
git checkout <submitted-sha>
cp .env.example .env
docker compose up --build -d
docker compose ps
curl --fail http://localhost:8000/ready
```

Expose only the permitted API endpoint over HTTPS if instructor access requires it. Keep Grafana, Prometheus, Alertmanager, replay archives, and Docker itself behind loopback or an authenticated operator connection. Confirm the workload survives a service restart and record the VM region, commit, container digest, read-only readiness URL, UTC deployment start, planned seven-day end and periodic health evidence here when available. Enable replay later with runtime configuration and the central credentials.

[Azure for Students offer](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p/)
