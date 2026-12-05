from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from src.data import digest_bytes


def utc_now():
    return datetime.now(timezone.utc)


def timestamp():
    return utc_now().isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


class Store:
    def __init__(self, state, evidence, roll_no, session_id):
        self.evidence = Path(evidence)
        self.evidence.mkdir(parents=True, exist_ok=True)
        state = Path(state)
        state.mkdir(parents=True, exist_ok=True)
        identity = digest_bytes(encoded([roll_no, session_id]).encode())[:20]
        self.db = state / f'{identity}.sqlite'
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript("""
                CREATE TABLE IF NOT EXISTS decisions (
                    event TEXT PRIMARY KEY, payload TEXT NOT NULL, deadline TEXT NOT NULL,
                    receipt TEXT, stopped INTEGER NOT NULL DEFAULT 0,
                    baseline REAL, outcome INTEGER, next_attempt TEXT,
                    sent INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, receipt TEXT,
                    stopped INTEGER NOT NULL DEFAULT 0, next_attempt TEXT
                );
                CREATE TABLE IF NOT EXISTS records (
                    id INTEGER PRIMARY KEY, stream TEXT NOT NULL, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            if 'sent' not in {column['name'] for column in db.execute('PRAGMA table_info(decisions)')}:
                db.execute('ALTER TABLE decisions ADD COLUMN sent INTEGER NOT NULL DEFAULT 0')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.db, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, key, default=None):
        with self.connection() as db:
            row = db.execute('SELECT value FROM state WHERE key=?', (key,)).fetchone()
        return json.loads(row['value']) if row else default

    def set(self, key, value):
        with self.connection() as db:
            db.execute('INSERT INTO state VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                       (key, encoded(value)))

    def decision(self, event):
        with self.connection() as db:
            return db.execute('SELECT * FROM decisions WHERE event=?', (event,)).fetchone()

    def save_decision(self, payload, deadline, baseline=None):
        event = payload['event_id']
        with self.connection() as db:
            db.execute('INSERT OR IGNORE INTO decisions(event, payload, deadline, baseline) VALUES (?, ?, ?, ?)',
                       (event, encoded(payload), deadline, baseline))
        return self.decision(event)

    def pending_predictions(self, active_event):
        with self.connection() as db:
            return db.execute(
                '''SELECT * FROM decisions WHERE receipt IS NULL AND stopped=0
                   AND (next_attempt IS NULL OR next_attempt<=?)
                   ORDER BY event=? DESC, rowid LIMIT 8''', (timestamp(), active_event),
            ).fetchall()

    def pending_evidence(self, limit=20):
        with self.connection() as db:
            return db.execute(
                '''SELECT * FROM outbox WHERE receipt IS NULL AND stopped=0
                   AND (next_attempt IS NULL OR next_attempt<=?) ORDER BY rowid LIMIT ?''',
                (timestamp(), limit),
            ).fetchall()

    def pending_count(self):
        with self.connection() as db:
            return db.execute('SELECT COUNT(*) FROM outbox WHERE receipt IS NULL AND stopped=0').fetchone()[0]

    def agent_log(self, event, central=False):
        local = {key: value for key, value in event.items() if key not in {'schema_version', 'evidence_id'}}
        with self.connection() as db:
            db.execute('INSERT INTO records(stream, value) VALUES (?, ?)', ('agent_events', encoded(local)))
            if central:
                db.execute('INSERT INTO outbox(id, payload) VALUES (?, ?)', (event['evidence_id'], encoded(event)))
        self.export('agent_events')

    def attempt(self, table, row, code, receipt, error, retry_after=None, terminal=False):
        if table == 'decisions':
            key, stream = 'event', 'predictions'
        elif table == 'outbox':
            key, stream = 'id', 'agent_receipts'
        else:
            raise ValueError('Invalid delivery table')
        payload = json.loads(row['payload'])
        record = {'timestamp_utc': timestamp(), 'payload': payload, 'http_status': code,
                  'receipt': receipt, 'error': error}
        with self.connection() as db:
            if table == 'decisions':
                attempts = db.execute(
                    """SELECT count(*) FROM records WHERE stream=? AND json_extract(value,'$.event_id')=?""",
                    (stream, row[key]),
                ).fetchone()[0]
                record.update(roll_no=payload['roll_no'], session_id=payload['session_id'],
                              event_id=row[key], attempt_no=attempts + 1)
            db.execute('INSERT INTO records(stream, value) VALUES (?, ?)', (stream, encoded(record)))
            db.execute(f'UPDATE {table} SET receipt=?, stopped=?, next_attempt=? WHERE {key}=? AND receipt IS NULL',
                       (encoded(receipt) if receipt else None, int(terminal), retry_after, row[key]))
        self.export(stream)

    def close_prediction(self, event):
        with self.connection() as db:
            db.execute('UPDATE decisions SET stopped=1 WHERE event=? AND receipt IS NULL', (event,))

    def mark_sending(self, event):
        with self.connection() as db:
            db.execute('UPDATE decisions SET sent=1 WHERE event=?', (event,))

    def latest_attempt(self):
        with self.connection() as db:
            row = db.execute("SELECT value FROM records WHERE stream='predictions' ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row['value'])['payload'] if row else None

    def last_receipt(self):
        with self.connection() as db:
            row = db.execute('SELECT receipt FROM decisions WHERE receipt IS NOT NULL ORDER BY rowid DESC LIMIT 1').fetchone()
        return json.loads(row['receipt'])['receipt_id'] if row else None

    def settle(self, bars):
        closes = {bar['date']: bar['close'] for bar in bars}
        with self.connection() as db:
            rows = db.execute('SELECT event,payload FROM decisions WHERE receipt IS NOT NULL').fetchall()
            for row in rows:
                payload = json.loads(row['payload'])
                current = closes.get(payload['as_of'])
                target = closes.get(payload['target_date'])
                if current is not None and target is not None:
                    db.execute('UPDATE decisions SET outcome=? WHERE event=?',
                               (int(target > current), row['event']))

    def performance(self):
        with self.connection() as db:
            rows = db.execute('''SELECT payload, baseline, outcome FROM decisions WHERE outcome IS NOT NULL
                                  ORDER BY rowid DESC LIMIT 40''').fetchall()
        if not rows:
            return None
        losses, baseline_losses, correct = [], [], []
        for row in rows:
            payload = json.loads(row['payload'])
            if payload['status'] != 'PREDICTED' or row['baseline'] is None:
                continue
            p, outcome = payload['probability_up'], row['outcome']
            losses.append((p - outcome) ** 2)
            baseline_losses.append((row['baseline'] - outcome) ** 2)
            correct.append((p > 0.5) == bool(outcome))
        if not losses:
            return {'rows': 0, 'coverage': 0.0}
        return {'rows': len(losses), 'brier': sum(losses) / len(losses),
                'baseline_brier': sum(baseline_losses) / len(losses),
                'accuracy': sum(correct) / len(correct), 'coverage': len(losses) / len(rows)}

    def archive(self, raw, event):
        digest = digest_bytes(raw)
        directory = self.evidence / 'snapshots'
        directory.mkdir(exist_ok=True)
        path = directory / f'{digest}.json'
        if not path.exists():
            temporary = directory / f'.{uuid4().hex}.tmp'
            temporary.write_bytes(raw)
            temporary.replace(path)
        return {'raw_sha256': digest, 'snapshot_path': str(path.relative_to(self.evidence)), 'event': event}

    def export(self, stream):
        target = self.evidence / f'{stream}.jsonl'
        with self.connection() as db:
            value = db.execute('SELECT value FROM records WHERE stream=? ORDER BY id', (stream,)).fetchall()
        temporary = self.evidence / f'.{stream}.{uuid4().hex}.tmp'
        with temporary.open('w', encoding='utf-8', newline='\n') as output:
            output.writelines(f"{row['value']}\n" for row in value)
        temporary.replace(target)
