"""Train the local, offline directedness classifier for ORBIT's Presence Gate.

Data and the trained model live outside the code tree:
    C:\Users\YourName\\ORBIT_Data\\directedness\\

Every example in the data file appears in both Roman and Devanagari form.
The held-out split is fixed (random_state=42, 15%, stratified).
"""

from pathlib import Path

import joblib
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline

DATA_PATH = Path(r"C:\Users\mukul\ORBIT_Data\directedness\directedness_data.txt")
MODEL_PATH = Path(r"C:\Users\mukul\ORBIT_Data\directedness\directedness_model.joblib")
FORWARD_THRESHOLD = 0.75


def load_data():
    texts, labels = [], []
    for raw in DATA_PATH.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        label, text = raw.split("\t", 1)
        labels.append(label)
        texts.append(text)
    return texts, labels


def build_model():
    features = FeatureUnion(
        [
            ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), sublinear_tf=True)),
            ("char", TfidfVectorizer(analyzer="char", ngram_range=(3, 5), sublinear_tf=True)),
        ]
    )
    return Pipeline(
        [
            ("features", features),
            ("clf", LogisticRegression(max_iter=2000, C=5.0, random_state=42)),
        ]
    )


def main():
    texts, labels = load_data()
    x_train, x_test, y_train, y_test = train_test_split(
        texts, labels, test_size=0.15, random_state=42, stratify=labels
    )
    model = build_model()
    model.fit(x_train, y_train)

    idx = list(model.classes_).index("DIRECTED")
    p = model.predict_proba(x_test)[:, idx]
    pred = ["DIRECTED" if v >= 0.5 else "NOT" for v in p]
    acc = accuracy_score(y_test, pred)

    forward = [v >= FORWARD_THRESHOLD for v in p]
    tp = sum(1 for y, f in zip(y_test, forward) if y == "DIRECTED" and f)
    fn = sum(1 for y, f in zip(y_test, forward) if y == "DIRECTED" and not f)
    fp = sum(1 for y, f in zip(y_test, forward) if y == "NOT" and f)
    tn = sum(1 for y, f in zip(y_test, forward) if y == "NOT" and not f)

    print(f"DATA_PATH {DATA_PATH}")
    print(f"MODEL_PATH {MODEL_PATH}")
    print(f"TOTAL {len(texts)} DIRECTED {labels.count('DIRECTED')} NOT {labels.count('NOT')}")
    print(f"TRAIN {len(x_train)} TEST {len(x_test)} SEED 42 SPLIT 0.15")
    print(f"HELD_OUT_ACCURACY_0.5 {acc:.6f}")
    print(f"CONFUSION_AT_{FORWARD_THRESHOLD:.2f} TP={tp} FN={fn} FP={fp} TN={tn}")
    print(f"NOT_FORWARDED_AT_{FORWARD_THRESHOLD:.2f} {fp}")

    failures = [
        (y, v, t) for y, v, t in zip(y_test, p, x_test) if (y == "NOT" and v >= FORWARD_THRESHOLD)
    ]
    if failures:
        print("FAILING_NOT_LINES")
        for y, v, t in failures:
            print(f"  {y} p={v:.4f} text={t!r}")

    misses = [
        (y, v, t) for y, v, t in zip(y_test, p, x_test)
        if (v >= 0.5) != (y == "DIRECTED")
    ]
    if misses:
        print("MISCLASSIFIED_AT_0.5")
        for y, v, t in misses:
            print(f"  {y} p={v:.4f} text={t!r}")

    if acc >= 0.95 and fp == 0:
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(model, MODEL_PATH)
        print(f"SAVED {MODEL_PATH}")
        print("BAR PASS")
    else:
        print("BAR FAILED")
        raise SystemExit(2)


if __name__ == "__main__":
    main()
