"""PART: JSON API used by the dashboard. Every query is limited to the signed-in user."""
import re
import secrets

from flask import Blueprint, abort, current_app, jsonify, request
from sqlalchemy import delete, func, insert, select, update

from triage import github, rules

from .auth import current_user, login_required
from .db import corrections, issues, now, repos, users
from .security import RateLimit
from .service import explain_error

bp = Blueprint("api", __name__, url_prefix="/api")
REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9_.-]{1,100}$")
TYPES = ("bug", "feature", "question", "documentation")
slow = RateLimit(limit=30, window=60)       # actions that cost CPU or GitHub quota


def svc():
    return current_app.extensions["service"]


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def throttle():
    if not slow.allow(current_user().id):
        abort(429, "Slow down a little and try again in a minute.")


def own_repo(repo_id):
    with svc().db.connect() as c:
        repo = c.execute(select(repos).where(repos.c.id == repo_id,
                                             repos.c.user_id == current_user().id)).first()
    return repo or abort(404, "Repository not found.")


def own_issue(issue_id):
    with svc().db.connect() as c:
        row = c.execute(select(issues).join(repos).where(
            issues.c.id == issue_id, repos.c.user_id == current_user().id)).first()
    return row or abort(404, "Issue not found.")


def repo_json(repo):
    return {"id": repo.id, "name": repo.full_name, "sample": repo.is_sample,
            "auto_label": repo.auto_label, "auto_comment": repo.auto_comment,
            "webhook": bool(repo.hook_id), "error": repo.last_error,
            "last_sync": repo.last_sync.isoformat() + "Z" if repo.last_sync else None}


@bp.get("/me")
@login_required
def me():
    u = current_user()
    with svc().db.connect() as c:
        rows = c.execute(select(repos).where(repos.c.user_id == u.id).order_by(repos.c.id)).all()
    return jsonify(name=u.name, github=u.github_login if u.github_token else None,
                   oauth=bool(current_app.config["GITHUB_CLIENT_ID"]),
                   public_url=current_app.config["PUBLIC_URL"],
                   sync_seconds=current_app.config["SYNC_SECONDS"],
                   repos=[repo_json(r) for r in rows])


# ---- connecting GitHub ------------------------------------------------------
@bp.post("/github/token")
@login_required
def save_token():
    throttle()
    token = str(body().get("token", "")).strip()
    if not 20 <= len(token) <= 255 or not token.isascii():
        abort(400, "That does not look like a GitHub token.")
    try:
        login = github.viewer(token)["login"]
    except Exception as exc:
        abort(400, explain_error(exc))
    with svc().db.begin() as c:
        c.execute(update(users).where(users.c.id == current_user().id)
                  .values(github_login=login, github_token=svc().vault.seal(token)))
    return jsonify(github=login)


@bp.delete("/github/token")
@login_required
def forget_token():
    with svc().db.begin() as c:
        c.execute(update(users).where(users.c.id == current_user().id)
                  .values(github_token=None, github_login=None, github_id=None
                          if current_user().password_hash else current_user().github_id))
        c.execute(update(repos).where(repos.c.user_id == current_user().id)
                  .values(auto_label=False, auto_comment=False))   # nothing can write without a token
    return jsonify(ok=True)


@bp.get("/github/repos")
@login_required
def github_repos():
    token = svc().token(current_user().id) or abort(400, "Connect GitHub first.")
    try:
        return jsonify(repos=github.my_repos(token))
    except Exception as exc:
        abort(502, explain_error(exc))


# ---- repositories -----------------------------------------------------------
def install_webhook(repo_id, name, token):
    """Instant updates when the app has a public https address. Else: polling."""
    base = current_app.config["PUBLIC_URL"]
    if not (token and base.startswith("https://")):
        return
    secret = secrets.token_hex(24)
    try:
        hook_id = github.create_hook(name, f"{base}/webhooks/github/{repo_id}", secret, token)
    except Exception:        # not an admin of the repo: the timer still syncs it
        return
    with svc().db.begin() as c:
        c.execute(update(repos).where(repos.c.id == repo_id)
                  .values(hook_id=hook_id, hook_secret=svc().vault.seal(secret)))


@bp.post("/repos")
@login_required
def add_repo():
    throttle()
    name = str(body().get("name", "")).strip().removeprefix("https://github.com/").strip("/")
    if not REPO.match(name) or ".." in name:
        abort(400, "Use the form owner/name, for example pallets/flask.")
    token = svc().token(current_user().id)
    try:
        name = github.repo_info(name, token)["full_name"]
    except Exception as exc:
        abort(502, explain_error(exc))
    with svc().db.begin() as c:
        mine = repos.c.user_id == current_user().id
        if c.scalar(select(repos.c.id).where(mine, repos.c.full_name == name)):
            abort(400, "That repository is already on your list.")
        if c.scalar(select(func.count()).select_from(repos).where(mine)) >= 10:
            abort(400, "The limit is 10 repositories.")
        repo_id = c.execute(insert(repos).values(user_id=current_user().id, full_name=name)
                            ).inserted_primary_key[0]
    install_webhook(repo_id, name, token)
    try:
        svc().sync(repo_id)
    except Exception:
        pass                  # the reason is shown on the repository
    return jsonify(repo=repo_json(own_repo(repo_id)))


@bp.post("/sample")
@login_required
def sample():
    throttle()
    return jsonify(repo=repo_json(own_repo(svc().add_sample(current_user().id))))


@bp.patch("/repos/<int:repo_id>")
@login_required
def repo_settings(repo_id):
    repo = own_repo(repo_id)
    values = {k: body()[k] for k in ("auto_label", "auto_comment")
              if isinstance(body().get(k), bool)}
    if any(values.values()) and (repo.is_sample or not svc().token(current_user().id)):
        abort(400, "Connect GitHub and pick a real repository first.")
    if values:
        with svc().db.begin() as c:
            c.execute(update(repos).where(repos.c.id == repo_id).values(**values))
    return jsonify(repo=repo_json(own_repo(repo_id)))


@bp.delete("/repos/<int:repo_id>")
@login_required
def remove_repo(repo_id):
    repo = own_repo(repo_id)
    token = svc().token(current_user().id)
    if repo.hook_id and token:
        try:
            github.delete_hook(repo.full_name, repo.hook_id, token)
        except Exception:
            pass
    with svc().lock(repo_id), svc().db.begin() as c:
        c.execute(delete(repos).where(repos.c.id == repo_id))
    return jsonify(ok=True)


@bp.post("/repos/<int:repo_id>/sync")
@login_required
def sync(repo_id):
    throttle()
    own_repo(repo_id)
    try:
        added = svc().sync(repo_id)
    except Exception as exc:
        abort(502, explain_error(exc))
    return jsonify(added=added)


# ---- issues -----------------------------------------------------------------
@bp.get("/repos/<int:repo_id>/issues")
@login_required
def list_issues(repo_id):
    repo = own_repo(repo_id)
    with svc().db.connect() as c:
        rows = c.execute(select(issues).where(issues.c.repo_id == repo_id,
                                              issues.c.state == "open")).all()
    views = [v for v in map(svc().view, rows) if v]
    views.sort(key=lambda v: ([b[1] for b in rules.BANDS].index(v["urgency"]["band"]),
                              -v["urgency"]["score"], v["number"]))
    return jsonify(repo=repo_json(repo), issues=views)


@bp.get("/issues/<int:issue_id>")
@login_required
def one_issue(issue_id):
    row = own_issue(issue_id)
    return jsonify(issue=svc().view(row), body=row.body)


@bp.patch("/issues/<int:issue_id>")
@login_required
def change_issue(issue_id):
    """The maintainer's say: change type or urgency, or mark as done."""
    row, data, values = own_issue(issue_id), body(), {}
    kind, key = data.get("type"), data.get("band")
    if kind is not None:
        if kind not in TYPES:
            abort(400, "Unknown type.")
        values["type_override"] = kind
    if key is not None:
        if key not in [b[1] for b in rules.BANDS]:
            abort(400, "Unknown urgency.")
        values["band_override"] = key
    if isinstance(data.get("done"), bool):
        values["done"] = data["done"]
    if values:
        with svc().db.begin() as c:
            c.execute(update(issues).where(issues.c.id == issue_id).values(**values))
    if kind in ("bug", "feature", "question"):     # teach your personal model
        throttle()
        with svc().db.begin() as c:
            uid = current_user().id
            same = (corrections.c.user_id == uid) & (corrections.c.title == row.title)
            if c.scalar(select(corrections.c.id).where(same)):
                c.execute(update(corrections).where(same).values(label=kind, updated_at=now()))
            else:
                c.execute(insert(corrections).values(user_id=uid, title=row.title,
                                                     body=row.body, label=kind))
    return jsonify(issue=svc().view(own_issue(issue_id)))


@bp.post("/issues/<int:issue_id>/apply")
@login_required
def apply_labels(issue_id):
    throttle()
    own_issue(issue_id)
    try:
        svc().push_labels(issue_id, with_comment=body().get("comment") is True)
    except PermissionError as exc:
        abort(400, str(exc))
    except Exception as exc:
        abort(502, explain_error(exc))
    return jsonify(issue=svc().view(own_issue(issue_id)))


@bp.post("/try")
@login_required
def try_one():
    """Triage pasted text without saving it."""
    throttle()
    title, text = body().get("title"), body().get("body") or ""
    if not isinstance(title, str) or not title.strip() or not isinstance(text, str):
        abort(400, "Enter a title.")
    result = svc().triager(current_user().id).triage(
        [{"number": 1, "title": title[:1000], "body": text[:20000]}])[0]
    return jsonify(issue=result)
