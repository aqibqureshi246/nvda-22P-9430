"""Record a cloud readiness probe and expose a minimal public deployment record."""
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import tempfile


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def main():
    base = Path('/etc/nvda-deployment')
    manifest = json.loads((base / 'deployment.json').read_text(encoding='utf-8'))
    host = manifest['public_hostname']
    result = subprocess.run(
        ['curl', '--fail', '--silent', '--show-error', '--max-time', '12',
         '--resolve', f'{host}:443:127.0.0.1', f'https://{host}/ready'],
        capture_output=True, text=True, check=False,
    )
    try:
        healthy = result.returncode == 0 and json.loads(result.stdout).get('ready') is True
    except (ValueError, AttributeError):
        healthy = False
    probe = {'checked_at_utc': now(), 'healthy': healthy, 'kind': 'vm-local HTTPS readiness'}
    public = Path(manifest['public_directory'])
    target = public / 'deployment.json'
    previous = json.loads(target.read_text(encoding='utf-8')) if target.exists() else {}
    counts = previous.get('probes', {'healthy': 0, 'failed': 0})
    counts['healthy' if healthy else 'failed'] += 1
    observation = {key: value for key, value in manifest.items() if key != 'public_directory'}
    observation.update(latest_probe=probe, probes=counts)
    with tempfile.NamedTemporaryFile(mode='w', dir=public, delete=False, encoding='utf-8') as output:
        json.dump(observation, output, indent=2)
        output.write('\n')
        temporary = Path(output.name)
    temporary.chmod(0o644)
    temporary.replace(target)
    with (base / 'uptime.jsonl').open('a', encoding='utf-8') as log:
        log.write(json.dumps(probe, separators=(',', ':')) + '\n')
    if not healthy:
        raise SystemExit('HTTPS readiness probe failed')


if __name__ == '__main__':
    main()
