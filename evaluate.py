"""Score the classifier on the NLBSE'24 test set (never used for training/tuning)."""
import json

import pandas as pd
from sklearn.metrics import classification_report, f1_score
from sklearn.model_selection import StratifiedKFold, cross_val_score

from triage.model import ROOT, build_pipeline
from triage.text import clean


def main():
    tr = pd.read_csv(ROOT / "data/issues_train.csv")
    te = pd.read_csv(ROOT / "data/issues_test.csv")
    for d in (tr, te):
        d["text"] = [clean(t, b) for t, b in zip(d.title, d.body)]

    cv = StratifiedKFold(5, shuffle=True, random_state=0)
    for C in (1, 4, 10):
        s = cross_val_score(build_pipeline(C), tr.text, tr.label, cv=cv, scoring="f1_macro")
        print(f"train CV  C={C:<3} macro-F1={s.mean():.3f}")

    pooled = build_pipeline().fit(tr.text, tr.label)
    pred = pooled.predict(te.text)
    print("\nOne shared model, held-out test set (1500 issues):")
    print(classification_report(te.label, pred, digits=3))

    per_repo = {}
    for repo, g in tr.groupby("repo"):
        t = te[te.repo == repo]
        m = build_pipeline().fit(g.text, g.label)
        per_repo[repo] = f1_score(t.label, m.predict(t.text), average="macro")
    avg = sum(per_repo.values()) / len(per_repo)
    print("One model per repo (the competition's protocol):")
    for r, s in per_repo.items():
        print(f"  {r:<24}{s:.3f}")
    print(f"  average                 {avg:.3f}")

    out = {"test_issues": len(te),
           "shared_model_macro_f1": round(f1_score(te.label, pred, average="macro"), 3),
           "per_repo_macro_f1": round(avg, 3)}
    (ROOT / "docs/metrics.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
