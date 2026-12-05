"""Summarize locally settled replay events without changing state or contacting the API."""

from contextlib import closing
import json
from statistics import mean
import sqlite3

from src.config import Settings
from src.data import digest_bytes
from src.store import encoded


def summarize(rows):
    accepted = [row for row in rows if row["receipt"] is not None]
    settled = [row for row in accepted if row["outcome"] is not None]
    forecasts = [
        (payload["probability_up"], row["outcome"], row["baseline"])
        for row in settled
        if (payload := json.loads(row["payload"]))["status"] == "PREDICTED"
    ]
    correct = {0: [], 1: []}
    for probability, outcome, _ in forecasts:
        correct[outcome].append((probability > 0.5) == bool(outcome))
    baseline_losses = [
        (baseline - outcome) ** 2 for _, outcome, baseline in forecasts if baseline is not None
    ]
    return {
        "locally_recorded_decisions": len(rows),
        "accepted_decisions": len(accepted),
        "settled_accepted_decisions": len(settled),
        "scored_forecasts": len(forecasts),
        "coverage_of_settled_accepted_decisions": len(forecasts) / len(settled) if settled else None,
        "accuracy": mean(correct[0] + correct[1]) if forecasts else None,
        "balanced_accuracy": mean([mean(correct[0]), mean(correct[1])]) if all(correct.values()) else None,
        "brier_loss": mean((p - outcome) ** 2 for p, outcome, _ in forecasts) if forecasts else None,
        "baseline_brier_loss": mean(baseline_losses) if baseline_losses else None,
        "baseline_forecasts": len(baseline_losses),
        "scope": "Local accepted decisions with visible outcomes. Use the instructor export for official eligibility, missed events and grades.",
    }


def main():
    settings = Settings.from_environment()
    if settings.mode != "replay":
        raise SystemExit("A configured replay session is required.")
    identity = digest_bytes(encoded([settings.roll_no, settings.session_id]).encode())[:20]
    path = (settings.state / f"{identity}.sqlite").resolve()
    if not path.is_file():
        raise SystemExit("The replay session has no local decision database.")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as database:
        database.row_factory = sqlite3.Row
        rows = database.execute("SELECT payload, receipt, baseline, outcome FROM decisions").fetchall()
    print(json.dumps(summarize(rows), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
