"""PART: GitHub. Every call to GitHub's REST API lives in this file."""
import os
from urllib.parse import quote

import requests

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
COLORS = {"bug": "d73a4a", "enhancement": "a2eeef", "question": "d876e3",
          "documentation": "0075ca", "urgency: fix now": "b60205",
          "urgency: this week": "d93f0b", "urgency: plan it": "1d76db",
          "urgency: whenever": "c2e0c6", "needs-info": "ededed",
          "possible-duplicate": "cfd3d7", "needs-triage": "5319e7"}
MAX_PAGES = 3   # up to 300 open items per sync


def _session(token=None):
    s = requests.Session()
    s.headers["Accept"] = "application/vnd.github+json"
    # The caller passes the token. The server's own environment is never used here,
    # or users could read private repositories with the operator's credentials.
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def _call(method, path, token, ok=(), **kw):
    r = getattr(_session(token), method)(f"{API}{path}", timeout=20, **kw)
    if r.status_code not in ok:
        r.raise_for_status()
    return r


def normalize(raw):
    return {"number": raw.get("number"), "title": raw.get("title") or "",
            "body": raw.get("body") or "", "url": raw.get("html_url"),
            "comments": raw.get("comments", 0), "created_at": raw.get("created_at"),
            "reactions": (raw.get("reactions") or {}).get("total_count", 0),
            "state": raw.get("state") or "open"}


def fetch_open(repo, token=None):
    """Return (issues, complete). `complete` is False if there were more pages."""
    out = []
    for page in range(1, MAX_PAGES + 1):
        batch = _call("get", f"/repos/{repo}/issues", token,
                      params={"state": "open", "per_page": 100, "page": page}).json()
        # the issues endpoint also returns pull requests
        out += [normalize(i) for i in batch if "pull_request" not in i]
        if len(batch) < 100:
            return out, True
    return out, False


def open_issues(repo, limit=30, token=None):
    return fetch_open(repo, token)[0][:limit]


def viewer(token):
    return _call("get", "/user", token).json()


def my_repos(token):
    rows = _call("get", "/user/repos", token,
                 params={"per_page": 100, "sort": "pushed"}).json()
    return [r["full_name"] for r in rows]


def repo_info(repo, token=None):
    return _call("get", f"/repos/{repo}", token).json()


def create_hook(repo, url, secret, token):
    """Ask GitHub to notify `url` about issue events. Returns the hook id."""
    return _call("post", f"/repos/{repo}/hooks", token, json={
        "name": "web", "active": True, "events": ["issues"],
        "config": {"url": url, "content_type": "json", "secret": secret}}).json()["id"]


def delete_hook(repo, hook_id, token):
    _call("delete", f"/repos/{repo}/hooks/{hook_id}", token, ok=(404,))


def apply(repo, number, labels, body=None, token=None, remove=()):
    """Add `labels`, take away the bot's outdated `remove` labels, maybe comment."""
    for name in labels:       # 422 means the label already exists
        _call("post", f"/repos/{repo}/labels", token, ok=(422,),
              json={"name": name, "color": COLORS.get(name, "ededed")})
    for name in remove:
        _call("delete", f"/repos/{repo}/issues/{number}/labels/{quote(name, safe='')}",
              token, ok=(404,))
    _call("post", f"/repos/{repo}/issues/{number}/labels", token, json={"labels": labels})
    if body:
        _call("post", f"/repos/{repo}/issues/{number}/comments", token, json={"body": body})
