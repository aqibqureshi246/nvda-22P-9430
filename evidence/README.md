# Instructor rubric evidence

Roll number **22P-9430**. This index links reviewable development evidence and flags the items that require the instructor's exercise, replay, or grading.

| Rubric item | Where to verify |
| --- | --- |
| Planning and engineering process | [Initial plan and evolution](../PLAN.md), [engineering decisions](../DECISIONS.md), and [commit history](https://github.com/aqibqureshi246/nvda-22P-9430/commits/main/). The [individual exercise write-up](../challenge.md) explains model selection, measured performance, and the drift tests. |
| Data pipeline and DVC | [Both downloadable NVDA snapshots](data/README.md), [lineage and file hashes](data-lineage.json), and the [packaged DVC cache](../data/dvc-cache.zip). The workflow restores the two snapshots before testing. |
| ML design and evaluation | [Causal features and chronological validation](../DECISIONS.md#dataset-and-causal-design), [both MLflow evaluations and baselines](mlflow-runs.json), and [serving model provenance](models/changed/manifest.json). Live forecast coverage and probability skill require the instructor's replay. |
| Training and model lifecycle | [Train from the running API container](../README.md#start-test-and-train), [gate and fallback rationale](../DECISIONS.md#service-and-adaptation), and [candidate promotion and rejection trace](mock/promotion/agent_events.jsonl). |
| DevOps and deployment | [Compose and the Dockerfile](../README.md#start-test-and-train), [automated image build and publication](https://github.com/aqibqureshi246/nvda-22P-9430/actions/workflows/ci.yml), [Azure readiness](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/ready), and the [availability record](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/deployment.json). |
| Agent and orchestration | [Development replay traces and mock receipts](mock/README.md) cover startup, unsafe data, repeated submissions, and receipt recovery. The instructor's collector supplies authoritative live prediction and evidence receipts. |
| Monitoring and adaptation | [Monitoring configuration](../monitoring/), [Slack delivery](slack-delivery.json), [measured retraining test](../tests/test_system.py), and [example adaptation trace](mock/promotion/agent_events.jsonl). |
| Testing | [Docker test command](../README.md#start-test-and-train), [suite source](../tests/test_system.py), and [latest GitHub Actions runs](https://github.com/aqibqureshi246/nvda-22P-9430/actions/workflows/ci.yml). |
| AI prompt quality and verification | [Prompt and response log](../prompts.jsonl) and [reflection on corrections and verification](../DECISIONS.md#ai-verification-and-corrections). |
| Kubernetes bonus | [Deployment and probes](../deploy/kubernetes/offline.yaml), [reproduction steps](../README.md#kubernetes-bonus), and [actual one-to-three replica output](kubernetes-scaling.txt). |

The [verification run for commit `6440db0`](https://github.com/aqibqureshi246/nvda-22P-9430/actions/runs/47499100223) recorded **16 passing tests**, started the service through Flask and Docker, and ran the Kubernetes deployment on a fresh kind cluster. The copied scaling output records one ready Service endpoint before scaling and three afterward. Each pod returned model version `nvda-0a1b41041ed07e83`.

The [submission manifest](../submission.json) lists the machine-readable paths. The written lab pack asks for the repository URL and the final Git commit SHA through the instructor's designated channel. The public Azure uptime record tracks the approved image separately.
