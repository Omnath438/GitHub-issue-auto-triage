"""Issue type classifier: TF-IDF (words + characters) into logistic regression."""
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from .text import clean

ROOT = Path(__file__).resolve().parent.parent
MODEL_PATH = ROOT / "model.joblib"
TRAIN_CSV = ROOT / "data" / "issues_train.csv"
FEEDBACK_CSV = ROOT / "data" / "feedback.csv"   # maintainer corrections


def build_pipeline(C=1.0):
    features = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True,
                                 max_features=60000)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3,
                                 sublinear_tf=True, max_features=60000)),
    ])
    return Pipeline([("tfidf", features),
                     ("clf", LogisticRegression(C=C, max_iter=3000))])


def load_frame(path):
    df = pd.read_csv(path)
    return [clean(t, b) for t, b in zip(df.title, df.body)], df.label.tolist()


def train(save=True):
    X, y = load_frame(TRAIN_CSV)
    if FEEDBACK_CSV.exists():
        fx, fy = load_frame(FEEDBACK_CSV)
        X += fx * 3          # corrections count more than the public data
        y += fy * 3
    model = build_pipeline().fit(X, y)
    if save:
        joblib.dump(model, MODEL_PATH)
    return model


def load():
    """Load the saved model, training it first if needed (takes seconds)."""
    if MODEL_PATH.exists():
        try:
            return joblib.load(MODEL_PATH)
        except Exception:     # saved by a different scikit-learn version
            pass
    return train()


def explain(model, text, label, k=6):
    """Words that pushed the model towards `label`."""
    union, clf = model.named_steps["tfidf"], model.named_steps["clf"]
    words = dict(union.transformer_list)["word"]
    vec = words.transform([text])
    n = len(words.vocabulary_)        # word features come first in the union
    weights = clf.coef_[list(clf.classes_).index(label)][:n]
    contrib = vec.multiply(weights).toarray()[0]
    names = words.get_feature_names_out()
    order = np.argsort(contrib)[::-1]
    return [names[i] for i in order[:k] if contrib[i] > 0]
