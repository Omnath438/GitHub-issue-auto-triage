"""Likely-duplicate search by TF-IDF cosine similarity."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel

from .text import clean

THRESHOLD = 0.35


def find_duplicates(issues, existing=(), threshold=THRESHOLD, top=3):
    """For each issue, the earlier/existing issues that look like it.

    `issues` and `existing` are dicts with title, body and optionally number.
    Returns one list per issue.
    """
    pool = list(existing) + list(issues)
    if len(pool) < 2:
        return [[] for _ in issues]
    texts = [clean(p.get("title"), p.get("body")) for p in pool]
    m = TfidfVectorizer(stop_words="english", ngram_range=(1, 2),
                        sublinear_tf=True).fit_transform(texts)
    offset, out = len(list(existing)), []
    for i in range(len(issues)):
        row = offset + i
        sims = linear_kernel(m[row], m)[0]
        # only point backwards, so the first report is never called the duplicate
        cands = [(sims[j], j) for j in range(len(pool))
                 if j != row and (j < offset or j < row) and sims[j] >= threshold]
        out.append([{"number": pool[j].get("number"), "title": pool[j].get("title"),
                     "similarity": round(float(s), 2)}
                    for s, j in sorted(cands, reverse=True)[:top]])
    return out
