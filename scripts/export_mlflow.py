import json
from pathlib import Path
import shutil

from mlflow import MlflowClient


def main():
    source = Path('runtime/experiments')
    client = MlflowClient(tracking_uri=f"sqlite:///{(source / 'mlflow.db').resolve().as_posix()}")
    experiment = client.get_experiment_by_name('nvda-market-intelligence')
    exports = []
    for run in client.search_runs([experiment.experiment_id]):
        stage = {'initial-snapshot': 'initial', 'changed-snapshot': 'changed'}.get(run.info.run_name)
        if stage is None or run.info.status != 'FINISHED':
            continue
        destination = Path('evidence/models') / stage
        destination.mkdir(parents=True, exist_ok=True)
        for name in ('manifest.json', 'model.joblib'):
            shutil.copy2(source / 'models' / run.info.run_id / name, destination / name)
        exports.append({'run_id': run.info.run_id, 'run_name': run.info.run_name,
                        'status': run.info.status, 'start_time_ms': run.info.start_time,
                        'end_time_ms': run.info.end_time, 'params': run.data.params,
                        'metrics': run.data.metrics, 'artifacts': destination.as_posix()})
    if len(exports) != 2:
        raise SystemExit('Expected one completed export per development snapshot')
    Path('evidence/mlflow-runs.json').write_text(json.dumps(exports, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
