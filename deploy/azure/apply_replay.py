#!/usr/bin/python3
"""Discover a replay session and switch the existing Compose API to it."""

import fcntl
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit


REPO = Path("/home/azureuser/nvda-22p-9430")
ENV = REPO / ".env"
MANIFEST = Path("/etc/nvda-deployment/deployment.json")
PREPARED_IMAGE = Path("/opt/nvda-setup/replay-image.json")
REQUEST_KEYS = {"DATA_MODE", "MARKET_API_URL"}
SETTINGS = ("DATA_MODE", "MARKET_API_URL", "MARKET_API_AUTH", "SESSION_ID", "MARKET_API_TOKEN", "NVDA_IMAGE")
PRIVATE_PROCESS_ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root"}


def discover_session(market_url):
    url = urlsplit(market_url)
    if (
        url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
        or url.query or url.fragment or url.path.endswith("/v1")
        or re.search(r"\s|[\x00-\x1f\x7f]", market_url)
    ):
        return None
    port = url.port or 443
    addresses = socket.getaddrinfo(url.hostname, port, type=socket.SOCK_STREAM)
    ips = [ipaddress.ip_address(record[4][0]) for record in addresses]
    if not ips or any(not ip.is_global or ip.is_multicast or str(ip) == "168.63.129.16" for ip in ips):
        return None
    # Connect to a validated address while preserving TLS hostname and certificate checks.
    family, socktype, proto, _, address = min(addresses, key=lambda entry: entry[0] != socket.AF_INET)
    with socket.socket(family, socktype, proto) as direct:
        direct.settimeout(6)
        direct.connect(address)
        with ssl.create_default_context().wrap_socket(direct, server_hostname=url.hostname) as tls:
            connection = http.client.HTTPSConnection(url.hostname, port, timeout=6)
            connection.sock = tls
            connection.request(
                "GET", url.path.rstrip("/") + "/v1/session",
                headers={"Connection": "close", "Accept": "application/json"},
            )
            response = connection.getresponse()
            if response.status != 200:
                return None
            raw = response.read(65537)
            if len(raw) > 65536:
                return None
            session = json.loads(raw)
    if (
        not isinstance(session, dict) or session.get("symbol") != "NVDA" or session.get("mode") != "REPLAY"
        or session.get("phase") not in {"WAITING", "OPEN", "CLOSED"}
    ):
        return None
    session_id = session.get("session_id")
    if not isinstance(session_id, str) or not re.fullmatch(r"[\x21-\x7e]{1,256}", session_id) or "\\" in session_id:
        return None
    return session_id


def compose(env_path):
    return subprocess.run(
        ["/usr/bin/docker", "compose", "--env-file", str(env_path), "-f", "compose.yaml",
         "-f", "deploy/azure/compose.edge.yaml", "up", "--no-build", "--pull", "never",
         "--no-deps", "--wait", "--wait-timeout", "45", "api"],
        cwd=REPO, env=PRIVATE_PROCESS_ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
    ).returncode == 0


def atomic_update(path, text):
    status = path.stat()
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as temporary:
        candidate = Path(temporary.name)
        os.fchown(temporary.fileno(), status.st_uid, status.st_gid)
        temporary.write(text)
        temporary.flush()
        os.fsync(temporary.fileno())
    try:
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)


def apply(values):
    original = ENV.read_text(encoding="utf-8")
    if re.search(r"(?m)^\s*(?:export\s+)?DATA_MODE\s*=\s*['\"]?replay(?:['\"]|\s|$)", original):
        return 13
    if not PREPARED_IMAGE.is_file():
        return 14
    prepared = json.loads(PREPARED_IMAGE.read_text(encoding="utf-8"))
    if not isinstance(prepared, dict):
        return 14
    revision, digest = prepared.get("git_revision", ""), prepared.get("image_digest", "")
    if (
        not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision)
        or not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    ):
        return 14
    session_id = discover_session(values["MARKET_API_URL"])
    if session_id is None:
        return 10
    record = json.loads(MANIFEST.read_text(encoding="utf-8"))
    record.update(mode="replay", git_revision=revision, image_digest=digest)
    values = dict(
        values,
        MARKET_API_AUTH="none",
        SESSION_ID=session_id,
        MARKET_API_TOKEN="",
        NVDA_IMAGE=f"ghcr.io/aqibqureshi246/nvda-22p-9430@{digest}",
    )
    key_pattern = re.compile(r"^\s*(?:export\s+)?(" + "|".join(SETTINGS) + r")\s*=")
    lines = [line for line in original.splitlines() if not key_pattern.match(line)]
    for key in SETTINGS:
        # Compose reads single-quoted values literally. Escape the quote delimiter.
        value = values[key].replace("'", "\\'")
        lines.append(f"{key}='{value}'")
    updated = "\n".join(lines) + "\n"
    with NamedTemporaryFile("w", dir=REPO, encoding="utf-8", delete=False) as temporary:
        temporary.write(updated)
        candidate = Path(temporary.name)
    try:
        try:
            started = compose(candidate)
        except subprocess.TimeoutExpired:
            started = False
        if not started:
            compose(ENV)
            return 12
        try:
            atomic_update(ENV, updated)
        except OSError:
            compose(ENV)
            return 12
        try:
            atomic_update(MANIFEST, json.dumps(record, indent=2) + "\n")
        except OSError:
            atomic_update(ENV, original)
            compose(ENV)
            return 12
        return 0
    finally:
        candidate.unlink(missing_ok=True)


def main():
    try:
        settings = json.loads(sys.stdin.buffer.read(16385))
        if (
            not isinstance(settings, dict) or set(settings) != REQUEST_KEYS
            or settings["DATA_MODE"] != "replay"
            or not all(isinstance(value, str) and 0 < len(value) <= 4096 for value in settings.values())
            or any(re.search(r"[^\x21-\x7e]", value) or "\\" in value for value in settings.values())
        ):
            return 10
    except (ValueError, TypeError):
        return 10
    with open("/run/nvda-apply-replay.lock", "w", encoding="utf-8") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 11
        try:
            return apply(settings)
        except (socket.gaierror, ssl.SSLError, http.client.HTTPException, ValueError):
            return 10
        except (OSError, subprocess.SubprocessError):
            return 12


if __name__ == "__main__":
    sys.exit(main())
