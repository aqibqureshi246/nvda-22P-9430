# Engineering decisions

## Dataset and causal design

The supplied all-stock CSV declares ticker in Name. The ingestion command filters exactly NVDA and discards Name after selection. It preserves the supplied price and volume adjustment basis. Validation rejects unsafe snapshot contents in full and preserves the original response, including stale or malformed responses, as content-addressed bytes. A corrected snapshot can become authoritative on a later poll or event. A chronologically valid gap is acceptable.

Features are one-session return, five-session return, ten-session realized volatility, intraday range divided by close, and log volume relative to its trailing twenty-session mean. A date's own completed OHLCV may enter its features. The outcome is the next visible session's close direction, with ties DOWN. A final visible row has features but no target. Training and validation exclude transitions that cross a split boundary. The rolling baseline uses each row's preceding matured transitions, up to 60.

Both logistic regression and shallow histogram gradient boosting were considered. Logistic regression uses scaled features and strong regularization, while the shallow tree ensemble can capture nonlinear effects with higher overfitting risk. Brier loss selects the family on chronological validation. Holdout results are reported separately. The expanded-snapshot logistic model is the bootstrap artifact; the earlier snapshot's model and its weaker baseline comparison remain in evidence.

## Service and adaptation

The instructor's later verbal guidance, as relayed, calls for a URL-only live replay. The Azure setup discovers the session ID from the server and starts the replay client with authentication mode `none`. The standard bearer-token mode from the written pack remains available. The loopback verification exercises both modes, including predictions and operational evidence delivery.

SQLite persists decisions before their first network request. Receipt recovery reuses the exact immutable serialized payload after transport failure or process restart. Client-side ordinary uncertainty still yields a direction. Invalid data, unusable features and unavailable or time-ineligible models yield explicit abstentions. The central outbox runs after the prediction attempt. Transient POST errors use bounded request time and honor Retry-After; terminal errors are preserved for inspection. The raw snapshot archive is keyed by wire-byte SHA-256. The prediction data hash uses canonical JSON rather than wire bytes.

The feature drift check compares the most recent 30 feature rows against up to 120 fit rows for returns, realized volatility, and volume. A feature flags at two-sided KS statistic at least 0.30 and p-value at most 0.01. At least two flagged features trigger drift. Autocorrelation and overlapping windows make these monitoring heuristics. A performance alert uses at least 24 matured forecasts and a Brier gap greater than 0.04 above the causal baseline. Repeating the same flagged condition does not open a duplicate training task. An ongoing blocked task resumes when enough uncontaminated labels appear.

Retraining compares a regularized logistic challenger against the active model on the latest 12 to 30 previously unseen labeled rows. Training has at least 120 rows and ends strictly before the evaluation window; both groups need two classes. The challenger must improve incumbent Brier loss by at least 0.002, stay within 0.025 of the rolling baseline, and achieve balanced accuracy of at least 0.48. Passing artifacts are hash-checked and swapped atomically. The prior artifact remains available for fallback. An inconclusive or rejected candidate leaves the incumbent serving. Local CPU training runs in a worker thread while the listener remains able to poll. The date-based split can leave a candidate waiting for additional labeled sessions, so late replay evidence is delivered independently of forecast deadlines.

## Reproducibility and operations

DVC tracks both the initial prefix and expanded snapshot and the repository includes its small cache so grading does not depend on a storage account. Deployment uses the same verified objects and retains state in named volumes. MLflow tracks the actual runs using SQLite and file artifacts. The GitHub workflow builds the image from the verified commit and publishes a full-SHA tag. A local-only Alertmanager receiver is enabled until a real Slack webhook is present. Only the API is a candidate for controlled cloud ingress; the dashboard, metrics data and operator endpoints use loopback by default.

The historical source ends in February 2018. Accuracy, coverage and calibration collected on the held-out era cannot establish future performance or a financial result. Synthetic mock changes demonstrate control flow, failure handling and evidence delivery, and remain distinct from the eventual instructor replay.

## AI verification and corrections

The first assistant proposal placed the setup form on the reviewer's laptop. That allowed a cloned copy to run but did not configure the existing Azure VM, which was the clarified requirement. The Azure version now uses the VM's private replay configuration. I checked its public HTTPS form, the rejection of unapproved settings, and offline readiness after rollout. The local Flask launcher remains available for offline review.

An early local Docker check stopped when Windows ran out of disk while pulling images. The later GitHub Actions test exercised the same form against a fresh Compose stack and confirmed that the loaded model was ready. Both historical training runs were independently reproduced from the published snapshots and matched the MLflow scores. The demonstration data for drift and model promotion is synthetic, so those results establish operational behavior. Historical forecast quality is reported separately, with the modest measured improvement over the baseline.
