# Local replay fixture evidence

These JSON Lines were produced by the passing local test suite. Event IDs, market endpoints, remote receipts and timing are from test fixtures. The original history is used for stable market-input tests, and a deterministic synthetic regime is used to verify retraining behavior.

- `receipt-recovery/` shows an accepted response lost in transport, followed by an identical retry after recreating the agent and moving the fixture to CLOSED.
- `invalid-snapshot/` shows a mismatched event rejected, followed by an INVALID_DATA abstention and receipt for the authoritative malformed input.
- `promotion/` shows a blocked candidate attempt, an MLflow-backed challenger promoted after labels appear, and a subsequent rejected challenger that leaves the active artifact serving.

Run `python -m pytest -q --basetemp runtime/local-replay-evidence` to reproduce the traces on your machine. The mock tests contact no instructor endpoint.
