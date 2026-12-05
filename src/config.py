import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    mode: str
    roll_no: str
    session_id: str
    market_url: str
    market_token: str
    poll_seconds: float
    bars_limit: int
    evidence: Path
    dataset: Path
    bootstrap_manifest: Path
    state: Path

    @classmethod
    def from_environment(cls):
        market_auth = os.getenv('MARKET_API_AUTH', 'bearer')
        settings = cls(
            mode=os.getenv('DATA_MODE', 'offline'),
            roll_no=os.getenv('ROLL_NO', 'LOCAL'),
            session_id=os.getenv('SESSION_ID', ''),
            market_url=os.getenv('MARKET_API_URL', '').rstrip('/'),
            market_token=os.getenv('MARKET_API_TOKEN', '') if market_auth == 'bearer' else '',
            poll_seconds=float(os.getenv('POLL_SECONDS', '5')),
            bars_limit=int(os.getenv('BARS_LIMIT', '750')),
            evidence=Path(os.getenv('EVIDENCE_PATH', 'runtime/evidence')),
            dataset=Path(os.getenv('DATASET_PATH', 'data/nvda.csv')),
            bootstrap_manifest=Path(os.getenv('BOOTSTRAP_MANIFEST', 'evidence/models/changed/manifest.json')),
            state=Path(os.getenv('STATE_PATH', 'runtime/state')),
        )
        if settings.mode not in {'offline', 'replay'}:
            raise ValueError('DATA_MODE must be offline or replay')
        if not 0 < settings.poll_seconds <= 300 or not 1 <= settings.bars_limit <= 1500:
            raise ValueError('Expected POLL_SECONDS in (0, 300] and BARS_LIMIT in [1, 1500]')
        if settings.mode == 'replay':
            if market_auth not in {'bearer', 'none'}:
                raise ValueError('MARKET_API_AUTH must be bearer or none')
            if settings.roll_no in {'', 'LOCAL'} or not all(
                [settings.session_id, settings.market_url]
            ):
                raise ValueError('Replay requires ROLL_NO, SESSION_ID and MARKET_API_URL')
            if market_auth == 'bearer' and not settings.market_token:
                raise ValueError('Bearer replay requires MARKET_API_TOKEN')
            url = urlsplit(settings.market_url)
            local_http = url.scheme == 'http' and url.hostname in {'localhost', '127.0.0.1', '::1', 'mock'}
            if (not (url.scheme == 'https' or local_http) or not url.hostname or url.username or url.password
                    or url.query or url.fragment or url.path.endswith('/v1')):
                raise ValueError('MARKET_API_URL must be an HTTPS base URL without /v1; HTTP is local mock only')
        return settings
