"""Start the NVDA Compose stack from a private local setup page."""

import argparse
import hashlib
import os
from pathlib import Path
import secrets
import subprocess
from threading import Lock
from urllib.parse import urlsplit

from flask import Flask, abort, redirect, render_template_string, request, session


PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NVDA Lab Setup</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; background: #f2f5f4; color: #162720; font: 1rem/1.55 system-ui, sans-serif; }
  main { max-width: 39rem; margin: clamp(1rem, 8vh, 5rem) auto; padding: 0 1rem; }
  h1 { font-size: clamp(1.9rem, 6vw, 2.6rem); line-height: 1.1; margin: 0; }
  p { margin: .7rem 0 1.1rem; }
  form { background: white; border: 1px solid #cbd9d2; border-radius: .9rem; padding: clamp(1rem, 5vw, 2rem); }
  label { display: block; font-weight: 650; margin-top: 1rem; }
  input { font: inherit; width: 100%; padding: .55rem .7rem; margin: .25rem 0; border: 1px solid #758980; border-radius: .4rem; }
  button { font: inherit; font-weight: 650; cursor: pointer; border: 1px solid #175443; border-radius: .4rem; padding: .5rem .9rem; }
  button[value="offline"] { background: #fff; color: #175443; }
  button[value="replay"] { background: #175443; color: #fff; margin-top: 1.25rem; }
  :focus-visible { outline: 3px solid #d08a12; outline-offset: 2px; }
  hr { border: 0; border-top: 1px solid #cbd9d2; margin: 1.4rem 0; }
  .message { background: #e0ede7; border-radius: .4rem; padding: .75rem; }
  .error { background: #fce6e1; }
</style>
</head>
<body><main>
<h1>NVDA Lab Setup</h1>
<p>{{ 'Configure the NVDA service running on this Azure VM.' if cloud else
  'Start the NVDA service on this machine. The first start can take several minutes.' }}</p>
{% if message %}<p role="{{ 'alert' if error else 'status' }}"
  class="message {{ 'error' if error else '' }}">{{ message }}</p>{% endif %}
<form method="post" autocomplete="off">
  <input type="hidden" name="csrf" value="{{ csrf }}">
  {% if not cloud %}
    <p>Start offline to use the historical data included in the repository.</p>
    <button name="mode" value="offline" formnovalidate>Start offline</button>
    <hr>
  {% endif %}
  <p>Start replay only when your instructor opens the session.</p>
  <label for="market">Market API base URL</label>
  <input id="market" name="market" type="url" placeholder="https://market.example.com"
    aria-describedby="url-help" maxlength="500" required>
  {% if cloud %}
    <small id="url-help">Enter the instructor’s HTTPS URL. Azure reads the session from the server.</small>
  {% else %}
    <small id="url-help">Use the instructor’s HTTPS URL without /v1.</small>
    <label for="replay-session">Session ID</label>
    <input id="replay-session" name="replay_session" maxlength="256" required>
    <label for="token">Replay token</label>
    <input id="token" name="token" type="password" autocomplete="new-password" maxlength="4096" required>
  {% endif %}
  <button name="mode" value="replay">Start replay</button>
</form>
</main></body>
</html>"""


def compose_environment(form, *, cloud=False):
    mode = form.get("mode")
    if mode == "offline":
        if cloud:
            raise ValueError("This form starts an instructor replay session.")
        return dict(DATA_MODE=mode, MARKET_API_URL="", SESSION_ID="", MARKET_API_TOKEN="")
    if mode != "replay":
        raise ValueError("Choose offline or replay.")

    market = form.get("market", "").strip().rstrip("/")
    if cloud:
        market = market.removesuffix("/v1")
    try:
        parsed = urlsplit(market)
        valid_url = (
            parsed.scheme == "https" and parsed.hostname and parsed.port != 0
            and parsed.username is None and parsed.password is None
            and not parsed.query and not parsed.fragment and not parsed.path.endswith("/v1")
        )
    except ValueError:
        valid_url = False
    if not valid_url or any(char.isspace() for char in market):
        raise ValueError("Enter an HTTPS base URL without credentials, query parameters, or /v1.")
    if cloud:
        return dict(DATA_MODE=mode, MARKET_API_URL=market)
    session_id = form.get("replay_session", "").strip()
    token = form.get("token", "").strip()
    if not session_id or not token:
        raise ValueError("Enter the session ID and replay token.")
    if any(ord(char) < 32 or ord(char) == 127 for value in (session_id, token) for char in value):
        raise ValueError("The session ID and token must each be on one line.")
    return dict(
        DATA_MODE=mode, MARKET_API_URL=market, MARKET_API_AUTH="bearer",
        SESSION_ID=session_id, MARKET_API_TOKEN=token,
    )


def start_compose(repo, settings):
    # Use the machine's local Docker engine. The page cannot select a remote host.
    environment = {key: value for key, value in os.environ.items() if key not in {
        "DOCKER_HOST", "DOCKER_CONTEXT", "COMPOSE_PROJECT_NAME", "COMPOSE_FILE",
    }}
    common = dict(cwd=repo, env=environment, check=True, stderr=subprocess.DEVNULL)
    context = subprocess.check_output(
        ["docker", "context", "show"], cwd=repo, env=environment,
        stderr=subprocess.DEVNULL, text=True, timeout=10,
    ).strip()
    docker = ["docker", "--context", context]
    endpoint = subprocess.check_output(
        [*docker, "context", "inspect", context, "--format", "{{.Endpoints.docker.Host}}"],
        cwd=repo, env=environment, stderr=subprocess.DEVNULL, text=True, timeout=10,
    ).strip()
    if not endpoint.startswith(("unix://", "npipe://")):
        raise ValueError("Select a local Docker engine and try again.")
    environment.update(settings, APP_BIND="127.0.0.1")
    subprocess.run(
        [*docker, "compose", "-f", str(repo / "compose.yaml"),
         "up", "--build", "--wait", "--wait-timeout", "180"],
        **common, stdout=subprocess.DEVNULL, timeout=900,
    )


def create_app(repo, *, cloud_host=None, cloud_start=None, cloud_link_digest=None, cloud_approved=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secrets.token_bytes(32),
        TRUSTED_HOSTS=[cloud_host] if cloud_host else ["127.0.0.1", "localhost"],
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax" if cloud_host else "Strict",
        SESSION_COOKIE_SECURE=bool(cloud_host),
        SESSION_COOKIE_PATH="/setup" if cloud_host else "/",
        MAX_CONTENT_LENGTH=16384,
    )
    start_lock = Lock()

    @app.after_request
    def private_response(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"
        )
        return response

    def page(message="", status=200):
        csrf = session.setdefault("csrf", secrets.token_urlsafe(32))
        return render_template_string(
            PAGE, csrf=csrf, message=message, error=status >= 400, cloud=bool(cloud_host)
        ), status

    if cloud_host:
        @app.get("/setup/access/<code>")
        def open_cloud_setup(code):
            if not cloud_link_digest or not secrets.compare_digest(
                hashlib.sha256(code.encode()).hexdigest(), cloud_link_digest
            ):
                abort(404)
            session.clear()
            session["cloud_setup_allowed"] = True
            return redirect("/setup", code=303)

    @app.route("/setup" if cloud_host else "/", methods=["GET", "POST"])
    def setup():
        if request.method == "GET":
            return page()
        csrf = session.get("csrf")
        if not csrf or not secrets.compare_digest(csrf.encode(), request.form.get("csrf", "").encode()):
            abort(403)
        try:
            settings = compose_environment(request.form, cloud=bool(cloud_host))
        except ValueError as exc:
            return page(str(exc), 400)
        if (
            cloud_host and not session.get("cloud_setup_allowed")
            and (cloud_approved is None or not cloud_approved(settings))
        ):
            return page("Use the approved instructor API URL or open the private setup link.", 403)
        if not start_lock.acquire(blocking=False):
            return page("Docker is already starting the service. Wait for that request to finish.", 409)
        try:
            if cloud_host:
                cloud_start(settings)
            else:
                start_compose(repo, settings)
        except FileNotFoundError:
            return page("Docker was not found. Install and start Docker, then try again.", 503)
        except ValueError as exc:
            return page(str(exc), 400)
        except (OSError, subprocess.SubprocessError):
            return page("Docker could not confirm startup. Check that Docker is running and review the service status before retrying.", 502)
        finally:
            start_lock.release()
        if settings["DATA_MODE"] == "offline":
            return page("Docker reports that the offline service is ready.")
        if cloud_host:
            return page("Azure is running in replay mode. The instructor API confirmed the session.")
        return page("Docker reports that the service is ready. Check the agent status for the instructor session and receipt activity.")

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Path to the cloned NVDA repo")
    args = parser.parse_args()
    repo = args.repo.resolve()
    if not (repo / "compose.yaml").is_file() or not (repo / "submission.json").is_file():
        parser.error("Run this from the NVDA repo root or pass its path with --repo.")
    print("Open http://127.0.0.1:5055 to configure the NVDA lab.", flush=True)
    create_app(repo).run(host="127.0.0.1", port=5055, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
