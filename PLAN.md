# Initial lab plan

1. Confirm the supplied data and the instructor contract. Preserve source lineage and normalize only NVDA bars. Set up reproducible DVC snapshots and validate dates, OHLC values, and volume.
2. Implement causal features, next-session labels, chronological model comparisons, and genuine MLflow experiments. Freeze adaptation and promotion rules before replay. Export the selected artifact and its provenance.
3. Build a FastAPI service and an unattended agent. Keep prediction, submission, and evidence delivery durable through restarts. Test the whole replay against a local instructor API fixture.
4. Package the service, Prometheus, Grafana, and Alertmanager in Compose. Verify persistence, dashboard queries, reporting, and real Slack delivery using a private webhook when available.
5. Run CI, publish the versioned container, and deploy the same Compose stack in offline mode on a verified no-cost cloud VM. Verify reachability and record the deployment time. Enable replay by changing runtime configuration with the instructor's credentials when released.
6. Complete the individualized exercise when issued, review evidence, and submit the repository URL and final SHA before the activity ends.

## Open lab dependencies

- The exact roll number determines the repository name and submission identity.
- The individualized exercise, Slack destination, cloud access, and replay credentials depend on information supplied during or after the lab.
- The supplied file and official contract govern the history. Never backfill from a public stock API.

## Evolution during implementation

- The first inspection found an all-ticker CSV. The normalized NVDA slice and chronological training prefix became separate DVC snapshots. A fresh clone restored both and matched their SHA-256 values.
- The first replay tests exposed an unintended same-cycle retry and an evidence-delivery budget too short for a local fixture. The next revision made one delivery pass per event cycle and tested recovery after restart and closure.
- The expanded snapshot selected the logistic model on chronological validation. Its held-out score narrowly beat the causal baseline, so the result is reported with its observed limitations.
- The instructor repository did not specify a host. The one-week cloud task was deferred at the student's request and tracked in DEPLOYMENT.md.
