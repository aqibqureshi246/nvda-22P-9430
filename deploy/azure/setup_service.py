"""Private Flask application served through the Azure VM's HTTPS proxy."""

import json
import os
from pathlib import Path
import subprocess

from setup_web import create_app


def approved_replay(settings):
    try:
        approved = json.loads(Path("/opt/nvda-setup/approved-replay.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(approved, dict) and settings["MARKET_API_URL"] == approved.get("market_api_url")


def start_replay(settings):
    result = subprocess.run(
        ["/usr/bin/sudo", "-n", "/usr/local/sbin/nvda-apply-replay"],
        input=json.dumps(settings), text=True, capture_output=True, timeout=145,
    )
    errors = {
        10: "The URL did not return an open or waiting NVDA replay session. Check the instructor’s URL.",
        11: "A replay setup request is already running.",
        12: "Azure could not start replay. Contact the VM operator before retrying.",
        13: "Azure is already configured for replay. Contact the VM operator to change sessions.",
        14: "The URL-only replay image is still being prepared. Try again when the operator confirms it is ready.",
    }
    if result.returncode in errors:
        raise ValueError(errors[result.returncode])
    result.check_returncode()


app = create_app(
    Path("/home/azureuser/nvda-22p-9430"),
    cloud_host=os.environ["NVDA_SETUP_HOST"],
    cloud_start=start_replay,
    cloud_link_digest=Path("/opt/nvda-setup/setup-link.sha256").read_text(encoding="ascii").strip(),
    cloud_approved=approved_replay,
)
