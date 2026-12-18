import hashlib
import hmac
import json
import os
import re
import datetime as dt
import time

import pytest

from tests import fake_github as fake
from triage import github
from web import create_app

TOKEN = fake.STATE["token"]


def stamp(minutes=0):
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")

CRASH = {"number": 1, "title": "App crashes on startup after upgrade",
         "body": "Segfault since 2.4.0. It used to work in 2.3.", "comments": 0,
         "created_at": "2026-12-01T00:00:00Z", "html_url": "https://github.com/octo/demo/issues/1"}
ASK = {"number": 2, "title": "How do I set the database url?", "body": "Which env variable?",
       "created_at": "2026-12-02T00:00:00Z"}


@pytest.fixture(scope="module")
def server():
    srv = fake.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture()
def app(tmp_path, server, monkeypatch):
    monkeypatch.setattr(github, "API", server)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    fake.STATE.update(issues=[CRASH, ASK], calls=[])
    from web import api, auth
    api.slow._hits.clear(); auth.attempts._hits.clear()   # limits are per process
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path}/t.db"   # set it to test Postgres
    application = create_app({"DATA_DIR": str(tmp_path), "DATABASE_URL": url,
                              "PUBLIC_URL": "https://triage.example.com"}, background=False)
    from web.db import meta
    engine = application.extensions["service"].db
    meta.drop_all(engine); meta.create_all(engine)                            # clean tables for every test
    return application


class Browser:
    """Test client that behaves like a browser: keeps cookies, sends the CSRF token."""
    def __init__(self, app):
        self.c = app.test_client()
        self.csrf = ""

    def page(self, path):
        r = self.c.get(path)
        m = re.search(r'name="csrf" content="([^"]+)"', r.get_data(as_text=True))
        self.csrf = m.group(1) if m else self.csrf
        return r

    def api(self, method, path, data=None):
        return getattr(self.c, method)(path, json=data, headers={"X-CSRF-Token": self.csrf})

    def register(self, email="a@example.com", password="correct horse"):
        self.page("/register")
        r = self.c.post("/register", data={"csrf": self.csrf, "name": "Ann", "email": email,
                                           "password": password})
        self.page("/app")
        return r


def test_pages_and_register_login_logout(app):
    b = Browser(app)
    assert b.page("/guide").status_code == 200
    assert b.c.get("/app").status_code == 302                       # signed-out: bounced to login
    assert b.register().status_code == 302
    assert b.page("/app").status_code == 200
    b.c.post("/logout", data={"csrf": b.csrf})
    assert b.c.get("/app").status_code == 302
    b.page("/login")
    bad = b.c.post("/login", data={"csrf": b.csrf, "email": "a@example.com", "password": "wrong"})
    assert bad.status_code == 401 and b"not right" in bad.data
    ok = b.c.post("/login", data={"csrf": b.csrf, "email": "a@example.com", "password": "correct horse"})
    assert ok.status_code == 302


def test_register_rules(app):
    b = Browser(app)
    b.page("/register")
    for form in ({"name": "", "email": "a@b.co", "password": "longenough"},
                 {"name": "A", "email": "nope", "password": "longenough"},
                 {"name": "A", "email": "a@b.co", "password": "short"}):
        assert b.c.post("/register", data={"csrf": b.csrf, **form}).status_code == 400
    assert b.register("dup@example.com").status_code == 302
    again = Browser(app)
    assert again.register("DUP@example.com").status_code == 400     # same email, any case


def test_csrf_is_required(app):
    b = Browser(app); b.register()
    assert b.c.post("/api/sample", json={}).status_code == 400
    assert b.api("post", "/api/sample", {}).status_code == 200


def test_sample_and_change_issue(app):
    b = Browser(app); b.register()
    repo = b.api("post", "/api/sample", {}).json["repo"]
    out = b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]
    assert len(out) == 40
    assert [i["urgency"]["score"] for i in out if i["urgency"]["band"] == "now"] == sorted(
        [i["urgency"]["score"] for i in out if i["urgency"]["band"] == "now"], reverse=True)
    one = out[-1]
    r = b.api("patch", f"/api/issues/{one['id']}", {"type": "question", "band": "now"}).json["issue"]
    assert r["type"] == "question" and r["urgency"]["band"] == "now" and r["urgency"]["manual"]
    assert b.api("patch", f"/api/issues/{one['id']}", {"type": "banana"}).status_code == 400
    b.api("patch", f"/api/issues/{one['id']}", {"done": True})
    assert len(b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]) == 40  # done stays in API, UI hides it
    # sample repos never write to GitHub
    assert b.api("post", f"/api/issues/{one['id']}/apply", {}).status_code == 400


def test_try_and_validation(app):
    b = Browser(app); b.register()
    r = b.api("post", "/api/try", {"title": "Crash: data loss on save", "body": "deletes my files"}).json["issue"]
    assert r["urgency"]["band"] == "now" and (r["type"] == "bug" or r["needs_review"])
    assert b.api("post", "/api/try", {"title": ""}).status_code == 400
    assert b.api("post", "/api/repos", {"name": "../etc"}).status_code == 400
    assert b.api("post", "/api/repos", {"name": "octo/missing"}).status_code == 502


def test_connect_add_sync_and_write_back(app):
    b = Browser(app); b.register()
    assert b.api("post", "/api/github/token", {"token": "x" * 30}).status_code == 400   # GitHub says 401
    assert b.api("post", "/api/github/token", {"token": TOKEN}).json["github"] == "octo"
    assert "gh" not in json.dumps(b.api("get", "/api/me").json).replace("github", "")  # token never returned
    repo = b.api("post", "/api/repos", {"name": "https://github.com/octo/demo/"}).json["repo"]
    assert repo["name"] == "octo/demo" and repo["webhook"]                # https site: webhook created
    issues = b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]
    assert {i["number"] for i in issues} == {1, 2} and not any(i["is_new"] for i in issues)
    crash = next(i for i in issues if i["number"] == 1)
    assert crash["urgency"]["band"] in ("now", "week") and crash["type"] == "bug"

    # turning on automation must not label the backlog
    b.api("patch", f"/api/repos/{repo['id']}", {"auto_label": True, "auto_comment": True})
    b.api("post", f"/api/repos/{repo['id']}/sync")
    assert not [c for c in fake.STATE["calls"] if "/issues/1/labels" in c[1]]

    # a new issue arrives: found, labelled and commented automatically
    fake.STATE["issues"] = [{"number": 3, "title": "Security: token leaked in logs",
                             "body": "A password leak in debug logs", "created_at": stamp(1)},
                            CRASH, ASK]
    assert b.api("post", f"/api/repos/{repo['id']}/sync").json["added"] == 1
    posts = [c for c in fake.STATE["calls"] if c[0] == "POST" and c[1].endswith("/issues/3/labels")]
    assert posts and "urgency: fix now" in posts[-1][2]["labels"]
    assert any(c[1].endswith("/issues/3/comments") for c in fake.STATE["calls"])
    n = len(fake.STATE["calls"])
    b.api("post", f"/api/repos/{repo['id']}/sync")                       # second sync: nothing new to send
    assert not [c for c in fake.STATE["calls"][n:] if "/issues/3/" in c[1] and c[0] == "POST"]

    # maintainer override changes the label on GitHub and removes the outdated one
    row = next(i for i in b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"] if i["number"] == 3)
    b.api("patch", f"/api/issues/{row['id']}", {"band": "later"})
    b.api("post", f"/api/issues/{row['id']}/apply", {})
    assert any(c[0] == "DELETE" and "urgency%3A%20fix%20now" in c[1] for c in fake.STATE["calls"])

    # an issue that disappears from GitHub is closed here
    fake.STATE["issues"] = [CRASH]
    b.api("post", f"/api/repos/{repo['id']}/sync")
    assert len(b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]) == 1
    assert b.api("delete", f"/api/repos/{repo['id']}").status_code == 200
    assert any(c[0] == "DELETE" and c[1].endswith("/hooks/99") for c in fake.STATE["calls"])


def test_webhook(app):
    b = Browser(app); b.register()
    b.api("post", "/api/github/token", {"token": TOKEN})
    repo = b.api("post", "/api/repos", {"name": "octo/demo"}).json["repo"]
    b.api("patch", f"/api/repos/{repo['id']}", {"auto_label": True})
    svc = app.extensions["service"]
    from sqlalchemy import select
    from web.db import repos
    with svc.db.connect() as c:
        secret = svc.vault.open(c.scalar(select(repos.c.hook_secret).where(repos.c.id == repo["id"])))
    payload = json.dumps({"action": "opened", "repository": {"full_name": "octo/demo"},
                          "issue": {"number": 9, "title": "Crash on launch", "body": "segfault",
                                    "created_at": stamp(1)}}).encode()
    url = f"/webhooks/github/{repo['id']}"
    hdr = {"X-GitHub-Event": "issues", "Content-Type": "application/json"}
    c = app.test_client()
    assert c.post(url, data=payload, headers=hdr).status_code == 401
    assert c.post(url, data=payload, headers={**hdr, "X-Hub-Signature-256": "sha256=00"}).status_code == 401
    sig = "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    assert c.post(url, data=payload, headers={**hdr, "X-Hub-Signature-256": sig}).status_code == 202
    for _ in range(50):                      # handled in the background
        if any(x[1].endswith("/issues/9/labels") for x in fake.STATE["calls"]):
            break
        time.sleep(0.1)
    assert any(x[1].endswith("/issues/9/labels") for x in fake.STATE["calls"])
    assert 9 in [i["number"] for i in b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]]


def test_users_cannot_see_each_other(app):
    a, other = Browser(app), Browser(app)
    a.register("a@example.com"); other.register("o@example.com")
    repo = a.api("post", "/api/sample", {}).json["repo"]
    issue = a.api("get", f"/api/repos/{repo['id']}/issues").json["issues"][0]
    for method, path in (("get", f"/api/repos/{repo['id']}/issues"), ("delete", f"/api/repos/{repo['id']}"),
                         ("post", f"/api/repos/{repo['id']}/sync"), ("get", f"/api/issues/{issue['id']}"),
                         ("patch", f"/api/issues/{issue['id']}"), ("post", f"/api/issues/{issue['id']}/apply")):
        assert other.api(method, path, {}).status_code == 404, path
    assert other.api("get", "/api/me").json["repos"] == []
    assert Browser(app).c.get("/api/me").status_code == 401


def test_token_is_encrypted_at_rest(app):
    b = Browser(app); b.register()
    b.api("post", "/api/github/token", {"token": TOKEN})
    from sqlalchemy import text
    with app.extensions["service"].db.connect() as c:
        stored = c.scalar(text("select github_token from users"))
    assert stored and TOKEN not in stored


def test_security_headers(app):
    r = Browser(app).page("/login")
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


# ---- regressions for problems found in the security review ------------------

def connected(app, b):
    b.api("post", "/api/github/token", {"token": TOKEN})
    repo = b.api("post", "/api/repos", {"name": "octo/demo"}).json["repo"]
    b.api("patch", f"/api/repos/{repo['id']}", {"auto_label": True, "auto_comment": True})
    return repo


def test_old_issues_are_never_auto_labelled(app):
    b = Browser(app); b.register()
    repo = connected(app, b)
    old = {"number": 42, "title": "Crash in 2015", "body": "segfault", "created_at": "2015-01-01T00:00:00Z"}
    fake.STATE["issues"] = [old, CRASH, ASK]            # an old issue shows up later (e.g. slid into the window)
    b.api("post", f"/api/repos/{repo['id']}/sync")
    assert not [c for c in fake.STATE["calls"] if "/issues/42/" in c[1] and c[0] == "POST"]
    # a webhook for a reopened old issue is shown but not labelled
    from sqlalchemy import select
    from web import webhooks
    from web.db import repos
    svc = app.extensions["service"]
    webhooks.handle(svc, repo["id"], "reopened", github.normalize({**old, "number": 43}))
    assert not [c for c in fake.STATE["calls"] if "/issues/43/" in c[1] and c[0] == "POST"]


def test_closed_state_from_webhook_is_kept(app):
    b = Browser(app); b.register()
    repo = connected(app, b)
    from web import webhooks
    webhooks.handle(app.extensions["service"], repo["id"], "edited",
                    github.normalize({"number": 5, "title": "Old", "body": "x", "state": "closed",
                                      "created_at": "2015-01-01T00:00:00Z"}))
    assert 5 not in [i["number"] for i in b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"]]


def test_server_token_is_not_lent_to_users(app, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "SERVER-SECRET")
    b = Browser(app); b.register()
    b.api("post", "/api/repos", {"name": "octo/demo"})        # user has no token of their own
    assert fake.STATE["calls"] and all(c[3] is None for c in fake.STATE["calls"])


def test_cannot_squat_github_only_addresses(app):
    b = Browser(app); b.page("/register")
    r = b.c.post("/register", data={"csrf": b.csrf, "name": "X", "email": "777@github.invalid",
                                    "password": "longenough"})
    assert r.status_code == 400


def test_login_limit_survives_a_flood(app):
    from web import auth
    b = Browser(app); b.page("/login")
    for n in range(12):                                     # lock the victim's key
        b.c.post("/login", data={"csrf": b.csrf, "email": "victim@example.com", "password": "x"})
    for n in range(12000):                                  # flood with other emails
        auth.attempts.allow(("login", "9.9.9.9", f"e{n}@x.com"))
    locked = b.c.post("/login", data={"csrf": b.csrf, "email": "victim@example.com", "password": "x"})
    assert locked.status_code == 429


def test_disconnect_switches_automation_off(app):
    b = Browser(app); b.register()
    repo = connected(app, b)
    b.api("delete", "/api/github/token")
    shown = b.api("get", "/api/me").json["repos"][0]
    assert not shown["auto_label"] and not shown["auto_comment"]


def test_personal_model_refreshes_after_recorrection(app):
    b = Browser(app); b.register()
    repo = b.api("post", "/api/sample", {}).json["repo"]
    one = b.api("get", f"/api/repos/{repo['id']}/issues").json["issues"][0]
    svc = app.extensions["service"]
    b.api("patch", f"/api/issues/{one['id']}", {"type": "bug"}); uid = 1
    first = svc.triager(uid)
    b.api("patch", f"/api/issues/{one['id']}", {"type": "feature"})
    assert svc.triager(uid) is not first
