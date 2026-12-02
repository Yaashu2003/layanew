"""Evaluate real Laya's anomaly abstention on 100 cold + 100 established events.

Run with DS_ADAPTER=laya python scripts/evaluate_cold_anomaly.py. The JSONL
checkpoint permits the CPU run to resume; each completed normalized answer is
also printed for inspection.
"""
import json
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app import anomaly as AN, features as F, policy as P
from app.gateway import gateway

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "runtime" / "cold_anomaly_200.json"
CHECKPOINT = ROOT / "runtime" / "cold_anomaly_200.jsonl"
N_PER_GROUP = 100
FLAG_LINE = 0.5
TRUTH_ANOMALY = {"normal": "Normal", "unusual": "Unusual", "suspicious": "Suspicious", "insufficient": "Insufficient information"}


def main():
    gw = gateway()
    if gw.adapter.simulated:
        raise SystemExit("This evaluation requires DS_ADAPTER=laya; refusing to label mock outputs as real-model results.")
    tx = F.transactions().copy()
    bases = {c: F.baseline_of(c) for c in tx.customer_id.unique()}
    tx["history_days"] = tx.customer_id.map(lambda c: bases[c]["history_days"])
    cold = tx[tx.history_days < 30].sample(N_PER_GROUP, random_state=41)
    established = tx[tx.history_days >= 30].sample(N_PER_GROUP, random_state=42)
    sample = pd.concat([cold.assign(history_group="under_30_days"), established.assign(history_group="30_days_or_more")])
    answers = {}
    if CHECKPOINT.exists():
        for line in CHECKPOINT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                item = json.loads(line); answers[item["event_id"]] = item
    q = F.questions(["anomaly"])
    with CHECKPOINT.open("a", encoding="utf-8") as f:
        for row in sample.itertuples():
            if row.event_id in answers:
                continue
            base = bases[row.customer_id]
            attrs = F.attrs_of(row._asdict())
            state = F.tx_state(attrs, base, row.text)
            raw = gw.decide(state, q, tag="cold-anomaly-200")["answers"]["anomaly"]
            item = {"event_id": row.event_id, "history_group": row.history_group, "kind": row.kind,
                    "truth_anomaly": row.truth_anomaly, "truth_decision": row.truth_decision,
                    "history_days": int(row.history_days), "stat_score": AN.stat_score(attrs, base),
                    "raw_answer": raw}
            answers[row.event_id] = item
            f.write(json.dumps(item) + "\n"); f.flush()
            print(json.dumps(item, ensure_ascii=False))

    df = pd.DataFrame(answers.values())
    if len(df) != 2 * N_PER_GROUP:
        raise RuntimeError(f"Expected {2 * N_PER_GROUP} answers, found {len(df)}")
    rows = []
    for group, part in df.groupby("history_group"):
        answer = part.raw_answer.tolist()
        choice = np.asarray([a["choice"] for a in answer])
        truth = part.truth_anomaly.map(lambda x: TRUTH_ANOMALY.get(x, str(x).capitalize())).to_numpy()
        answered = choice != "Insufficient information"
        detector_flag = part.stat_score.to_numpy() >= FLAG_LINE
        outcomes = np.asarray([P.combine(bool(flag), ans, {"flag_line": FLAG_LINE})["outcome"]
                               for flag, ans in zip(detector_flag, answer)])
        truth_decision = part.truth_decision.to_numpy()
        detector_decision = np.where(detector_flag, "block", "approve")
        human = np.isin(outcomes, ["investigate", "review"])
        detector_wrong = detector_decision != truth_decision
        combined_auto = np.isin(outcomes, ["approve", "block"])
        rows.append({
            "group": group, "n": int(len(part)),
            "insufficient_rate": round(float((~answered).mean()), 4),
            "answer_accuracy_excluding_abstentions": round(float((choice[answered] == truth[answered]).mean()), 4) if answered.any() else None,
            "accuracy_including_abstention_class": round(float((choice == truth).mean()), 4),
            "detector_wrong_auto": int(detector_wrong.sum()),
            "combined_wrong_auto": int((combined_auto & (outcomes != truth_decision)).sum()),
            "wrong_auto_decisions_avoided": int((detector_wrong & human).sum()),
            "human_reviews": int(human.sum()),
            "human_reviews_per_1000": round(float(human.mean() * 1000), 1),
        })
    report = {"adapter": gw.adapter.name, "simulated": gw.adapter.simulated, "n": len(df),
              "sample": "100 randomly selected events per history group, seed 41/42", "flag_line": FLAG_LINE,
              "metrics": rows, "events": list(answers.values())}
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "events"}, indent=2))
    print(f"Saved raw answers and report to {OUT}")


if __name__ == "__main__":
    main()
