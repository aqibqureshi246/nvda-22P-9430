import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

import joblib
import mlflow
import numpy as np
import pandas as pd
from scipy.stats import ks_2samp
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, brier_score_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.data import canonical_hash, digest_bytes, read_csv, validate

FEATURES = ['return_1', 'return_5', 'volatility_10', 'intraday_range', 'volume_ratio']
DRIFT_FEATURES = ['return_1', 'volatility_10', 'volume_ratio']
MONITOR_WINDOW = 30
REFERENCE_WINDOW = 120
DRIFT_KS = 0.30
DRIFT_P = 0.01
MIN_ADAPT_TRAIN = 120
MIN_ADAPT_EVAL = 12
MAX_ADAPT_EVAL = 30


def feature_frame(bars):
    bars = validate(bars)
    frame = pd.DataFrame(bars).set_index('date')
    close = frame['close']
    returns = close.pct_change()
    features = pd.DataFrame({
        'return_1': returns,
        'return_5': close.pct_change(5),
        'volatility_10': returns.rolling(10).std(),
        'intraday_range': (frame['high'] - frame['low']) / close,
        'volume_ratio': np.log1p(frame['volume']) - np.log1p(frame['volume']).rolling(20).mean(),
    })
    dates = pd.Series(frame.index, index=frame.index)
    features['target_date'] = dates.shift(-1)
    features['target'] = (close.shift(-1) > close).astype(float).where(features['target_date'].notna())
    features['baseline_up'] = features['target'].shift(1).rolling(60, min_periods=1).mean().fillna(0.5).clip(0.05, 0.95)
    return features


def labeled(frame):
    return frame.dropna(subset=[*FEATURES, 'target'])


def fitted(kind, train):
    if kind == 'logistic':
        estimator = make_pipeline(StandardScaler(), LogisticRegression(C=0.1, max_iter=500, random_state=7))
    elif kind == 'boosted':
        estimator = HistGradientBoostingClassifier(
            max_iter=60, max_leaf_nodes=7, min_samples_leaf=24, learning_rate=0.06, random_state=7,
        )
    else:
        raise ValueError(f'Unknown model kind: {kind}')
    estimator.fit(train[FEATURES], train['target'].astype(int))
    return estimator


def scores(rows, probabilities):
    labels = rows['target'].astype(int)
    probabilities = np.asarray(probabilities)
    directions = probabilities > 0.5
    return {
        'accuracy': float(accuracy_score(labels, directions)),
        'balanced_accuracy': (
            float(balanced_accuracy_score(labels, directions)) if labels.nunique() == 2 else None
        ),
        'brier': float(brier_score_loss(labels, probabilities)),
        'coverage': 1.0,
        'rows': int(len(rows)),
    }


def train_and_score(train, validation, test):
    ranked = []
    for kind in ('logistic', 'boosted'):
        estimator = fitted(kind, train)
        ranked.append((kind, estimator, scores(validation, estimator.predict_proba(validation[FEATURES])[:, 1])))
    selected, estimator, _ = min(ranked, key=lambda row: row[2]['brier'])
    return selected, estimator, {
        'validation_candidates': {kind: metric for kind, _, metric in ranked},
        'holdout': scores(test, estimator.predict_proba(test[FEATURES])[:, 1]),
        'holdout_baseline': scores(test, test['baseline_up']),
        'holdout_start': str(test.index[0]),
        'holdout_end': str(test['target_date'].iloc[-1]),
    }


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f'.{path.name}.{uuid4().hex}.tmp')
    temporary.write_text(json.dumps(data, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def tracked_model(directory, estimator, kind, train, bars, metrics, purpose, lineage=None):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    tracking_db = directory / 'mlflow.db'
    mlflow.set_tracking_uri(f'sqlite:///{tracking_db.resolve().as_posix()}')
    experiment_name = 'nvda-market-intelligence'
    if mlflow.get_experiment_by_name(experiment_name) is None:
        mlflow.create_experiment(experiment_name, artifact_location=(directory / 'mlflow-artifacts').resolve().as_uri())
    mlflow.set_experiment(experiment_name)
    data_sha = canonical_hash(bars)
    cutoff = str(train['target_date'].iloc[-1])
    ref = train[DRIFT_FEATURES].tail(REFERENCE_WINDOW).to_dict(orient='list')
    with mlflow.start_run(run_name=purpose) as run:
        model_dir = directory / 'models' / run.info.run_id
        model_dir.mkdir(parents=True, exist_ok=False)
        model_file = model_dir / 'model.joblib'
        joblib.dump(estimator, model_file)
        sha = digest_bytes(model_file.read_bytes())
        manifest = {
            'model_version': f'nvda-{sha[:16]}', 'model_sha256': sha,
            'model_path': 'model.joblib', 'trained_through': cutoff,
            'data_sha256': data_sha, 'dataset_revision': lineage or {'kind': 'replay', 'snapshot_sha256': data_sha},
            'training_rows': len(train), 'mlflow_run_id': run.info.run_id,
            'features': FEATURES, 'model_family': kind, 'metrics': metrics,
            'drift_reference': ref,
        }
        atomic_json(model_dir / 'manifest.json', manifest)
        mlflow.log_params({'model_family': kind, 'purpose': purpose, 'data_sha256': data_sha,
                           'trained_through': cutoff, 'training_rows': len(train),
                           'feature_set': ','.join(FEATURES)})
        for group, values in metrics.items():
            if isinstance(values, dict):
                mlflow.log_metrics({f'{group}_{key}': value for key, value in values.items()
                                    if isinstance(value, (int, float))})
                for child, submetrics in values.items():
                    if isinstance(submetrics, dict):
                        mlflow.log_metrics({f'{group}_{child}_{key}': value for key, value in submetrics.items()
                                            if isinstance(value, (int, float))})
        mlflow.log_artifact(str(model_file))
        mlflow.log_artifact(str(model_dir / 'manifest.json'))
    return model_dir / 'manifest.json', manifest


def bootstrap(directory, bars, purpose, lineage=None):
    frame = labeled(feature_frame(bars))
    if len(frame) < 160:
        raise ValueError('Bootstrap requires at least 160 causally labeled feature rows')
    val_start = frame.index[int(len(frame) * 0.65)]
    test_start = frame.index[int(len(frame) * 0.80)]
    train = frame[frame['target_date'] < val_start]
    validation = frame[(frame.index >= val_start) & (frame['target_date'] < test_start)]
    test = frame[frame.index >= test_start]
    family, estimator, metrics = train_and_score(train, validation, test)
    metrics['split'] = {'fit_label_cutoff': str(train['target_date'].iloc[-1]),
                        'validation_start': str(val_start), 'holdout_start': str(test_start)}
    return tracked_model(directory, estimator, family, train, bars, metrics, purpose, lineage)


def load_manifest(path):
    path = Path(path)
    manifest = json.loads(path.read_text(encoding='utf-8'))
    model_file = path.parent / 'model.joblib'
    if manifest['features'] != FEATURES or digest_bytes(model_file.read_bytes()) != manifest['model_sha256']:
        raise ValueError('Model artifact or feature schema does not match its manifest')
    return manifest, joblib.load(model_file)


def drift(frame, manifest, performance):
    assessments = {}
    for field in DRIFT_FEATURES:
        current = frame[field].dropna().tail(MONITOR_WINDOW)
        reference = manifest['drift_reference'][field]
        if len(current) < MONITOR_WINDOW or len(reference) < 60:
            assessments[field] = {'current_rows': len(current), 'reference_rows': len(reference), 'flag': False}
            continue
        result = ks_2samp(reference, current, method='auto')
        assessments[field] = {'statistic': float(result.statistic), 'p_value': float(result.pvalue),
                              'current_rows': len(current), 'reference_rows': len(reference),
                              'flag': bool(result.statistic >= DRIFT_KS and result.pvalue <= DRIFT_P)}
    features_flagged = sum(item['flag'] for item in assessments.values())
    performance_alert = bool(performance and performance['rows'] >= 24 and
                             performance['brier'] > performance['baseline_brier'] + 0.04)
    return features_flagged >= 2 or performance_alert, {
        'features': assessments, 'ks_threshold': DRIFT_KS, 'p_threshold': DRIFT_P,
        'minimum_flagged_features': 2, 'window': MONITOR_WINDOW, 'performance': performance,
        'performance_minimum_rows': 24, 'performance_brier_gap': 0.04, 'performance_alert': performance_alert,
    }


def candidate_inputs(bars, incumbent):
    frame = labeled(feature_frame(bars))
    new = frame[frame.index >= incumbent['trained_through']]
    if len(new) < MIN_ADAPT_EVAL:
        return None
    evaluation = new.tail(MAX_ADAPT_EVAL)
    train = frame[frame['target_date'] < evaluation.index[0]]
    if len(train) < MIN_ADAPT_TRAIN or evaluation['target'].nunique() < 2 or train['target'].nunique() < 2:
        return None
    return train, evaluation


def quality_gate(candidate, incumbent, baseline):
    return (candidate['brier'] <= incumbent['brier'] - 0.002
            and candidate['brier'] <= baseline['brier'] + 0.025
            and candidate['balanced_accuracy'] >= 0.48)


def adapt(directory, bars, train, evaluation, incumbent):
    estimator = fitted('logistic', train)
    new = scores(evaluation, estimator.predict_proba(evaluation[FEATURES])[:, 1])
    old = scores(evaluation, incumbent.predict_proba(evaluation[FEATURES])[:, 1])
    baseline = scores(evaluation, evaluation['baseline_up'])
    accepted = quality_gate(new, old, baseline)
    metrics = {'candidate': new, 'incumbent': old, 'baseline': baseline,
               'gate': {'required_brier_improvement': 0.002, 'max_baseline_brier_gap': 0.025,
                        'min_balanced_accuracy': 0.48, 'accepted': accepted},
               'evaluation_start': str(evaluation.index[0]), 'evaluation_end': str(evaluation['target_date'].iloc[-1])}
    path, manifest = tracked_model(directory, estimator, 'logistic', train, bars, metrics, 'drift-retraining')
    return accepted, path, manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--directory', type=Path, default=Path('runtime/experiments'))
    parser.add_argument('--stage', default='development')
    parser.add_argument('--dvc', type=Path)
    args = parser.parse_args()
    lineage = None
    if args.dvc:
        lineage = {'kind': 'dvc', 'pointer_path': args.dvc.as_posix(),
                   'pointer_sha256': digest_bytes(args.dvc.read_bytes()),
                   'csv_sha256': digest_bytes(args.dataset.read_bytes()),
                   'pointer_contents': args.dvc.read_text(encoding='utf-8')}
    path, manifest = bootstrap(args.directory, read_csv(args.dataset), args.stage, lineage)
    print(json.dumps({'manifest': path.as_posix(), 'model': manifest['model_version'],
                      'run': manifest['mlflow_run_id'], 'metrics': manifest['metrics']}, indent=2))


if __name__ == '__main__':
    main()
