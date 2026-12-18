"""PART: security. Secrets, token encryption, CSRF, rate limits, webhook signatures."""
import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from flask import abort, request, session


def secret_key(data_dir):
    """SECRET_KEY from the environment, or one generated once and kept on disk."""
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = Path(data_dir) / "secret.key"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
        path.write_text(secrets.token_hex(32))
    return path.read_text().strip()


class Vault:
    """Encrypts GitHub tokens before they are stored."""

    def __init__(self, key):
        digest = hashlib.sha256(b"token-vault:" + key.encode()).digest()
        self._f = Fernet(base64.urlsafe_b64encode(digest))

    def seal(self, text):
        return self._f.encrypt(text.encode()).decode() if text else None

    def open(self, blob):
        if not blob:
            return None
        try:
            return self._f.decrypt(blob.encode()).decode()
        except InvalidToken:          # SECRET_KEY changed: reconnect GitHub
            return None


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def check_csrf():
    """Every state-changing request must prove it came from our own pages."""
    if request.method in ("GET", "HEAD", "OPTIONS") or request.path.startswith("/webhooks/"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
    if not sent or not hmac.compare_digest(sent.encode(), session.get("csrf", "").encode()):
        abort(400, "Your session expired. Reload the page and try again.")


class RateLimit:
    """In memory: at most `limit` hits per `window` seconds for each key.
    Logins use two keys (address, and address+email), so a flood of fake emails
    from one place is stopped by the first."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self._hits, self._lock = {}, threading.Lock()

    def allow(self, key):
        t = time.monotonic()
        with self._lock:
            if len(self._hits) > 10000:      # drop expired entries only, never everyone's counters
                self._hits = {k: v for k, v in self._hits.items() if v and t - v[-1] < self.window}
            hits = [h for h in self._hits.get(key, []) if t - h < self.window]
            self._hits[key] = hits + [t]
            return len(hits) < self.limit


def valid_signature(secret, body, header):
    """GitHub signs each webhook with the secret we gave it."""
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), (header or "").encode())


def set_headers(response):
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self' https://github.com")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response
