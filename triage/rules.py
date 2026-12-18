"""PART: rules. Documentation detection, urgency score, missing information, next step.

The public training data has no `documentation` class and no priority labels,
so these are rules. Every decision returns the reasons behind it, and the point
values below are the place to tune them for your own project.
"""
import re

DOC_TITLE = re.compile(
    r"^\s*\[?(docs?|documentation)\b[\]:(\- ]|\b(typos?|readme|docstrings?|documentation|broken link|dead link)\b"
    r"|\bdocs\b", re.I)
DOC_BODY = re.compile(
    r"\b(typo in|the (docs|documentation) (say|state|is|are|does|do)|documentation (is )?(missing|outdated|wrong|unclear)"
    r"|(update|fix|improve) (the )?(docs|documentation|readme))\b", re.I)
CRASH_IN_DOCS = re.compile(r"\b(crash(es|ed)?|segfault|traceback|exception)\b", re.I)

# ---- Urgency: a 0-100 score built from visible parts ------------------------

# Where every issue of a type starts.
BASE = {"bug": 25, "feature": 8, "question": 6, "documentation": 5}

# (points, plain-language reason, pattern). Impact found in the issue text.
SIGNALS = [
    (70, "Possible security risk", r"\b(security|vulnerabilit\w+|CVE-\d+|remote code execution|XSS|SQL injection|(password|token|credential)s? (leak|expos)\w*)"),
    (65, "People can lose data", r"\b(data loss|lost (all )?(of )?(my )?(data|work|files)|corrupt(s|ed|ion)?|(deletes?|deleted|overwrites?) (my |all |the |existing )*(files?|data))\b"),
    (45, "Crashes or freezes", r"\b(crash(es|ed|ing)?|segfault|segmentation fault|core dumped|freez(es|ing)|hangs?|deadlock|out of memory|OOM|memory leak)\b"),
    (25, "Used to work, now broken", r"\b(regression|used to work|worked (fine )?in|no longer works?|stopped working|after (upgrading|updating|the update))\b"),
    (25, "Stops people from using it", r"\b(blocker|blocking|cannot (build|install|start|launch|compile)|can't (build|install|start|launch|compile)|(build|install\w*) fail\w*|in production|urgent)\b"),
    (8, "Shows an error", r"\b(error|exception|traceback|stack ?trace)\b"),
]
SIGNALS = [(p, r, re.compile(x, re.I)) for p, r, x in SIGNALS]

# (lowest score, key, label shown to people, suggested response time)
BANDS = [(70, "now", "Fix now", "today"),
         (45, "week", "This week", "within 7 days"),
         (25, "plan", "Plan it", "this month"),
         (0, "later", "Whenever", "no deadline")]


def band(key):
    for _, k, label, respond in BANDS:
        if k == key:
            return {"band": k, "label": label, "respond": respond}
    raise KeyError(key)


def is_documentation(title, body_text):
    return bool(DOC_TITLE.search(title or "") or DOC_BODY.search(body_text)) \
        and not CRASH_IN_DOCS.search(title or "")


def urgency(text, kind, reactions=0, comments=0, days_open=0, duplicate_reports=0, severe=None):
    """Score = type + impact + how many people care + how long it has waited."""
    factors = [{"name": f"It is a {kind} report" if kind == "bug" else f"Type: {kind}",
                "points": BASE[kind]}]
    security = False
    # Severity words count in full for bugs, and also when the model is unsure of the type.
    severe = (kind == "bug") if severe is None else severe
    for points, reason, pattern in SIGNALS:
        hit = pattern.search(text)
        if not hit:
            continue
        is_security = reason == "Possible security risk"
        security = security or is_security
        # severity words matter much less outside bug reports
        pts = points if severe or is_security else min(points // 8, 5)
        factors.append({"name": f'{reason} ("{hit.group(0).strip()}")', "points": pts})
    if duplicate_reports:
        factors.append({"name": f"Reported again {duplicate_reports} more time(s)",
                        "points": min(24, 8 * duplicate_reports)})
    reach = min(20, 2 * reactions + comments)
    if reach:
        factors.append({"name": f"{reactions} reactions, {comments} comments", "points": reach})
    if days_open >= 14 and comments == 0:
        factors.append({"name": f"No reply for {days_open} days", "points": min(10, days_open // 14)})
    score = min(100, sum(f["points"] for f in factors))
    key = next(k for floor, k, _, _ in BANDS if score >= floor)
    return {"score": score, "factors": factors, "security": security, **band(key)}


def next_step(kind, urgency_, missing, duplicates, unsure):
    """One concrete thing the maintainer should do."""
    if urgency_["security"]:
        return "Treat as private: check it today and avoid discussing details in public."
    if duplicates:
        n = duplicates[0]["number"]
        return f"Compare with #{n}. If it is the same problem, link them and close this one."
    if len(missing) >= 2:
        return "Ask the reporter for: " + ", ".join(missing) + "."
    if unsure:
        return "Read it and confirm the type. The model is not sure."
    if urgency_["band"] == "now":
        return "Assign a developer today."
    return {"bug": "Reproduce it, then schedule the fix.",
            "feature": "Decide whether it fits the roadmap, and reply.",
            "question": "Answer, or point to the right documentation.",
            "documentation": "Fix the text. A good first issue for a newcomer."}[kind]


def missing_info(body, kind):
    """What a maintainer would have to ask for before working on a bug."""
    if kind != "bug":
        return []
    body = re.sub(r"<!--.*?-->", " ", body or "", flags=re.S)
    checks = {
        "steps to reproduce": r"(steps? to repro|repro steps|reproduc\w+|to reproduce|^\s*1[.)] )",
        "version or environment": r"(version|environment|\bOS\b|windows|linux|mac ?os|ubuntu|browser|\bv?\d+\.\d+\.\d+)",
        "expected vs actual behaviour": r"(expected|actual|current behaviou?r|should |instead)",
    }
    return [k for k, p in checks.items() if not re.search(p, body, re.I | re.M)]
