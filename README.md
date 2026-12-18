# Issue Triage

A multi-user web app that connects to your GitHub repositories, sorts every open issue by **urgency** and **type**,
spots **duplicates**, asks reporters for **missing details**, and can **label new issues automatically**.
Explains every decision. Runs on a CPU, no paid API.

## Try it in two minutes

    ./start.sh            # Windows: double-click start.bat
    # then open http://127.0.0.1:5000, create an account, click "Try with real sample issues"

Needs Python 3.10+. Full walk-through for users: open **/guide** in the app. For developers see below.

## Use it with your own GitHub

1. Create a fine-grained token (guide: `docs/GITHUB_SETUP.md`, 2 minutes).
2. Paste it in the dashboard, add `owner/repo`, switch on **Label new issues on GitHub automatically**.
3. New issues are labelled within seconds (webhook, needs https) or within 2 minutes (timer).

## What you get

| | |
|---|---|
| Accounts | Register, sign in, sign out; optional "Continue with GitHub". Each user sees only their own data |
| Urgency | 0 to 100 score in four plain levels: **Fix now**, **This week**, **Plan it**, **Whenever**, with every reason and its points |
| Next step | One sentence telling the maintainer what to do with each issue |
| Type | bug / feature / question (model) and documentation (rules), with the key words behind it |
| Duplicates, missing info | Flagged, and the bot's comment asks the reporter for what is missing |
| Automation | Webhook or timer, labels and optional comment, only for issues that arrive after connecting |
| Human in charge | Change type or urgency (the change wins and is pushed to GitHub), mark done; type corrections train your own copy of the model |
| Keyboard | `j` `k` move, `1`-`4` urgency, `b` `f` `q` `o` type, `a` apply, `d` done, `/` search, `?` help |

## Documents

- `docs/GITHUB_SETUP.md` how to connect GitHub (token or sign-in button) and what each permission is for
- `docs/DEPLOY.md` putting it online, with the free-tier caveats
- `docs/CODE_MAP.md` which file does what, and one issue's journey through the code
- `docs/DEMO_SCRIPT.md` a 3-minute demo and likely questions

## Develop

    pip install -r requirements.txt pytest
    python -m pytest            # 10 tests with a fake GitHub, no internet needed
    python evaluate.py          # reproduces the model scores

## Accuracy, honestly

Type model, tested on 1,500 real issues it never trained on (React, TensorFlow, VS Code, Bitcoin, OpenCV;
[NLBSE'24](https://github.com/nlbse2024/issue-report-classification)): **0.785 macro-F1** with one shared model.
The published transformer baseline is 0.824. This one trains in seconds on a CPU and shows its key words.

On 300 real issues, urgency lands: 5% Fix now, 4% This week, 28% Plan it, 64% Whenever.

## Known limits

- **Urgency, documentation, duplicates and missing-info have no measured accuracy.** There is no labelled data for them.
  The rules are readable and tunable in `triage/rules.py`.
- Type is wrong about 1 time in 5. Unsure cases get a "check type" flag.
- English only. Duplicate search matches shared words, not meaning.
- No email verification or password reset yet (needs an email service). Add them before opening sign-up to the public.
- Run one process only. Free hosts sleep, so checks and webhooks pause (see `docs/DEPLOY.md`).
- Tested against a fake GitHub, not against live GitHub. Do one real run on a throwaway repository before relying on it.
- The first model download is not needed, but the training data in `data/` has its own licence (`data/DATASET_LICENSE`).

## Alternative: no server at all

`action.py` plus `.github/workflows/triage.yml` is a stand-alone GitHub Action that labels each new issue in a repository
with no hosting and no account. Copy `triage/`, `data/`, `action.py`, `requirements.txt` and the workflow into the repo.
