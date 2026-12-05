"""Private Flask application served through the Azure VM's HTTPS proxy."""

import json
import os
from pathlib import Path
import subprocess

from setup_web import create_app


def start_replay(settings):
    result = subprocess.run(
        ["/usr/bin/sudo", "-n", "/usr/local/sbin/nvda-apply-replay"],
        input=json.dumps(settings), text=True, capture_output=True, timeout=145,
    )
    errors = {
        10: "The instructor API did not confirm this NVDA session. Check the URL, session ID, and token.",
        11: "A replay setup request is already running.",
        12: "Azure could not start replay. Contact the VM operator before retrying.",
        13: "Azure is already configured for replay. Contact the VM operator to change sessions.",
    }
    if result.returncode in errors:
        raise ValueError(errors[result.returncode])
    result.check_returncode()


app = create_app(
    Path("/home/azureuser/nvda-22p-9430"),
    cloud_host=os.environ["NVDA_SETUP_HOST"],
    cloud_start=start_replay,
    cloud_link_digest=Path("/opt/nvda-setup/setup-link.sha256").read_text(encoding="ascii").strip(),
)
