"""Exercise automatic FastAPI replay startup against a loopback HTTP fixture."""
import argparse
import json
import os
from contextlib import contextmanager
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from urllib.request import urlopen

from fastapi.testclient import TestClient

from src.api import app
from src.data import read_csv
from src.store import utc_now


@contextmanager
def environment(values):
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def wait_for(check):
    end = monotonic() + 20
    while monotonic() < end:
        if check():
            return
        sleep(0.15)
    raise AssertionError('Timed out waiting for automatic replay activity')


def main(url_only=False):
    history = read_csv('data/nvda.csv')[-37:]
    observed = {'phase': 'OPEN', 'predictions': [], 'evidence': []}
    expected_auth = None if url_only else 'Bearer test-fixture-only'

    class Fixture(BaseHTTPRequestHandler):
        def respond(self, code, value):
            content = json.dumps(value).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            assert self.headers.get('Authorization') == expected_auth
            finished = observed['phase'] == 'FINISHED'
            bars = history if finished else history[:-1]
            identity = {'session_id': 'localhost-check', 'event_id': None if finished else 'fixture-event',
                        'as_of': bars[-1]['date']}
            if self.path == '/v1/session':
                self.respond(200, {**identity, 'symbol': 'NVDA', 'mode': 'REPLAY',
                                  'phase': observed['phase'], 'poll_seconds': 0.5,
                                  'next_session': None if finished else history[-1]['date'],
                                  'deadline_utc': None if finished else (utc_now() + timedelta(seconds=30)).isoformat()})
            elif self.path == '/v1/bars?limit=750':
                self.respond(200, {**identity, 'bars': bars})
            else:
                self.respond(404, {})

        def do_POST(self):
            assert self.headers.get('Authorization') == expected_auth
            assert self.headers.get('Content-Type') == 'application/json'
            if self.path == '/v1/predictions':
                key = 'predictions'
            elif self.path == '/v1/agent-events':
                key = 'evidence'
            else:
                self.respond(404, {})
                return
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            observed[key].append(payload)
            self.respond(201, {'status': 'ACCEPTED', 'receipt_id': f'fixture-{key}',
                               'accepted_at': utc_now().isoformat()})

    with TemporaryDirectory() as directory, ThreadingHTTPServer(('127.0.0.1', 0), Fixture) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            market_url = f'http://127.0.0.1:{server.server_port}'
            session_id = 'localhost-check'
            if url_only:
                with urlopen(market_url + '/v1/session', timeout=5) as response:
                    session_id = json.load(response)['session_id']
            with environment({
                'ROLL_NO': '22P-9430', 'DATA_MODE': 'replay', 'SESSION_ID': session_id,
                'MARKET_API_AUTH': 'none' if url_only else 'bearer',
                'MARKET_API_TOKEN': '' if url_only else 'test-fixture-only', 'MARKET_API_URL': market_url,
                'EVIDENCE_PATH': str(Path(directory) / 'evidence'), 'STATE_PATH': str(Path(directory) / 'state'),
                'POLL_SECONDS': '0.5', 'BARS_LIMIT': '750',
                'BOOTSTRAP_MANIFEST': 'evidence/models/changed/manifest.json',
            }), TestClient(app) as client:
                assert client.get('/ready').status_code == 200
                wait_for(lambda: client.get('/agent/status').json()['last_receipt_id'] == 'fixture-predictions')
                first = client.get('/prediction/latest').json()
                assert first['status'] == 'PREDICTED' and first['event_id'] == 'fixture-event'
                wait_for(lambda: any(row['action'] == 'DRIFT_CHECK' for row in observed['evidence']))
                observed['phase'] = 'FINISHED'
                wait_for(lambda: client.get('/agent/status').json()['state'] == 'COMPLETE')
                assert len(observed['predictions']) == 1
                assert 'nvda_matured_outcomes 1.0' in client.get('/metrics').text
                print(json.dumps({'verified': 'automatic replay startup and finish against a loopback HTTP fixture',
                                  'auth_mode': 'none' if url_only else 'bearer',
                                  'forecasts': 1, 'operational_receipts': len(observed['evidence']),
                                  'matured_outcomes': 1, 'model_version': first['model_version']}))
        finally:
            server.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url-only', action='store_true', help='Discover the session and replay without a token')
    main(parser.parse_args().url_only)
