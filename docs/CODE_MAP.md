# Code map: which part is for what

Every file starts with a `PART:` line saying its job. Start here when you want to change something.

| I want to… | Edit |
|---|---|
| Change what counts as urgent, or the points | `triage/rules.py` (`SIGNALS`, `BASE`, `BANDS`) |
| Change the "next step" advice | `triage/rules.py` → `next_step` |
| Change the labels or their colours | `triage/engine.py` → `labels_for`, `triage/github.py` → `COLORS` |
| Change the bot's GitHub comment | `triage/engine.py` → `comment` |
| Improve type accuracy | `triage/model.py`, check with `python evaluate.py` |
| Change duplicate sensitivity | `triage/duplicates.py` → `THRESHOLD` |
| Add a page or endpoint | `web/auth.py` (pages) or `web/api.py` (JSON) |
| Change the screen | `web/templates/*.html`, `web/static/app.css`, `web/static/app.js` |
| Change keyboard shortcuts | bottom of `web/static/app.js` and the dialog in `app.html` |
| Add a table or column | `web/db.py` |

## Files

```
triage/                  The "brain". No web code. Usable on its own.
  text.py                Cleans raw issue markdown (template comments, images, links)
  model.py               bug / feature / question classifier. Train, save, explain
  rules.py               Documentation detection, 0-100 urgency, missing info, next step
  duplicates.py          Finds earlier issues that look the same
  engine.py              Combines the above into one result per issue
  github.py              Every call to GitHub's API (read issues, labels, comments, webhooks)
web/                     The product
  __init__.py            Builds the app, security headers, background sync timer
  db.py                  Tables: users, repos, issues, corrections
  security.py            Secret key, token encryption, CSRF, rate limit, webhook signature
  auth.py                Register, sign in, GitHub OAuth, page routes
  api.py                 What the dashboard calls. Every query is limited to the signed-in user
  webhooks.py            Receives "issue opened" from GitHub and triages it at once
  service.py             Sync from GitHub, triage, save, write labels back, per-user model
  templates/ static/     Pages, styles, script
action.py                Alternative: run inside GitHub Actions, no server (see README)
wsgi.py  run.py          Production and local entry points
evaluate.py              Reproduces the accuracy numbers
tests/                   Automated tests with a fake GitHub
```

## One issue's journey

1. GitHub tells us (webhook) or the timer asks (poll) → `service.sync` / `webhooks.handle`
2. Saved in `issues` → `service.store`
3. `engine.Triager.triage`: clean text → model guesses type → rules score urgency → duplicates
4. Result saved as JSON on the issue → `service.retriage`
5. If the repo has auto-label on and the issue is new → `service.write_back` → `github.apply`
6. The dashboard shows it; your changes are kept in `type_override` / `band_override` and win over the bot.

## Safety rules the code follows

- The bot only **adds labels and comments**. It never closes or edits an issue.
- Issues that existed before you connected a repository are never labelled automatically.
- GitHub tokens are encrypted in the database and never sent to the browser.
- Text from issues is shown with `textContent`, never as HTML.
