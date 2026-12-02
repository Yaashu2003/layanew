"""Compare live Laya with TF-IDF logistic-regression ticket baselines.

Run from this project directory with DS_ADAPTER=laya:
    python scripts/benchmark_tickets.py [--limit N]

Uses a deterministic stratified 80/20 split. Laya is evaluated zero-shot on the
held-out split; the classical baseline is trained with 50, 100, or all available
training labels. Results are checkpointed as JSON while Laya is running.
"""
import argparse
import json
import pathlib
import sys

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app import features as F
from app.gateway import gateway

QUESTIONS = {
    "department": ("label_dept", ["Billing", "Technical", "Account", "Other"]),
    "action": ("label_action", ["No action", "Request info", "Escalate", "Refund"]),
    "urgency": ("label_urgency", ["Low", "Medium", "High", "Critical"]),
}
OUT = pathlib.Path(__file__).resolve().parent.parent / "runtime" / "ticket_benchmark.json"
PREDICTIONS = pathlib.Path(__file__).resolve().parent.parent / "runtime" / "ticket_laya_predictions.json"


def calibration(probs, y, bins=10):
    conf = probs.max(axis=1)
    pred = probs.argmax(axis=1)
    correct = (pred == y).astype(float)
    ece = 0.0
    for lo in np.linspace(0, 1, bins, endpoint=False):
        hi = lo + 1 / bins
        mask = (conf >= lo) & (conf < hi if hi < 1 else conf <= hi)
        if mask.any():
            ece += float(mask.mean()) * abs(float(correct[mask].mean()) - float(conf[mask].mean()))
    onehot = np.eye(probs.shape[1])[y]
    return {"ece": round(ece, 4), "brier": round(float(np.mean(np.sum((probs - onehot) ** 2, axis=1))), 4)}


def score(y, pred, probs, ambiguous, options):
    yi = np.asarray([options.index(v) for v in y], dtype=int)
    return {
        "n": int(len(y)),
        "accuracy": round(float(accuracy_score(y, pred)), 4),
        "macro_f1": round(float(f1_score(y, pred, average="macro", zero_division=0)), 4),
        "accuracy_ambiguous": round(float(accuracy_score(y[ambiguous], pred[ambiguous])), 4) if ambiguous.any() else None,
        **calibration(probs, yi),
    }


def balanced_subset(indices, labels, n, seed):
    if n >= len(indices):
        return indices
    return train_test_split(indices, train_size=n, random_state=seed, stratify=labels)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="limit dataset rows (useful for a short smoke run)")
    parser.add_argument("--output", type=pathlib.Path, default=OUT)
    args = parser.parse_args()
    df = F.tickets().copy()
    if args.limit:
        df = df.head(args.limit).copy()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {"adapter": None, "simulated": None, "n": len(df), "seed": 41, "questions": {}}

    model = gateway()
    report["adapter"], report["simulated"] = model.adapter.name, model.adapter.simulated
    if model.adapter.simulated:
        raise SystemExit("Ticket benchmark requires DS_ADAPTER=laya; refusing to report mock outputs as Laya.")

    # One multi-question model call per ticket; checkpoint to resume long CPU runs.
    qdefs = F.questions(F.TICKET_QUESTIONS)
    laya = json.loads(PREDICTIONS.read_text()) if PREDICTIONS.exists() else {}
    for i, row in df.iterrows():
        tid = str(row.ticket_id)
        if tid not in laya:
            answers = model.decide({"body": row.text}, qdefs, tag="benchmark-ticket")["answers"]
            laya[tid] = {q: {"choice": answers[q]["choice"], "probabilities": answers[q]["probabilities"]}
                         for q in F.TICKET_QUESTIONS}
            if len(laya) % 25 == 0:
                PREDICTIONS.write_text(json.dumps(laya))
        if (i + 1) % 100 == 0:
            print(f"Laya predictions: {i + 1}/{len(df)}")
    PREDICTIONS.write_text(json.dumps(laya))

    for qi, (q, (label_col, options)) in enumerate(QUESTIONS.items()):
        y_all = df[label_col].to_numpy()
        indices = np.arange(len(df))
        tr, te = train_test_split(indices, test_size=0.2, random_state=41, stratify=y_all)
        labels = np.asarray(options)
        ytr, yte = y_all[tr], y_all[te]
        ambiguous = df.iloc[te].ambiguous.to_numpy().astype(bool)
        baseline = {}
        for n in (50, 100, len(tr)):
            fit_idx = balanced_subset(tr, y_all[tr], min(n, len(tr)), 100 + qi + n)
            pipe = make_pipeline(
                TfidfVectorizer(ngram_range=(1, 2), min_df=1, max_features=50000, sublinear_tf=True),
                LogisticRegression(max_iter=1500, random_state=41),
            )
            pipe.fit(df.iloc[fit_idx].text, y_all[fit_idx])
            raw = pipe.predict_proba(df.iloc[te].text)
            probs = np.zeros((len(te), len(options)), dtype=float)
            for j, cls in enumerate(pipe[-1].classes_):
                probs[:, options.index(cls)] = raw[:, j]
            pred = labels[probs.argmax(axis=1)]
            baseline[f"{len(fit_idx)} labels"] = score(yte, pred, probs, ambiguous, options)

        laya_probs, laya_pred = [], []
        for i in te:
            tid = str(df.iloc[i].ticket_id)
            item = laya[tid][q]
            laya_pred.append(item["choice"])
            laya_probs.append([float(item["probabilities"].get(opt, 0)) for opt in options])
        probs = np.asarray(laya_probs)
        # Normalize to accommodate a model answer with omitted zero-probability options.
        probs = probs / np.maximum(probs.sum(axis=1, keepdims=True), 1e-12)
        pred = np.asarray(laya_pred)
        report["questions"][q] = {
            "options": options,
            "test_rows": int(len(te)),
            "baseline": baseline,
            "laya_zero_shot": score(yte, pred, probs, ambiguous, options),
        }
        args.output.write_text(json.dumps(report, indent=2))
        print(f"{q}: Laya {report['questions'][q]['laya_zero_shot']} | baseline keys {list(baseline)}")
    args.output.write_text(json.dumps(report, indent=2))
    print(f"Saved {args.output}")


if __name__ == "__main__":
    main()
