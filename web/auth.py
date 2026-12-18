"""PART: accounts. Register, sign in, sign out, and Sign in with GitHub."""
import re
import secrets
from functools import wraps
from urllib.parse import urlencode

import requests
from flask import (Blueprint, abort, current_app, flash, g, redirect, render_template,
                   request, session, url_for)
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from triage import github

from .db import users
from .security import RateLimit

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
attempts = RateLimit(limit=10, window=300)      # per key; the login also has a per-address key
attempts_ip = RateLimit(limit=40, window=300)
# compared against when the email is unknown, so both cases take equally long
DUMMY = generate_password_hash("not-a-real-password")


def database():
    return current_app.extensions["service"].db


def sign_in(user_id):
    session.clear()                      # new session on every sign-in
    session["user_id"] = user_id
    session.permanent = True


def current_user():
    if "user" not in g:
        uid = session.get("user_id")
        g.user = None
        if uid:
            with database().connect() as c:
                g.user = c.execute(select(users).where(users.c.id == uid)).first()
    return g.user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not current_user():
            if request.path.startswith("/api/"):
                abort(401, "Please sign in again.")
            return redirect(url_for("auth.login"))
        return view(*args, **kwargs)
    return wrapped


def page(mode, **extra):
    return render_template("auth.html", mode=mode,
                           oauth=bool(current_app.config["GITHUB_CLIENT_ID"]), **extra)


@bp.get("/")
def home():
    return redirect(url_for("auth.app_page" if current_user() else "auth.login"))


@bp.get("/app")
@login_required
def app_page():
    return render_template("app.html", user=current_user(),
                           oauth=bool(current_app.config["GITHUB_CLIENT_ID"]))


@bp.get("/guide")
def guide():
    return render_template("guide.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return page("register")
    name = request.form.get("name", "").strip()[:80]
    email = request.form.get("email", "").strip().lower()[:254]
    password = request.form.get("password", "")
    error = None
    if not attempts.allow(("register", request.remote_addr)):
        error = "Too many attempts. Wait five minutes."
    elif not name:
        error = "Enter your name."
    elif not EMAIL.match(email) or email.endswith("@github.invalid"):
        error = "Enter a valid email address."
    elif not 8 <= len(password) <= 200:
        error = "Use a password of at least 8 characters."
    if not error:
        try:
            with database().begin() as c:
                uid = c.execute(insert(users).values(
                    name=name, email=email,
                    password_hash=generate_password_hash(password))).inserted_primary_key[0]
            sign_in(uid)
            return redirect(url_for("auth.app_page"))
        except IntegrityError:
            error = "That email already has an account. Sign in instead."
    return page("register", error=error, name=name, email=email), 400


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return page("login")
    email = request.form.get("email", "").strip().lower()[:254]
    password = request.form.get("password", "")[:200]
    if not (attempts_ip.allow(request.remote_addr) and attempts.allow(("login", request.remote_addr, email))):
        return page("login", error="Too many attempts. Wait five minutes.", email=email), 429
    with database().connect() as c:
        user = c.execute(select(users).where(users.c.email == email)).first()
    stored = user.password_hash if user and user.password_hash else DUMMY
    if check_password_hash(stored, password) and user and user.password_hash:
        sign_in(user.id)
        return redirect(url_for("auth.app_page"))
    return page("login", error="Email or password is not right.", email=email), 401


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


# ---- GitHub OAuth -----------------------------------------------------------

def callback_url():
    base = current_app.config["PUBLIC_URL"] or request.host_url.rstrip("/")
    return base + "/auth/github/callback"


@bp.get("/auth/github")
def github_start():
    cfg = current_app.config
    if not cfg["GITHUB_CLIENT_ID"]:
        abort(404)
    session["oauth_state"] = secrets.token_urlsafe(24)
    return redirect("https://github.com/login/oauth/authorize?" + urlencode({
        "client_id": cfg["GITHUB_CLIENT_ID"], "redirect_uri": callback_url(),
        "scope": cfg["GITHUB_SCOPES"], "state": session["oauth_state"]}))


@bp.get("/auth/github/callback")
def github_callback():
    cfg = current_app.config
    state, code = session.pop("oauth_state", None), request.args.get("code")
    if not state or not code or request.args.get("state") != state:
        abort(400, "GitHub sign-in expired. Start again.")
    try:
        token = requests.post(
            "https://github.com/login/oauth/access_token", timeout=20,
            headers={"Accept": "application/json"},
            data={"client_id": cfg["GITHUB_CLIENT_ID"], "code": code,
                  "client_secret": cfg["GITHUB_CLIENT_SECRET"],
                  "redirect_uri": callback_url()}).json()["access_token"]
        profile = github.viewer(token)
    except (requests.RequestException, KeyError, ValueError):
        flash("GitHub sign-in failed. Check the client ID and secret.")
        return redirect(url_for("auth.login"))

    values = {"github_login": profile["login"],
              "github_token": current_app.extensions["vault"].seal(token)}
    with database().begin() as c:
        owner = c.execute(select(users).where(users.c.github_id == profile["id"])).first()
        me = current_user()
        if me:                                    # connecting from inside the app
            if not owner:
                values["github_id"] = profile["id"]
            c.execute(update(users).where(users.c.id == me.id).values(**values))
            uid = me.id
        elif owner:                               # returning GitHub user
            c.execute(update(users).where(users.c.id == owner.id).values(**values))
            uid = owner.id
        else:                                     # first visit: create the account
            uid = c.execute(insert(users).values(
                name=(profile.get("name") or profile["login"])[:80],
                email=f"{profile['id']}@github.invalid", github_id=profile["id"],
                **values)).inserted_primary_key[0]
    sign_in(uid)
    return redirect(url_for("auth.app_page"))
