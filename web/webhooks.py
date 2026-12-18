"""PART: webhooks. GitHub calls this the moment an issue is opened or changed."""
from flask import Blueprint, abort, current_app, request
from sqlalchemy import select, update

from triage import github

from .db import issues, repos
from .security import valid_signature

bp = Blueprint("webhooks", __name__, url_prefix="/webhooks")
ACTIONS = ("opened", "edited", "reopened", "closed", "deleted")


def handle(service, repo_id, action, issue):
    """Runs in the background so GitHub gets its answer immediately."""
    with service.lock(repo_id):
        if action in ("closed", "deleted"):
            with service.db.begin() as c:
                c.execute(update(issues).where(issues.c.repo_id == repo_id,
                                               issues.c.number == issue["number"])
                          .values(state="closed"))
            return
        with service.db.connect() as c:
            since = c.scalar(select(repos.c.connected_at).where(repos.c.id == repo_id))
        # a reopened issue is old news: show it, but never label it automatically
        service.store(repo_id, [issue], since=None if action == "reopened" else since)
        service.retriage(repo_id)
        try:
            service.write_back(repo_id)
        except Exception:
            current_app_log(repo_id)


def current_app_log(repo_id):
    import logging
    logging.getLogger("triage").exception("could not write labels for repo %s", repo_id)


@bp.post("/github/<int:repo_id>")
def github_event(repo_id):
    service = current_app.extensions["service"]
    with service.db.connect() as c:
        repo = c.execute(select(repos).where(repos.c.id == repo_id)).first()
    secret = service.vault.open(repo.hook_secret) if repo else None
    if not secret or not valid_signature(secret, request.get_data(),
                                         request.headers.get("X-Hub-Signature-256")):
        abort(401, "Bad signature.")
    if request.headers.get("X-GitHub-Event") != "issues":
        return {"ok": True}                        # e.g. the initial "ping"
    data = request.get_json(silent=True) or {}
    if data.get("repository", {}).get("full_name") != repo.full_name:
        abort(400, "Wrong repository.")
    if data.get("action") in ACTIONS and "issue" in data:
        current_app.extensions["jobs"].submit(
            handle, service, repo_id, data["action"], github.normalize(data["issue"]))
    return {"ok": True}, 202
