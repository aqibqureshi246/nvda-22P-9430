import argparse
import csv
from datetime import date
import hashlib
import json
import math
from numbers import Integral, Real
from pathlib import Path

FIELDS = ('date', 'open', 'high', 'low', 'close', 'volume')
PRICES = FIELDS[1:5]


def validate(bars, as_of=None):
    if not isinstance(bars, list) or not 1 <= len(bars) <= 1500:
        raise ValueError('Expected between 1 and 1500 bars')
    previous = None
    for index, bar in enumerate(bars, 1):
        if not isinstance(bar, dict) or any(field not in bar for field in FIELDS):
            raise ValueError(f'Bar {index} lacks required fields')
        day = bar['date']
        try:
            parsed = date.fromisoformat(day)
        except (ValueError, TypeError) as exc:
            raise ValueError(f'Bar {index} has an invalid date') from exc
        if parsed.isoformat() != day or (previous is not None and day <= previous):
            raise ValueError(f'Bar {index} has a duplicate, noncanonical or out-of-order date')
        previous = day
        if any(isinstance(bar[f], bool) or not isinstance(bar[f], Real) or
               not 0 < bar[f] <= 1e9 or not math.isfinite(bar[f]) for f in PRICES):
            raise ValueError(f'Bar {index} has invalid prices')
        if not bar['low'] <= min(bar['open'], bar['close']) <= max(bar['open'], bar['close']) <= bar['high']:
            raise ValueError(f'Bar {index} violates OHLC bounds')
        volume = bar['volume']
        if isinstance(volume, bool) or not isinstance(volume, Integral) or not 0 <= volume <= 2**63 - 1:
            raise ValueError(f'Bar {index} has an invalid volume')
    if as_of is not None and previous != as_of:
        raise ValueError('Snapshot does not end on the event as_of date')
    return bars


def digest_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical_hash(bars):
    if not isinstance(bars, list):
        raise ValueError('Snapshot bars is not a JSON array')
    ordered = sorted(bars, key=lambda bar: str(bar.get('date', '')) if isinstance(bar, dict) else '')
    return digest_bytes(json.dumps(ordered, ensure_ascii=False, sort_keys=True,
                                   separators=(',', ':'), allow_nan=False).encode())


def read_csv(path):
    rows = []
    with Path(path).open(encoding='utf-8-sig', newline='') as source:
        reader = csv.DictReader(source)
        if not set(FIELDS).issubset(reader.fieldnames or ()):
            raise ValueError('CSV is missing required OHLCV columns')
        for row in reader:
            if 'Name' in row and row['Name'] != 'NVDA':
                continue
            rows.append({'date': row['date'], **{name: float(row[name]) for name in PRICES},
                         'volume': int(row['volume'])})
    return validate(rows)


def write_csv(path, bars):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', encoding='utf-8', newline='') as output:
        writer = csv.DictWriter(output, FIELDS, lineterminator='\n')
        writer.writeheader()
        writer.writerows({key: bar[key] for key in FIELDS} for bar in bars)


def main():
    parser = argparse.ArgumentParser(description='Normalize the supplied NVDA history and record lineage')
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    bars = read_csv(args.source)
    baseline = bars[:int(len(bars) * 0.75)]
    metadata = {'source_file': args.source.name, 'source_sha256': digest_bytes(args.source.read_bytes()),
                'filter': 'Name == NVDA if Name is present; retain supplied price and volume values'}
    for key, path, snapshot in [('initial', 'data/nvda-initial.csv', baseline),
                                ('changed', 'data/nvda.csv', bars)]:
        write_csv(path, snapshot)
        metadata[key] = {'file': path, 'rows': len(snapshot), 'start': snapshot[0]['date'],
                         'end': snapshot[-1]['date'], 'file_sha256': digest_bytes(Path(path).read_bytes()),
                         'canonical_sha256': canonical_hash(snapshot)}
    Path('evidence').mkdir(exist_ok=True)
    Path('evidence/data-lineage.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()
