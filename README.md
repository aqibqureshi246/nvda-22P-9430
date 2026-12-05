# NVDA Market Intelligence

## Instructor review

**NVDA MLOps open lab · Roll number 22P-9430**

### [Azure live readiness](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/ready) · [Azure replay setup](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/setup) · [Seven-day uptime record](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/deployment.json)

### [Latest submission SHA](https://github.com/aqibqureshi246/nvda-22P-9430/commits/main/) · [Azure deployed SHA](https://github.com/aqibqureshi246/nvda-22P-9430/commit/db7e0d3671925c39ce58b43c3a343fac5a6ab2aa) · [Passing GitHub build and tests](https://github.com/aqibqureshi246/nvda-22P-9430/actions/runs/47499753298)

### [Slack delivery proof](evidence/slack-delivery.json) · [Drift and retraining proof](evidence/mock/promotion/agent_events.jsonl) · [Kubernetes scaling proof](evidence/kubernetes-scaling.txt)

### [Download initial NVDA CSV](https://raw.githubusercontent.com/aqibqureshi246/nvda-22P-9430/main/evidence/data/nvda-initial.csv) · [Download expanded NVDA CSV](https://raw.githubusercontent.com/aqibqureshi246/nvda-22P-9430/main/evidence/data/nvda.csv) · [DVC cache](data/dvc-cache.zip)

### [Training results and model comparison](#evaluation-and-model-lifecycle) · [MLflow runs](evidence/mlflow-runs.json) · [Deployed model manifest](evidence/models/changed/manifest.json)

### [Individual exercise and verified model results](challenge.md) · [Rubric evidence index](evidence/README.md) · [Start, test, and train](#start-test-and-train) · [Submission manifest](submission.json)

The individual exercise explains the choice of logistic regression, its results on 248 held-out sessions, and the tests that showed a drift-triggered model promotion and rejection.

The service estimates the probability that NVIDIA's next completed trading session closes higher. It uses the supplied historical data for development and the instructor's market API during scheduled replay. This is a simulated research service.

For live replay, open the private Azure setup link shared separately by the lab operator. Enter the instructor's HTTPS Market API URL and select **Start replay**. The private link lets the instructor start directly; the public **Azure replay setup** link above uses an approved URL. Azure reads the NVDA session from the instructor's server and starts replay on the existing VM. The VM stays offline until replay starts. See the [deployment guide](DEPLOYMENT.md) for the cloud setup and the [data lineage record](evidence/data-lineage.json) for both dataset snapshots.

## Start from the Flask setup page

Clone this repo, open a terminal in the cloned folder, and start Docker. With Python 3.11 or newer, run these commands:

```sh
python -m pip install "Flask>=3.1,<4"
python scripts/setup_web.py
```

Open [the local setup page](http://127.0.0.1:5055) on the machine running Flask and choose **Start offline** to use the bundled data. The local form also supports the original bearer-token contract for fixtures and compatible sessions. Use **Azure replay setup** at the top of this README for the instructor's URL-only session.

The form is local to the machine running it. It passes replay settings to Docker without writing them into the clone. Docker retains the active settings in the running containers. Check local [readiness](http://127.0.0.1:8000/ready) and [agent status](http://127.0.0.1:8000/agent/status) after startup. Docker readiness confirms the service started. Watch agent status and receipts to verify live replay.

This local Flask launcher runs on the reviewer's machine against their own clone. Use **Azure replay setup** under **Instructor review** to configure the existing cloud deployment.

## Start, test, and train

Clone this repository and start Docker Desktop or Docker Engine with Compose.

```sh
docker compose up --build -d
curl --fail http://localhost:8000/health
curl --fail http://localhost:8000/ready
curl --fail http://localhost:8000/agent/status
docker compose ps
```

Offline is the default and needs no external credentials. If using PowerShell, call `curl.exe` or `Invoke-RestMethod`. `GET /prediction/latest` returns 404 until there has been a replay submission attempt.

| Task | Command |
| --- | --- |
| Install local dev tools | `python -m pip install -r requirements-dev.txt` |
| Restore and verify both DVC snapshots | `python scripts/restore_data.py` |
| Run tests inside Docker from the repo root | `docker compose -f compose.yaml -f tests/compose.test.yaml run --rm --build --no-deps lab-tests` |
| Run tests locally after restoring DVC data | `python -m pytest -q tests` |
| Verify automatic startup against a local HTTP replay | `python -m scripts.verify_local_replay` |
| Run isolated training inside Compose | `docker compose exec api python -m scripts.train_live` |
| Inspect monitoring | Grafana `http://localhost:3000`, Prometheus `http://localhost:9090`, Alertmanager `http://localhost:9093` |
| Stop and preserve volumes | `docker compose down` |

The container includes the verified normalized snapshots and the bootstrapped artifact. The training command reproduces a run in a separate directory. In replay it uses only the last validated visible snapshot. The agent owns promotion of the serving pointer.

Grafana uses the local `admin` account. Set `GRAFANA_ADMIN_PASSWORD` before first launch on a shared machine. Alertmanager uses the private `SLACK_WEBHOOK_URL` when present. CI verifies a local fixture and the [live Slack record](evidence/slack-delivery.json) documents a separate confirmed message to the instructor channel.

## Replay configuration

The Azure form discovers the session ID from `GET /v1/session` and sets `MARKET_API_AUTH=none` for the URL-only replay. For an operator starting Compose directly, set `DATA_MODE=replay`, `ROLL_NO=22P-9430`, the base `MARKET_API_URL` without `/v1`, and the session ID returned by the server. The original bearer mode remains available by setting `MARKET_API_AUTH=bearer` and supplying the assigned token in the private `.env`. The listener starts automatically, follows the server polling interval, and uses the server's next trading date and deadline.

| Variable | Purpose |
| --- | --- |
| `ROLL_NO`, `SESSION_ID` | Instructor identity and replay namespace |
| `DATA_MODE`, `DATASET_PATH` | Offline or replay mode, and the container's development CSV |
| `MARKET_API_URL`, `MARKET_API_AUTH`, `MARKET_API_TOKEN` | Replay endpoint, authentication mode, and token for bearer mode |
| `POLL_SECONDS`, `BARS_LIMIT` | Fallback interval and requested snapshot size |
| `EVIDENCE_PATH`, `STATE_PATH` | Durable directories. Keep both on writable volumes inside Compose |
| `SLACK_WEBHOOK_URL` | Private webhook for the instructor-approved or personal test destination |
| `APP_BIND`, `APP_PORT`, `GRAFANA_ADMIN_PASSWORD` | Local bindings, API port and Grafana operator credential |

`WAITING` makes no forecast, `OPEN` handles a current event, `CLOSED` can recover a receipt for an already transmitted envelope, and `FINISHED` settles available labels and drains the evidence queue. The API emits `AUTH_ERROR`, `WAITING_RETRY`, or `COMPLETE` when those states apply. The initial offline state is `OFFLINE`.

## Architecture and audit trail

```text
Instructor session and bars -> replay agent -> quarantine, drift check, forecast
                                  |                   |
                                  |                   +-> model and data SHA-256
                                  +-> SQLite outbox -> instructor predictions and agent-events
                                  +-> candidate training -> MLflow -> gate -> serving pointer
                                  +-> durable snapshot and JSON Lines evidence

FastAPI /metrics <- Prometheus -> Grafana
                      |
                      +-> Alertmanager -> runtime-configured Slack
```

The API provides `/health`, `/ready`, `/prediction/latest`, `/metrics`, and `/agent/status`. `/state` stores durable decision payloads, retries, model candidates, verified visible data and the active model pointer. `/evidence` stores `predictions.jsonl`, `agent_events.jsonl`, `agent_receipts.jsonl`, and content-addressed raw snapshots. Instructors can inspect container logs and export evidence with `docker compose cp api:/evidence ./runtime/exported-evidence`. Copy promoted model artifacts from `api:/state/experiments` when needed. Secrets belong in `.env` only.

The repo records two DVC snapshots from the supplied file, with 944 and 1,259 valid NVDA sessions. The SHA-256 of the original all-ticker file, both normalized files and both canonical snapshots is recorded in [evidence/data-lineage.json](evidence/data-lineage.json). The packaged DVC cache supports restoration from a fresh clone. Initial and changed data generated independent MLflow runs with artifacts and tags. See [the MLflow export](evidence/mlflow-runs.json) and [the deployed model manifest](evidence/models/changed/manifest.json).

## Evaluation and model lifecycle

Candidate choice used a chronological validation split with a gap at split boundaries. The selected logistic model for the expanded snapshot was then evaluated on 248 held-out rows. It recorded 0.5685 accuracy, 0.5101 balanced accuracy, 100% coverage, and 0.245879 Brier loss. The causal rolling UP-rate baseline recorded 0.249895 Brier loss on the same rows. The initial snapshot's model did worse than its baseline on Brier loss. The small historical difference can change in replay.

The agent compares recent market data with the active model's reference window, settles probability quality only as dates become visible, and queues retraining after an actionable transition. A measurable quality gate controls promotion. It retains failed candidates as evidence and retains the prior serving artifact for fallback. [DECISIONS.md](DECISIONS.md) documents the frozen thresholds and trade-offs.

After replay, run `docker compose exec -T api python - < scripts/replay_report.py` from a Bash shell or use `Get-Content -Raw scripts/replay_report.py | docker compose exec -T api python -` in PowerShell. This read-only report gives accuracy, balanced accuracy when both outcomes occur, coverage, and Brier loss for locally settled outcomes with receipts. The instructor's central export determines official eligibility, missed events, and marks.

## Kubernetes bonus

The [Kubernetes manifest](deploy/kubernetes/offline.yaml) deploys the same NVDA image with startup and readiness probes on `/ready` and a liveness probe on `/health`. The check loads the image into a temporary kind cluster, tests one running replica, scales to three, and verifies that all three are ready and registered with the Service.

```sh
docker build -t nvda-kubernetes:offline .
bash scripts/verify_kubernetes.sh
```

The script needs Docker, kind, kubectl, and jq. The [recorded Kubernetes run](evidence/kubernetes-scaling.txt) shows the replica counts and per-pod readiness responses from [GitHub Actions](https://github.com/aqibqureshi246/nvda-22P-9430/actions/runs/47499100223). The scaled pods run offline with independent local state. The Azure replay agent uses one Compose API container to retain a single durable prediction and receipt history.

## Repository and commits

| Path | Contents |
| --- | --- |
| `PLAN.md`, `DECISIONS.md`, `challenge.md` | Plan, verified design decisions and the individualized task record |
| `src/`, `tests/`, `scripts/` | Agent/API/training, fixture-based tests, operator commands |
| `data/`, `.dvc/` | DVC pointers and a restore cache |
| `evidence/` | Development lineage, MLflow exports, manifests and model artifacts |
| `monitoring/` | Real Prometheus rules, Grafana provisioning and Alertmanager delivery configuration |
| `.github/workflows/ci.yml` | Tests, image build and versioned GHCR publication |
| `prompts.jsonl`, `submission.json` | AI audit and machine-readable submission paths |

| Commit | Engineering milestone |
| --- | --- |
| `9969690` | Initial plan and lab dependencies |
| `d938e1c` | NVDA normalization, validation, two DVC revisions and recoverable cache |
| `5c9bc68` | Chronological evaluation, real MLflow runs and promoted bootstrap artifact |
| `dd98ae2` | Autonomous replay agent, durable receipts, API, retraining and contract tests |
| `6b976ec` | Compose, monitoring and versioned GHCR publishing |
| `2b27fac` | Submission metadata, documented decisions and exported mock evidence |

Run `git log --oneline --reverse` for the complete sequence or `git show <sha>` to inspect a milestone. The final commit SHA is submitted separately. Image tags use the exact source revision, `ghcr.io/aqibqureshi246/nvda-22p-9430:sha-<full-sha>`.

## Deployment status and limits

The instructor's written pack asks for Compose and leaves the hosting provider open. The additional one-week cloud deployment is tracked in [DEPLOYMENT.md](DEPLOYMENT.md). The live instructor replay requires scheduled access and private runtime credentials. Local replay evidence records fixture submissions. Use the service for research exercises and verify data quality and calibration before relying on it.

[Instructor specification](https://github.com/hammadmajeed/mlops_fall_26_open_lab)
