# Individual engineering exercise

**Roll number:** 22P-9430

## Exercise brief

Based on the instructor's verbal guidance as relayed, explain what was built, what the selected model predicts, and how its performance and retraining behavior were verified.

## What I built

I filtered the supplied historical stock CSV to NVDA and tracked two reproducible DVC snapshots with **944** and **1,259** trading sessions. The service estimates the probability that NVDA's next trading session will close above the current session's close. A probability above 0.5 gives **UP**. A probability of 0.5 or below gives **DOWN**. [Dataset lineage](evidence/data-lineage.json)

The model uses one- and five-session returns, ten-session volatility, the intraday price range, and volume relative to its recent history. Training, validation, and holdout evaluation follow chronological order. Transitions that cross split boundaries are excluded from fitting and validation so later prices cannot leak into earlier results. [Engineering decisions](DECISIONS.md#dataset-and-causal-design)

## Model choice and measured results

I compared regularized logistic regression and shallow gradient boosting using validation Brier loss, which measures the quality of predicted probabilities. Lower is better. On the expanded snapshot, logistic regression scored **0.247304** on validation versus **0.262705** for gradient boosting, so I selected logistic regression before evaluating the held-out period.

| Historical snapshot | Selected model | Held-out predictions | Accuracy | Balanced accuracy | Brier loss | Rolling baseline Brier loss |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Initial, 944 sessions | Gradient boosting | 185 | 55.68% | 54.03% | 0.246073 | 0.244201 |
| Expanded, 1,259 sessions | Logistic regression | 248 | 56.85% | 51.01% | 0.245879 | 0.249895 |

Both runs produced predictions for every held-out row. The initial model trailed the baseline on Brier loss. The expanded model improved on its baseline by about **0.0040**, a modest gain on historical data. Azure loaded the expanded model, `nvda-0a1b41041ed07e83`, fitted on 804 labeled rows. [MLflow results](evidence/mlflow-runs.json) · [Serving model manifest](evidence/models/changed/manifest.json)

## Drift, retraining, and verification

The replay agent compares recent returns, volatility, and volume with the active model's training reference. In the controlled test, volatility reached a drift statistic of **1.00** and returns and volume each reached **0.50**, above the **0.30** threshold and within the required significance level. The agent queued retraining, waited until enough valid outcomes were available, and promoted the candidate that passed the quality gate. A later candidate failed the gate, and the serving model stayed in place. [Drift and model lifecycle trace](evidence/mock/promotion/agent_events.jsonl)

The **16 passing tests** include a simulated OPEN event that automatically triggers retraining and sends drift evidence to the mock instructor API. The workflow also restored the DVC data, ran the evaluator command inside Docker Compose, and checked offline startup. Azure is serving the historical model in offline mode while the live instructor replay is pending. [Passing verification](https://github.com/aqibqureshi246/nvda-22P-9430/actions/runs/47500613153) · [Azure readiness](https://nvda-22p-9430-korea-246.koreacentral.cloudapp.azure.com/ready)
