import json
from pathlib import Path

from src.config import Settings
from src.data import read_csv, validate
from src.ml import bootstrap
from src.store import Store


def main():
    config = Settings.from_environment()
    if config.mode == 'offline':
        bars = read_csv(config.dataset)
    else:
        store = Store(config.state, config.evidence, config.roll_no, config.session_id)
        snapshot = config.state / f'{store.db.stem}-visible.json'
        if not snapshot.exists():
            raise SystemExit('Training requires a previously validated, currently visible replay snapshot')
        bars = validate(json.loads(snapshot.read_text(encoding='utf-8')))
    path, manifest = bootstrap(Path(config.state) / 'diagnostic-train', bars, 'operator-reproduction')
    print(json.dumps({'artifact': str(path), 'mlflow_run_id': manifest['mlflow_run_id'],
                      'trained_through': manifest['trained_through']}))


if __name__ == '__main__':
    main()
