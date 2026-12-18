"""PART: engine. Joins the model, the rules and duplicate search into one result."""
from . import model as M
from . import rules
from .duplicates import find_duplicates
from .text import clean

SEVERE_BELOW = 0.60     # below this, assume it might be a bug when judging urgency
REVIEW_BELOW = 0.50      # model probability under which a human should look
LABELS = {"bug": "bug", "feature": "enhancement", "question": "question",
          "documentation": "documentation"}


def labels_for(result):
    """GitHub labels that describe a result (also used after manual changes)."""
    labels = [LABELS[result["type"]], "urgency: " + result["urgency"]["label"].lower()]
    if len(result["missing"]) >= 2:
        labels.append("needs-info")
    if result["duplicates"]:
        labels.append("possible-duplicate")
    if result["needs_review"]:
        labels.append("needs-triage")
    return labels


class Triager:
    def __init__(self, model=None):
        self.model = model or M.load()

    def triage(self, issues, existing=()):
        """`issues` are dicts, oldest first: number, title, body, and optionally
        url, reactions, comments, days_open."""
        issues = [dict(i) for i in issues]
        if not issues:
            return []
        texts = [clean(i.get("title"), i.get("body")) for i in issues]
        probs = self.model.predict_proba(texts)
        classes = list(self.model.classes_)
        dups = find_duplicates(issues, existing)
        # how often each issue was reported again by later ones
        repeats = {}
        for found in dups:
            if found:
                repeats[found[0]["number"]] = repeats.get(found[0]["number"], 0) + 1

        results = []
        for issue, text, p, dup in zip(issues, texts, probs, dups):
            title, body = issue.get("title") or "", issue.get("body") or ""
            best = int(p.argmax())
            kind, conf, source = str(classes[best]), float(p[best]), "model"
            why = [str(w) for w in M.explain(self.model, text, kind)]
            if rules.is_documentation(title, text):
                kind, conf, source, why = "documentation", None, "rule", ["documentation wording"]
            urg = rules.urgency(text, kind, issue.get("reactions", 0), issue.get("comments", 0),
                                issue.get("days_open", 0), repeats.get(issue.get("number"), 0),
                                severe=kind == "bug" or (conf is not None and conf < SEVERE_BELOW))
            missing = rules.missing_info(body, kind)
            unsure = conf is not None and conf < REVIEW_BELOW
            result = {
                "number": issue.get("number"), "title": title, "url": issue.get("url"),
                "type": kind, "type_source": source,
                "confidence": None if conf is None else round(conf, 2),
                "evidence": why, "urgency": urg, "missing": missing,
                "duplicates": dup, "needs_review": unsure,
                "next_step": rules.next_step(kind, urg, missing, dup, unsure),
            }
            result["labels"] = labels_for(result)
            results.append(result)
        return results


def sort_queue(results):
    return sorted(results, key=lambda r: -r["urgency"]["score"])


def comment(result):
    """The note the bot leaves on a GitHub issue."""
    u = result["urgency"]
    sure = f" ({result['confidence']:.0%} sure)" if result["confidence"] else ""
    lines = ["**Automated triage** (a maintainer may change this)", "",
             f"- Type: `{result['type']}`{sure}",
             f"- Urgency: **{u['label']}** ({u['score']}/100). Why: "
             + "; ".join(f["name"] for f in u["factors"])]
    if result["duplicates"]:
        lines.append("- Possibly related: " + ", ".join(
            f"#{d['number']}" for d in result["duplicates"] if d["number"]))
    if len(result["missing"]) >= 2:
        lines.append("\nTo help us fix this, please add: " + ", ".join(result["missing"]) + ".")
    return "\n".join(lines)
