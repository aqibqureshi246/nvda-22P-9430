import asyncio
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
import math
import os
from pathlib import Path

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.config import Settings
from src.data import canonical_hash, read_csv, validate
from src.ml import DRIFT_FEATURES, FEATURES, drift, feature_frame, fitted, labeled, load_manifest, tracked_model
from src.replay import Agent, SnapshotMismatch
from src.store import utc_now

DEVELOPMENT = Path(os.getenv('NVDA_TEST_DATASET', 'data/nvda.csv'))
BOOTSTRAP = Path('evidence/models/changed/manifest.json').resolve()


def config(tmp_path, mode='replay', manifest=BOOTSTRAP):
    return Settings(mode, '22P-9430', 'fixture-session', 'http://mock', 'fixture-token',
                    0.02, 750, tmp_path / 'evidence', DEVELOPMENT, manifest, tmp_path / 'state')


def bars_fixture(count=200):
    day = date(2019, 1, 1)
    bars = []
    close = 100.0
    while len(bars) < count:
        if day.weekday() < 5:
            opening = close
            close *= 1.04 if len(bars) % 2 == 0 else 0.965
            bars.append({'date': day.isoformat(), 'open': opening, 'close': close,
                         'low': min(opening, close) * 0.99, 'high': max(opening, close) * 1.01,
                         'volume': 20000 if len(bars) % 2 == 0 else 80000})
        day += timedelta(days=1)
    return bars


@pytest.mark.parametrize('corrupt', [
    lambda rows: rows[1].update(date=rows[0]['date']),
    lambda rows: rows[1].update(close=None),
    lambda rows: rows[1].update(high=-1),
    lambda rows: rows[1].update(volume=-8),
    lambda rows: rows[1].update(volume=0.25),
    lambda rows: rows[1].update(volume=True),
    lambda rows: rows[1].update(open=float('inf')),
])
def test_bad_market_rows(corrupt):
    rows = bars_fixture(3)
    corrupt(rows)
    with pytest.raises(ValueError):
        validate(rows)


def test_canonical_hash_and_causality():
    bars = bars_fixture(50)
    full = feature_frame(bars)
    partial = feature_frame(bars[:40])
    np.testing.assert_allclose(full[FEATURES].iloc[:40], partial[FEATURES], equal_nan=True)
    np.testing.assert_allclose(full['baseline_up'].iloc[:40], partial['baseline_up'])
    assert math.isnan(partial.iloc[-1]['target'])
    assert partial.iloc[-2]['target_date'] == bars[39]['date']
    assert partial.iloc[-2]['target'] == int(bars[39]['close'] > bars[38]['close'])
    expected = json.dumps(bars, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    assert canonical_hash(list(reversed(bars))) == hashlib.sha256(expected).hexdigest()
    assert validate([{**bars[0], 'volume': 0}])


def test_development_lineage_and_model_is_loadable():
    rows = read_csv(DEVELOPMENT)
    manifest, estimator = load_manifest(BOOTSTRAP)
    assert len(rows) == 1259
    assert canonical_hash(rows) == manifest['data_sha256']
    assert manifest['trained_through'] < manifest['metrics']['split']['validation_start']
    p = estimator.predict_proba(feature_frame(rows)[FEATURES].tail(1))[0, 1]
    assert 0 <= p <= 1


class ReplayFixture:
    def __init__(self, bars):
        self.bars = bars
        self.phase = 'OPEN'
        self.event = 'evt-a'
        self.dropped = False
        self.drop_first = False
        self.throttle_first = False
        self.mismatch = False
        self.requests = []
        self.accepted = {}
        self.operational = {}
        self.next_session = (date.fromisoformat(bars[-1]['date']) + timedelta(days=1)).isoformat()

    def __call__(self, request):
        assert request.headers['Authorization'] == 'Bearer fixture-token'
        current = self.bars[-1]['date']
        identity = {'session_id': 'fixture-session', 'event_id': self.event, 'as_of': current}
        if request.url.path == '/v1/session':
            return httpx.Response(200, json={
                **identity, 'symbol': 'NVDA', 'mode': 'REPLAY', 'phase': self.phase,
                'deadline_utc': (utc_now() + timedelta(seconds=45)).isoformat(), 'poll_seconds': 0.02,
                'next_session': self.next_session,
            })
        if request.url.path == '/v1/bars':
            assert request.url.params['limit'] == '750'
            return httpx.Response(200, json={**identity, 'bars': self.bars,
                                            'event_id': 'different-event' if self.mismatch else self.event})
        payload = json.loads(request.content)
        assert request.headers['Content-Type'] == 'application/json'
        expected = self.accepted if request.url.path == '/v1/predictions' else self.operational
        if expected is self.accepted and self.throttle_first:
            self.throttle_first = False
            self.requests.append(request.content)
            return httpx.Response(429, headers={'Retry-After': '60'})
        key = payload['event_id'] if expected is self.accepted else payload['evidence_id']
        duplicated = key in expected
        if duplicated:
            assert expected[key] == request.content
        expected[key] = request.content
        if expected is self.accepted:
            self.requests.append(request.content)
            if self.drop_first and not self.dropped:
                self.dropped = True
                raise httpx.ReadTimeout('Fixture dropped an accepted response', request=request)
        return httpx.Response(200 if duplicated else 201,
                              json={'receipt_id': f'receipt-{key}', 'status': 'ACCEPTED',
                                    'accepted_at': utc_now().isoformat()})


def test_replay_exact_retry_after_restart(tmp_path):
    async def scenario():
        settings = config(tmp_path)
        history = read_csv(DEVELOPMENT)[-120:]
        fixture = ReplayFixture(history)
        fixture.drop_first = True
        async with httpx.AsyncClient(base_url='http://mock', transport=httpx.MockTransport(fixture),
                                     headers={'Authorization': 'Bearer fixture-token'}) as client:
            agent = Agent(settings)
            agent.client = client
            await agent.tick()
            assert agent.store.decision('evt-a')['receipt'] is None
            assert len(fixture.requests) == 1
            await asyncio.sleep(0.04)
            fixture.phase = 'CLOSED'
            agent = Agent(settings)
            agent.client = client
            await agent.tick()
            await agent.tick()
        assert len(fixture.requests) == 2 and fixture.requests[0] == fixture.requests[1]
        payload = json.loads(fixture.requests[0])
        assert payload['event_id'] == 'evt-a' and payload['status'] == 'PREDICTED'
        assert payload['target_date'] == fixture.next_session
        assert payload['trained_through'] <= payload['as_of']
        assert len(payload['model_sha256']) == 64 and payload['data_sha256'] == canonical_hash(history)
        assert payload['direction'] == ('UP' if payload['probability_up'] > 0.5 else 'DOWN')
        assert agent.store.last_receipt() == 'receipt-evt-a'
        attempts = [json.loads(line) for line in (settings.evidence / 'predictions.jsonl').read_text().splitlines()]
        assert [row['http_status'] for row in attempts] == [None, 200]
        assert any(json.loads(item)['action'] == 'DRIFT_CHECK' for item in fixture.operational.values())

    asyncio.run(scenario())


def test_reject_stale_then_abstain_and_store_bad_snapshot(tmp_path):
    async def scenario():
        settings = config(tmp_path)
        good = read_csv(DEVELOPMENT)[-35:]
        fixture = ReplayFixture(deepcopy(good))
        fixture.mismatch = True
        async with httpx.AsyncClient(base_url='http://mock', transport=httpx.MockTransport(fixture),
                                     headers={'Authorization': 'Bearer fixture-token'}) as client:
            agent = Agent(settings)
            agent.client = client
            with pytest.raises(SnapshotMismatch):
                await agent.tick()
            assert not fixture.accepted
            fixture.mismatch = False
            fixture.bars[-1]['close'] = None
            await agent.tick()
        payload = json.loads(fixture.requests[0])
        assert payload['status'] == 'ABSTAINED' and payload['reason_code'] == 'INVALID_DATA'
        assert payload['direction'] is None and payload['probability_up'] is None
        assert payload['data_sha256'] == canonical_hash(fixture.bars)
        assert len(list((settings.evidence / 'snapshots').glob('*.json'))) == 2
        evidence = [json.loads(item) for item in fixture.operational.values()]
        assert {item['action'] for item in evidence} == {'VALIDATE', 'DRIFT_CHECK'}

    asyncio.run(scenario())


def test_measured_candidate_promotion_and_rejection(tmp_path):
    async def scenario():
        bars = bars_fixture(240)
        frame = labeled(feature_frame(bars))
        evaluate = frame.tail(25)
        train = frame[frame['target_date'] < evaluate.index[0]]
        inverted = fitted('logistic', train.assign(target=1 - train['target']))
        old_path, old = tracked_model(tmp_path / 'incumbents', inverted, 'logistic',
                                      train, bars, {}, 'fixture-inverted-incumbent')
        settings = config(tmp_path, manifest=old_path)
        agent = Agent(settings)
        flag, report = drift(frame, {'drift_reference': {key: [0.0] * 120 for key in DRIFT_FEATURES}}, None)
        assert flag
        agent.request_training('drift-trigger', report, bars)
        agent.save_visible(bars[:100])
        agent.start_training_if_ready()
        assert agent.store.get('training_pending')['blocked']
        agent.save_visible(bars)
        agent.start_training_if_ready()
        await agent.training
        promoted = agent.manifest
        assert promoted['model_version'] != old['model_version']
        assert Agent(settings).manifest['model_version'] == promoted['model_version']
        agent.request_training('next-drift-trigger', report, bars)
        agent.start_training_if_ready()
        await agent.training
        assert agent.manifest['model_version'] == promoted['model_version']
        assert json.loads(agent.pointer.read_text())['previous'] == str(old_path.resolve())
        records = [json.loads(line) for line in (settings.evidence / 'agent_events.jsonl').read_text().splitlines()]
        assert {'BLOCKED_INSUFFICIENT_SAFE_LABELS', 'SERVING', 'INCUMBENT_RETAINED'} <= {
            event['outcome'] for event in records
        }

    asyncio.run(scenario())


def test_open_event_triggers_drift_retraining_and_central_evidence(tmp_path):
    async def scenario():
        settings = config(tmp_path)
        fixture = ReplayFixture(bars_fixture(100))
        agent = Agent(settings)
        agent.manifest['drift_reference'] = {key: [0.0] * 120 for key in DRIFT_FEATURES}
        async with httpx.AsyncClient(
            base_url='http://mock', transport=httpx.MockTransport(fixture),
            headers={'Authorization': 'Bearer fixture-token'},
        ) as client:
            agent.client = client
            await agent.tick()

        assert json.loads(fixture.accepted['evt-a'])['drift_detected']
        assert agent.store.get('training_pending')['blocked']
        events = [json.loads(row) for row in fixture.operational.values()]
        detected = next(row for row in events if row['action'] == 'DRIFT_CHECK')
        requested = next(row for row in events if row['action'] == 'RETRAIN_REQUESTED')
        assert detected['outcome'] == 'DETECTED'
        assert requested['details']['drift_check_evidence_id'] == detected['evidence_id']
        assert requested['event_id'] == detected['event_id'] == 'evt-a'

    asyncio.run(scenario())


def test_rate_limit_survives_restart(tmp_path):
    async def scenario():
        settings = config(tmp_path)
        fixture = ReplayFixture(read_csv(DEVELOPMENT)[-40:])
        fixture.throttle_first = True
        async with httpx.AsyncClient(base_url='http://mock', transport=httpx.MockTransport(fixture),
                                     headers={'Authorization': 'Bearer fixture-token'}) as client:
            agent = Agent(settings)
            agent.client = client
            await agent.tick()
            agent = Agent(settings)
            agent.client = client
            await agent.tick()
            assert len(fixture.requests) == 1
            assert fixture.accepted == {}
            assert agent.store.decision('evt-a')['next_attempt']
            assert agent.store.latest_attempt() == json.loads(fixture.requests[0])

    asyncio.run(scenario())


def test_finished_settles_only_visible_labels(tmp_path):
    async def scenario():
        settings = config(tmp_path)
        full = read_csv(DEVELOPMENT)[-45:]
        fixture = ReplayFixture(full[:-1])
        fixture.next_session = full[-1]['date']
        async with httpx.AsyncClient(base_url='http://mock', transport=httpx.MockTransport(fixture),
                                     headers={'Authorization': 'Bearer fixture-token'}) as client:
            agent = Agent(settings)
            agent.client = client
            await agent.tick()
            assert agent.store.decision('evt-a')['outcome'] is None
            fixture.phase, fixture.event, fixture.bars = 'FINISHED', None, full
            await agent.tick()
            assert agent.store.decision('evt-a')['outcome'] == int(full[-1]['close'] > full[-2]['close'])
            assert agent.store.performance()['rows'] == 1
            assert len(fixture.requests) == 1

    asyncio.run(scenario())


def test_offline_starts_without_central_and_serves_metrics(tmp_path, monkeypatch):
    monkeypatch.setenv('STATE_PATH', str(tmp_path / 'state'))
    monkeypatch.setenv('EVIDENCE_PATH', str(tmp_path / 'evidence'))
    monkeypatch.setenv('BOOTSTRAP_MANIFEST', str(BOOTSTRAP))
    monkeypatch.setenv('DATA_MODE', 'offline')
    monkeypatch.setenv('MARKET_API_TOKEN', '')
    with TestClient(app) as client:
        assert app.state.agent.client is None
        assert client.get('/health').status_code == 200
        assert client.get('/ready').json()['ready']
        assert client.get('/prediction/latest').status_code == 404
        assert client.get('/agent/status').json()['state'] == 'OFFLINE'
        assert 'nvda_predictions_total{status="PREDICTED"} 0.0' in client.get('/metrics').text
