import asyncio
from contextlib import suppress
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
import json
import math
from pathlib import Path
from pickle import UnpicklingError
from time import perf_counter
from uuid import uuid4

import httpx

from src.data import canonical_hash, validate
from src.metrics import Metrics
from src.ml import FEATURES, adapt, atomic_json, candidate_inputs, drift, feature_frame, load_manifest
from src.store import Store, timestamp, utc_now

CENTRAL_ACTIONS = {'DRIFT_CHECK', 'RETRAIN_REQUESTED', 'TRAIN', 'QUALITY_CHECK', 'PROMOTE', 'REJECT'}


def parse_utc(value):
    if not isinstance(value, str):
        raise ValueError('Missing UTC deadline')
    instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if instant.tzinfo is None or instant.utcoffset() != timedelta(0):
        raise ValueError('Deadline must be UTC')
    return instant


def retry_wait(value, default):
    if not value:
        return default
    try:
        return max(0.25, float(value)) if math.isfinite(float(value)) else default
    except ValueError:
        try:
            return max(0.25, (parsedate_to_datetime(value) - utc_now()).total_seconds())
        except (TypeError, ValueError):
            return default


class MarketFailure(Exception):
    def __init__(self, code, retry=None):
        self.code = code
        self.retry = retry
        super().__init__(f'Market request failed ({code})')


class SnapshotMismatch(ValueError):
    pass


class Agent:
    def __init__(self, config):
        self.config = config
        self.store = Store(config.state, config.evidence, config.roll_no, config.session_id)
        self.metrics = Metrics()
        self.state = 'OFFLINE' if config.mode == 'offline' else 'WAITING'
        self.last_action = self.store.get('last_action')
        self.last_event = self.store.get('last_event')
        self.flag = self.store.get('drift_latched', False)
        self.metrics.drift.set(int(self.flag))
        self.pointer = config.state / f'{self.store.db.stem}-serving.json'
        self.manifest, self.model = None, None
        self.training = None
        self.visible_path = config.state / f'{self.store.db.stem}-visible.json'
        self.valid_bars = None
        if self.visible_path.exists():
            self.valid_bars = validate(json.loads(self.visible_path.read_text(encoding='utf-8')))
        self.client = None
        self.phase = None
        self.evidence_cutoff = None
        self.load_model()

    def emit(self, action, outcome, event=None, details=None, centralized=None):
        self.last_action = action
        self.store.set('last_action', action)
        payload = {
            'schema_version': '1.0', 'roll_no': self.config.roll_no, 'session_id': self.config.session_id,
            'event_id': event, 'evidence_id': uuid4().hex, 'timestamp_utc': timestamp(), 'action': action,
            'outcome': outcome, 'model_version': self.manifest['model_version'] if self.manifest else None,
            'details': details or {},
        }
        send = action in CENTRAL_ACTIONS if centralized is None else centralized
        self.store.agent_log(payload, central=self.config.mode == 'replay' and send)
        return payload['evidence_id']

    def load_model(self):
        candidates = []
        if self.pointer.exists():
            try:
                pointer = json.loads(self.pointer.read_text(encoding='utf-8'))
                candidates.extend(Path(value) for value in (pointer.get('current'), pointer.get('previous')) if value)
            except (ValueError, OSError, TypeError):
                self.emit('ERROR', 'SERVING_POINTER_INVALID')
        candidates.append(self.config.bootstrap_manifest)
        for index, path in enumerate(candidates):
            try:
                manifest, estimator = load_manifest(path)
            except (OSError, ValueError, ImportError, KeyError, EOFError, UnpicklingError):
                self.emit('ERROR', 'MODEL_LOAD_FAILED', details={'artifact': path.name})
                continue
            self.manifest, self.model, self.active_path = manifest, estimator, path.resolve()
            self.metrics.ready.set(1)
            if index:
                atomic_json(self.pointer, {'current': str(self.active_path), 'previous': None})
                self.emit('PROMOTE', 'FALLBACK_LOADED', details={'sha256': manifest['model_sha256'],
                                                               'serving_version': manifest['model_version']})
            return

    async def get(self, path, params=None):
        try:
            response = await self.client.get(path, params=params)
        except httpx.RequestError as exc:
            raise MarketFailure('transport', self.config.poll_seconds) from exc
        if response.status_code != 200:
            raise MarketFailure(response.status_code, retry_wait(response.headers.get('Retry-After'),
                                                                  self.config.poll_seconds))
        return response

    async def submit_row(self, row, evidence=False, deadline=None):
        delay = min(4.0, (deadline - utc_now()).total_seconds()) if deadline else 4.0
        if delay <= 0:
            return
        table = 'outbox' if evidence else 'decisions'
        path = '/v1/agent-events' if evidence else '/v1/predictions'
        receipt, status, error, terminal, retry_at = None, None, None, False, None
        if not evidence:
            self.store.mark_sending(row['event'])
        try:
            async with asyncio.timeout(delay):
                response = await self.client.post(path, content=row['payload'].encode(),
                                                  headers={'Content-Type': 'application/json'})
            status = response.status_code
            if status in {200, 201}:
                try:
                    data = response.json()
                    if (not isinstance(data, dict) or data.get('status') != 'ACCEPTED'
                            or not isinstance(data.get('receipt_id'), str) or not data['receipt_id']):
                        raise ValueError('Invalid receipt')
                    parse_utc(data.get('accepted_at'))
                    receipt = data
                except ValueError:
                    error = 'INVALID_RECEIPT'
            else:
                error = f'HTTP_{status}'
                terminal = status not in {408, 425, 429, 500, 502, 503, 504}
                if not terminal:
                    seconds = retry_wait(response.headers.get('Retry-After'), self.config.poll_seconds)
                    retry_at = (utc_now() + timedelta(seconds=seconds)).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
        except (TimeoutError, httpx.RequestError):
            error = 'TRANSPORT_ERROR'
        if error and retry_at is None and not terminal:
            retry_at = (utc_now() + timedelta(seconds=self.config.poll_seconds)).isoformat(
                timespec='milliseconds').replace('+00:00', 'Z')
        self.store.attempt(table, row, status, receipt, error, retry_at, terminal)
        if not evidence:
            payload = json.loads(row['payload'])
            if receipt:
                self.metrics.accepted.labels(payload['status']).inc()
            else:
                self.metrics.failed_posts.inc()
            self.emit('SUBMIT', 'ACCEPTED' if receipt else 'FAILED', payload['event_id'],
                      {'http_status': status, 'error': error, 'receipt_id': receipt.get('receipt_id') if receipt else None})

    async def snapshot(self, session):
        response = await self.get('/v1/bars', {'limit': self.config.bars_limit})
        event = session.get('event_id')
        archived = self.store.archive(response.content, event)
        self.emit('FETCH', 'RECEIVED', event, archived)
        canonical = None
        try:
            body = response.json()
            if not isinstance(body, dict):
                raise ValueError('Snapshot body is not an object')
            keys = ('session_id', 'event_id', 'as_of')
            if any(key not in body or body[key] != session.get(key) for key in keys):
                raise SnapshotMismatch('Snapshot identity differs from the polled event')
            bars = body.get('bars')
            canonical = canonical_hash(bars)
            validate(bars, session.get('as_of'))
        except SnapshotMismatch:
            self.emit('FETCH', 'STALE_SNAPSHOT', event, archived)
            raise
        except (ValueError, TypeError, OverflowError) as exc:
            self.metrics.invalid.inc()
            self.emit('VALIDATE', 'INVALID_DATA', event, {**archived, 'error': str(exc)}, centralized=True)
            return None, canonical
        self.emit('VALIDATE', 'PASSED', event, {'rows': len(bars), 'data_sha256': canonical})
        return bars, canonical

    def settle(self, bars):
        self.store.settle(bars)
        measured = self.store.performance()
        if measured:
            self.metrics.matured.set(measured['rows'])
            if measured['rows']:
                self.metrics.brier.set(measured['brier'])
        return measured

    def save_visible(self, bars):
        atomic_json(self.visible_path, bars)
        self.valid_bars = bars

    def envelope(self, session, data_sha, flag, probability, reason):
        manifest = self.manifest or {}
        return {
            'schema_version': '1.0', 'roll_no': self.config.roll_no, 'session_id': self.config.session_id,
            'event_id': session['event_id'], 'symbol': 'NVDA', 'as_of': session['as_of'],
            'target_date': session['next_session'], 'status': 'PREDICTED' if probability is not None else 'ABSTAINED',
            'direction': ('UP' if probability > 0.5 else 'DOWN') if probability is not None else None,
            'probability_up': probability, 'model_version': manifest.get('model_version'),
            'model_sha256': manifest.get('model_sha256'), 'trained_through': manifest.get('trained_through'),
            'data_sha256': data_sha, 'drift_detected': flag, 'reason_code': reason,
        }

    def request_training(self, event, details, bars):
        if self.store.get('training_pending'):
            return
        reference = self.emit('RETRAIN_REQUESTED', 'QUEUED', event, details)
        self.store.set('training_pending', {'event': event, 'trigger_evidence_id': reference,
                                            'incumbent': self.manifest['model_version'],
                                            'data_sha256': canonical_hash(bars), 'blocked': False})

    async def process_open(self, session):
        event = session['event_id']
        existing = self.store.decision(event)
        if existing:
            return
        deadline = parse_utc(session['deadline_utc'])
        if utc_now() >= deadline:
            return
        started = perf_counter()
        bars, data_sha = await self.snapshot(session)
        performance = self.settle(bars) if bars is not None else self.store.performance()
        probability = None
        baseline = None
        reason = 'INVALID_DATA'
        flag = bool(self.flag)
        cut = bool(self.manifest and self.manifest['trained_through'] <= session['as_of'])
        if bars is not None:
            self.save_visible(bars)
            features = feature_frame(bars)
            if cut:
                old_flag = bool(self.store.get('drift_latched', False))
                flag, report = drift(features, self.manifest, performance)
                self.store.set('drift_latched', flag)
                self.flag = flag
                self.metrics.drift.set(int(flag))
                drift_id = self.emit('DRIFT_CHECK', 'DETECTED' if flag else 'CLEAR', event, report)
                if flag and not old_flag:
                    self.request_training(event, {'drift_check_evidence_id': drift_id, **report}, bars)
            else:
                self.emit('DRIFT_CHECK', 'MODEL_UNAVAILABLE', event,
                          {'reason': 'No verified model trained through as_of'})
            latest = features.iloc[[-1]]
            if not cut:
                reason = 'MODEL_UNAVAILABLE'
            elif latest[FEATURES].isna().any(axis=None):
                reason = 'INSUFFICIENT_DATA'
            else:
                p = float(self.model.predict_proba(latest[FEATURES])[0, 1])
                if math.isfinite(p) and 0 <= p <= 1:
                    probability, baseline, reason = p, float(latest['baseline_up'].iloc[0]), 'OK'
                else:
                    reason = 'MODEL_UNAVAILABLE'
        else:
            self.emit('DRIFT_CHECK', 'SKIPPED_INVALID_DATA', event, {'reason': 'Unsafe market snapshot'})
        payload = self.envelope(session, data_sha, flag, probability, reason)
        if not cut:
            for key in ('model_version', 'model_sha256', 'trained_through'):
                payload[key] = None
        if utc_now() < deadline:
            self.store.save_decision(payload, session['deadline_utc'], baseline)
            self.emit('PREDICT' if probability is not None else 'ABSTAIN', reason, event,
                      {'data_sha256': data_sha, 'duration_seconds': perf_counter() - started})
            self.metrics.latency.observe(perf_counter() - started)
        else:
            self.emit('ERROR', 'DEADLINE_ELAPSED', event, {'data_sha256': data_sha})

    async def train(self, pending, bars, train, evaluation):
        event = pending['event']
        details = {**pending, 'data_sha256': canonical_hash(bars),
                   'label_cutoff': str(train['target_date'].iloc[-1])}
        self.emit('TRAIN', 'STARTED', event, details)
        try:
            accepted, path, manifest = await asyncio.to_thread(
                adapt, self.config.state / 'experiments', bars, train, evaluation, self.model)
            self.emit('TRAIN', 'FINISHED', event, {**details, 'run_id': manifest['mlflow_run_id'],
                                                   'candidate_version': manifest['model_version']})
            self.emit('QUALITY_CHECK', 'PASSED' if accepted else 'FAILED', event, manifest['metrics'])
            if accepted:
                verified, model = load_manifest(path)
                previous = self.manifest
                atomic_json(self.pointer, {'current': str(path.resolve()), 'previous': str(self.active_path)})
                self.manifest, self.model, self.active_path = verified, model, path.resolve()
                self.metrics.retrains.labels('promoted').inc()
                self.store.set('drift_latched', False)
                self.flag = False
                self.metrics.drift.set(0)
                self.emit('PROMOTE', 'SERVING', event, {
                    'old_version': previous['model_version'], 'old_sha256': previous['model_sha256'],
                    'new_version': verified['model_version'], 'new_sha256': verified['model_sha256'],
                    'serving_version': self.manifest['model_version'],
                    'artifact': str(path.relative_to(self.config.state)),
                })
            else:
                self.metrics.retrains.labels('rejected').inc()
                self.emit('REJECT', 'INCUMBENT_RETAINED', event, manifest['metrics'])
        except Exception as exc:
            self.metrics.retrains.labels('failed').inc()
            self.emit('TRAIN', 'FAILED', event, {**details, 'error_type': type(exc).__name__})
        self.store.set('training_pending', None)

    def start_training_if_ready(self):
        pending = self.store.get('training_pending')
        if not pending or not self.valid_bars or not self.manifest:
            return
        if self.training and not self.training.done():
            return
        if pending['incumbent'] != self.manifest['model_version']:
            self.emit('PROMOTE', 'SERVING_AFTER_RESTART', pending['event'],
                      {'old_version': pending['incumbent'], 'new_version': self.manifest['model_version'],
                       'new_sha256': self.manifest['model_sha256'], 'serving_version': self.manifest['model_version']})
            self.store.set('training_pending', None)
            return
        inputs = candidate_inputs(self.valid_bars, self.manifest)
        if inputs is None:
            if not pending['blocked']:
                self.emit('TRAIN', 'BLOCKED_INSUFFICIENT_SAFE_LABELS', pending['event'], pending)
                pending['blocked'] = True
                self.store.set('training_pending', pending)
            return
        self.training = asyncio.create_task(self.train(pending, self.valid_bars, *inputs))

    def validate_session(self, session):
        if (not isinstance(session, dict) or session.get('session_id') != self.config.session_id
                or session.get('symbol') != 'NVDA' or session.get('mode') != 'REPLAY'
                or session.get('phase') not in {'WAITING', 'OPEN', 'CLOSED', 'FINISHED'}):
            raise ValueError('Unexpected replay identity or phase')
        if session['phase'] == 'OPEN':
            if not isinstance(session.get('event_id'), str) or not session['event_id']:
                raise ValueError('OPEN event lacks event ID')
            current = date.fromisoformat(session['as_of'])
            target = date.fromisoformat(session['next_session'])
            if current.isoformat() != session['as_of'] or target.isoformat() != session['next_session'] or target <= current:
                raise ValueError('Invalid OPEN event dates')
            parse_utc(session['deadline_utc'])

    async def flush_evidence(self, budget):
        deadline = utc_now() + timedelta(seconds=budget)
        if self.evidence_cutoff:
            deadline = min(deadline, self.evidence_cutoff)
        for row in self.store.pending_evidence():
            if utc_now() >= deadline:
                break
            await self.submit_row(row, evidence=True, deadline=deadline)
        self.metrics.pending.set(self.store.pending_count())

    async def tick(self):
        poll = self.config.poll_seconds
        response = await self.get('/v1/session')
        session = response.json()
        self.validate_session(session)
        phase, event = session['phase'], session.get('event_id')
        self.state = phase
        if event:
            self.last_event = event
            self.store.set('last_event', event)
        if session.get('evidence_deadline_utc'):
            self.evidence_cutoff = parse_utc(session['evidence_deadline_utc'])
        advertised = session.get('poll_seconds')
        if isinstance(advertised, (float, int)) and not isinstance(advertised, bool) and 0 < advertised <= 300:
            poll = float(advertised)
        if phase == 'OPEN':
            await self.process_open(session)
        for row in self.store.pending_predictions(event):
            if phase == 'OPEN' and row['event'] == event and utc_now() < parse_utc(row['deadline']):
                await self.submit_row(row, deadline=parse_utc(row['deadline']))
            elif phase != 'WAITING':
                if row['sent']:
                    # These immutable payloads were attempted while OPEN. Retry only for a lost receipt.
                    await self.submit_row(row)
                else:
                    self.store.close_prediction(row['event'])
        if phase == 'FINISHED':
            bars, _ = await self.snapshot(session)
            if bars:
                self.save_visible(bars)
                self.settle(bars)
            if self.evidence_cutoff is None:
                self.evidence_cutoff = utc_now() + timedelta(minutes=10)
        self.phase = phase
        self.start_training_if_ready()
        await self.flush_evidence(min(2.0, max(0.25, poll / 2)))
        return poll

    async def run(self, transport=None):
        if self.config.mode != 'replay':
            return
        headers = {'Authorization': f'Bearer {self.config.market_token}'} if self.config.market_token else {}
        async with httpx.AsyncClient(base_url=self.config.market_url, headers=headers,
                                     timeout=5, transport=transport) as self.client:
            while True:
                try:
                    if self.phase == 'FINISHED':
                        if self.evidence_cutoff and utc_now() >= self.evidence_cutoff:
                            self.state = 'COMPLETE'
                            break
                        if (not self.store.pending_count() and not (self.training and not self.training.done())):
                            self.state = 'COMPLETE'
                            break
                        await self.flush_evidence(4)
                        await asyncio.sleep(self.config.poll_seconds)
                        continue
                    await asyncio.sleep(await self.tick())
                except SnapshotMismatch:
                    await asyncio.sleep(min(1, self.config.poll_seconds))
                except MarketFailure as exc:
                    self.state = 'AUTH_ERROR' if exc.code in {401, 403} else 'WAITING_RETRY'
                    self.emit('ERROR', self.state, self.last_event, {'http_status': exc.code})
                    await asyncio.sleep(max(15, exc.retry or 0) if self.state == 'AUTH_ERROR'
                                        else exc.retry or self.config.poll_seconds)
                except (ValueError, TypeError, KeyError) as exc:
                    self.state = 'WAITING_RETRY'
                    self.emit('ERROR', 'INVALID_SERVER_RESPONSE', self.last_event, {'error_type': type(exc).__name__})
                    await asyncio.sleep(self.config.poll_seconds)

    async def stop(self, task):
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        if self.training and not self.training.done():
            self.training.cancel()
            with suppress(asyncio.CancelledError):
                await self.training
