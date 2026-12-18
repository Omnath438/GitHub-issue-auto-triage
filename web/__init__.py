"""PART: app factory. Builds the Flask app and starts the background sync."""
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, request
from sqlalchemy import select
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import security
from .db import connect, repos
from .service import Service

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("triage")


def config_from_env():
    data = Path(os.environ.get("DATA_DIR", ROOT / "instance"))
    public = os.environ.get("PUBLIC_URL", os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/")
    return {
        "DATA_DIR": str(data),
        "DATABASE_URL": os.environ.get("DATABASE_URL") or f"sqlite:///{data / 'app.db'}",
        "PUBLIC_URL": public,
        "GITHUB_CLIENT_ID": os.environ.get("GITHUB_CLIENT_ID", ""),
        "GITHUB_CLIENT_SECRET": os.environ.get("GITHUB_CLIENT_SECRET", ""),
        "GITHUB_SCOPES": os.environ.get("GITHUB_SCOPES", "public_repo admin:repo_hook"),
        "SYNC_SECONDS": int(os.environ.get("SYNC_SECONDS", "120")),
    }


def start_poller(app):
    """Re-sync every connected repository on a timer. Works without webhooks."""
    def loop():
        while True:
            time.sleep(app.config["SYNC_SECONDS"])
            try:
                service = app.extensions["service"]
                with service.db.connect() as c:
                    ids = c.scalars(select(repos.c.id).where(~repos.c.is_sample)).all()
                for repo_id in ids:
                    try:
                        service.sync(repo_id)
                    except Exception:
                        pass              # already saved on the repo for the user to see
            except Exception:
                log.exception("background sync failed")
    threading.Thread(target=loop, daemon=True, name="poller").start()


def create_app(overrides=None, background=True):
    app = Flask(__name__)
    app.config.update(config_from_env())
    app.config.update(overrides or {})
    Path(app.config["DATA_DIR"]).mkdir(parents=True, exist_ok=True)
    key = security.secret_key(app.config["DATA_DIR"])
    https = app.config["PUBLIC_URL"].startswith("https://")
    app.config.update(SECRET_KEY=key, SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=https,
                      PERMANENT_SESSION_LIFETIME=timedelta(days=14),
                      MAX_CONTENT_LENGTH=2 * 1024 * 1024)
    if https or os.environ.get("TRUST_PROXY") == "1":   # behind a proxy: trust its forwarded address and scheme
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    vault = security.Vault(key)
    app.extensions["vault"] = vault
    app.extensions["service"] = Service(connect(app.config["DATABASE_URL"]), vault)
    app.extensions["jobs"] = ThreadPoolExecutor(max_workers=4)

    from . import api, auth, webhooks
    app.register_blueprint(auth.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(webhooks.bp)
    app.before_request(security.check_csrf)
    app.after_request(security.set_headers)
    app.jinja_env.globals["csrf_token"] = security.csrf_token

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.errorhandler(HTTPException)
    def http_error(e):
        if request.path.startswith(("/api/", "/webhooks/")):
            return jsonify(error=e.description), e.code
        return e

    if background:
        start_poller(app)
    return app
