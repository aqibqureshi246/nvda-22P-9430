from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest


class Metrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        r = self.registry
        self.accepted = Counter('nvda_predictions_total', 'Accepted decisions', ['status'], registry=r)
        self.invalid = Counter('nvda_data_validation_failures_total', 'Rejected input snapshots', registry=r)
        self.drift = Gauge('nvda_drift_detected', 'Actionable data or performance drift', registry=r)
        self.retrains = Counter('nvda_model_retrains_total', 'Candidate outcomes', ['outcome'], registry=r)
        self.latency = Histogram('nvda_prediction_latency_seconds', 'Local OPEN event processing', registry=r)
        self.failed_posts = Counter('nvda_submission_failures_total', 'Failed prediction requests', registry=r)
        self.ready = Gauge('nvda_model_ready', 'A verified model is loaded', registry=r)
        self.pending = Gauge('nvda_evidence_pending', 'Undelivered operational evidence', registry=r)
        self.brier = Gauge('nvda_matured_brier', 'Brier score on recent matured forecasts', registry=r)
        self.matured = Gauge('nvda_matured_outcomes', 'Number of recent evaluated forecasts', registry=r)
        for status in ('PREDICTED', 'ABSTAINED'):
            self.accepted.labels(status)
        for outcome in ('promoted', 'rejected', 'failed'):
            self.retrains.labels(outcome)

    def render(self):
        return generate_latest(self.registry)
