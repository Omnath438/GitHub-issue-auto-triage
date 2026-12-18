"""PART: service. Sync issues from GitHub, triage them, save, write labels back."""
import datetime as dt
import logging
import threading
from collections import OrderedDict

import pandas as pd
import requests
from sqlalchemy import delete, func, insert, select, update

from triage import github, model as M, rules
from triage.engine import Triager, comment, labels_for
from triage.text import clean

from .db import corrections, issues, now, repos, users

log = logging.getLogger("triage")


def explain_error(exc):
    """A sentence a person can act on."""
    if isinstance(exc, requests.HTTPError):
        code = exc.response.status_code
        return {401: "GitHub rejected the token. Reconnect GitHub in Settings.",
                403: "GitHub refused: missing permission or rate limit. Connect GitHub or try later.",
                404: "Repository not found, or your token cannot see it.",
                422: "GitHub could not do that (is the webhook already there?)."
                }.get(code, f"GitHub returned error {code}.")
    if isinstance(exc, requests.RequestException):
        return "Could not reach GitHub. Check the internet connection."
    return "Something went wrong. See the server log."


def parse(stamp):
    return dt.datetime.fromisoformat(stamp.replace("Z", "+00:00")).replace(tzinfo=None)


def days_since(stamp):
    return max(0, (now() - parse(stamp)).days) if stamp else 0


class Service:
    def __init__(self, engine, vault):
        self.db, self.vault = engine, vault
        self.base = Triager()
        self._models = OrderedDict()         # user_id -> (number of corrections, Triager)
        self._locks = {}                     # one sync at a time per repository
        self._guard = threading.Lock()

    # ---- helpers ------------------------------------------------------------
    def lock(self, repo_id):
        with self._guard:
            return self._locks.setdefault(repo_id, threading.RLock())

    def token(self, user_id):
        with self.db.connect() as c:
            blob = c.scalar(select(users.c.github_token).where(users.c.id == user_id))
        return self.vault.open(blob)

    def triager(self, user_id):
        """The shared model, or a personal one if this user has corrected it."""
        with self.db.connect() as c:
            count = tuple(c.execute(select(func.count(), func.max(corrections.c.updated_at))
                                    .where(corrections.c.user_id == user_id)).one())
            if not count[0]:
                return self.base
            cached = self._models.get(user_id)
            if cached and cached[0] == count:       # changes whenever a correction is added or edited
                return cached[1]
            rows = c.execute(select(corrections).where(corrections.c.user_id == user_id)).all()
        frame = pd.read_csv(M.TRAIN_CSV)
        x = [clean(t, b) for t, b in zip(frame.title, frame.body)]
        y = frame.label.tolist()
        for r in rows:                       # corrections count more than public data
            x += [clean(r.title, r.body)] * 3
            y += [r.label] * 3
        t = Triager(M.build_pipeline().fit(x, y))
        self._models[user_id] = (count, t)
        while len(self._models) > 20:
            self._models.popitem(last=False)
        return t

    # ---- sync ---------------------------------------------------------------
    def sync(self, repo_id):
        """Pull open issues from GitHub, store them and triage. Returns new count."""
        with self.lock(repo_id):
            with self.db.connect() as c:
                repo = c.execute(select(repos).where(repos.c.id == repo_id)).first()
            if not repo:
                return 0
            if repo.is_sample:
                self.retriage(repo_id)
                return 0
            try:
                found, complete = github.fetch_open(repo.full_name, self.token(repo.user_id))
                added = self.store(repo_id, found, since=repo.connected_at)
                if complete:                 # anything missing has been closed
                    self.close_missing(repo_id, [i["number"] for i in found])
                self.retriage(repo_id)
                self.write_back(repo_id)
                with self.db.begin() as c:
                    c.execute(update(repos).where(repos.c.id == repo_id)
                              .values(last_sync=now(), last_error=None))
                return added
            except Exception as exc:
                log.warning("sync of %s failed: %s", repo.full_name, exc)
                with self.db.begin() as c:
                    c.execute(update(repos).where(repos.c.id == repo_id)
                              .values(last_error=explain_error(exc)))
                raise

    def store(self, repo_id, found, since=None):
        """Save issues. An issue is "new" only if GitHub says it was opened after `since`
        (when the repo was connected), so the backlog is never labelled by accident."""
        added = 0
        with self.db.begin() as c:
            known = dict(c.execute(select(issues.c.number, issues.c.id)
                                   .where(issues.c.repo_id == repo_id)).all())
            for i in found:
                values = dict(title=i["title"][:1000], body=i["body"][:20000], url=i.get("url"),
                              comments=i.get("comments", 0), reactions=i.get("reactions", 0),
                              opened_at=i.get("created_at"), source=i.get("source"),
                              state=i.get("state") or "open")
                if i["number"] in known:
                    c.execute(update(issues).where(issues.c.id == known[i["number"]]).values(**values))
                else:
                    fresh = bool(since and i.get("created_at") and days_since(i["created_at"]) >= 0
                                 and parse(i["created_at"]) > since)
                    c.execute(insert(issues).values(repo_id=repo_id, number=i["number"],
                                                    is_new=fresh, **values))
                    added += 1
        return added

    def close_missing(self, repo_id, open_numbers):
        with self.db.begin() as c:
            c.execute(update(issues).where(issues.c.repo_id == repo_id,
                                           issues.c.number.not_in(open_numbers or [-1]))
                      .values(state="closed"))

    def retriage(self, repo_id):
        with self.db.connect() as c:
            user_id = c.scalar(select(repos.c.user_id).where(repos.c.id == repo_id))
            rows = c.execute(select(issues).where(issues.c.repo_id == repo_id,
                                                  issues.c.state == "open")
                             .order_by(issues.c.number)).all()
        payload = [{"number": r.number, "title": r.title, "body": r.body, "url": r.url,
                    "comments": r.comments, "reactions": r.reactions,
                    "days_open": days_since(r.opened_at)} for r in rows]
        results = self.triager(user_id).triage(payload)
        with self.db.begin() as c:
            for row, result in zip(rows, results):
                if row.result != result:
                    c.execute(update(issues).where(issues.c.id == row.id)
                              .values(result=result, updated_at=now()))

    # ---- reading and writing back -------------------------------------------
    @staticmethod
    def view(row):
        """Stored result plus whatever the maintainer changed by hand."""
        r = dict(row.result or {})
        if not r:
            return None
        if row.type_override:
            r.update(type=row.type_override, type_source="you", confidence=None, needs_review=False)
        if row.band_override:
            r["urgency"] = {**r["urgency"], **rules.band(row.band_override), "manual": True}
        r["labels"] = labels_for(r)
        r.update(id=row.id, state=row.state, done=row.done, is_new=row.is_new,
                 source=row.source, on_github=row.applied_labels == r["labels"],
                 opened_at=row.opened_at)
        return r

    def push_labels(self, issue_id, with_comment=False):
        """Put this issue's labels on GitHub. One writer per repository at a time,
        so a click and a background sync can never post the same comment twice."""
        with self.db.connect() as c:
            repo_id = c.scalar(select(issues.c.repo_id).where(issues.c.id == issue_id))
        with self.lock(repo_id):
            self._push(issue_id, with_comment)

    def _push(self, issue_id, with_comment):
        with self.db.connect() as c:
            row = c.execute(select(issues).where(issues.c.id == issue_id)).first()
            repo = c.execute(select(repos).where(repos.c.id == row.repo_id)).first()
        token = self.token(repo.user_id)
        if repo.is_sample or not token:
            raise PermissionError("Connect GitHub and use a real repository to write labels.")
        r = self.view(row)
        if not r:
            raise PermissionError("This issue has not been triaged yet. Try again in a moment.")
        outdated = [x for x in (row.applied_labels or []) if x not in r["labels"]]
        note = comment(r) if with_comment and not row.commented else None
        github.apply(repo.full_name, row.number, r["labels"], note, token, remove=outdated)
        with self.db.begin() as c:
            c.execute(update(issues).where(issues.c.id == issue_id)
                      .values(applied_labels=r["labels"], commented=row.commented or bool(note)))

    def write_back(self, repo_id):
        """Auto-label, only for issues that arrived after the repo was connected."""
        with self.db.connect() as c:
            repo = c.execute(select(repos).where(repos.c.id == repo_id)).first()
            rows = c.execute(select(issues).where(issues.c.repo_id == repo_id,
                                                  issues.c.state == "open",
                                                  issues.c.is_new)).all()
        if not repo or not repo.auto_label or repo.is_sample:
            return
        for row in rows:
            r = self.view(row)
            if r and (row.applied_labels != r["labels"]
                      or (repo.auto_comment and not row.commented)):
                self.push_labels(row.id, with_comment=repo.auto_comment)

    # ---- sample data ----------------------------------------------------------
    def add_sample(self, user_id):
        """Real public issues (2023) from the test set the model never trained on."""
        frame = pd.read_csv(M.ROOT / "data" / "issues_test.csv").sample(frac=1, random_state=7)
        # a demo with no urgent issue is dull: always include some serious ones among the rest
        serious = [rules.urgency(clean(t, b), "bug")["score"] >= rules.BANDS[1][0]
                   for t, b in zip(frame.title, frame.body)]
        frame = pd.concat([frame[serious].head(10), frame[[not s for s in serious]].head(30)]
                          ).sample(frac=1, random_state=3).reset_index(drop=True)
        name = "sample/real-public-issues"
        with self.db.begin() as c:
            c.execute(delete(repos).where(repos.c.user_id == user_id, repos.c.full_name == name))
            repo_id = c.execute(insert(repos).values(user_id=user_id, full_name=name,
                                                     is_sample=True, last_sync=now())
                                ).inserted_primary_key[0]
        self.store(repo_id, [
            {"number": n, "title": str(x.title), "body": "" if pd.isna(x.body) else str(x.body),
             "source": x.repo} for n, x in enumerate(frame.itertuples(), 1)])
        self.retriage(repo_id)
        return repo_id
