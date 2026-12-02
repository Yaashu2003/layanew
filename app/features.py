"""Data access and the state/question builders shared by every section.

The *state* is what the application sends to Laya (a JSON-style dict). Numeric context such as
"how many times the usual amount" is pre-computed here, because a 0.4B encoder should not be asked
to do arithmetic. Questions are defined at request time from data/option_sets.json (no retraining).
"""
import json, math
from functools import lru_cache
from pathlib import Path
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
UPI_APPS = "UPI"


@lru_cache(1)
def customers() -> pd.DataFrame:
    return pd.read_csv(DATA / "customers.csv").set_index("customer_id")


@lru_cache(1)
def transactions() -> pd.DataFrame:
    return pd.read_csv(DATA / "transactions.csv")


@lru_cache(1)
def tickets() -> pd.DataFrame:
    return pd.read_csv(DATA / "tickets.csv")


@lru_cache(1)
def golden() -> pd.DataFrame:
    return pd.read_csv(DATA / "counterfactual_golden.csv")


@lru_cache(1)
def option_sets() -> dict:
    return json.loads((DATA / "option_sets.json").read_text(encoding="utf-8"))


@lru_cache(1)
def cases() -> dict:
    return json.loads((DATA / "counterfactual_cases.json").read_text(encoding="utf-8"))


def inr(a) -> str:
    s = str(int(a))
    if len(s) <= 3:
        return "Rs " + s
    head, tail, parts = s[:-3], s[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:]); head = head[:-2]
    if head:
        parts.insert(0, head)
    return "Rs " + ",".join(parts + [tail])


def attrs_of(row) -> dict:
    return dict(amount=int(row["amount"]), hour=int(row["hour"]), new_payee=int(row["new_payee"]),
                geo_mismatch=int(row["geo_mismatch"]), is_credit=int(row["is_credit"]))


def baseline_of(customer_id: str | None) -> dict:
    if customer_id and customer_id in customers().index:
        c = customers().loc[customer_id]
        return dict(median=int(c.median_amt), mad=int(c.mad), hour_from=int(c.usual_from),
                    hour_to=int(c.usual_to), history_days=int(c.history_days), city=c.home_city)
    return dict(median=2500, mad=1200, hour_from=8, hour_to=21, history_days=365, city="Hyderabad")


def summary_text(a: dict, original: str | None = None) -> str:
    if original is not None:
        return original
    who = "new payee" if a["new_payee"] else "known payee"
    t = f"UPI transfer {inr(a['amount'])} to {who}, {a['hour']:02d}:00"
    return t + (", location mismatch" if a["geo_mismatch"] else "")


def tx_state(a: dict, base: dict, summary: str | None = None) -> dict:
    """Build the Laya state for a transaction from attributes plus the customer baseline."""
    ratio = None if a.get("is_credit") else round(a["amount"] / max(base["median"], 1), 1)
    return {
        "event": summary_text(a, summary),
        "amount_inr": a["amount"],
        "amount_vs_usual": ("incoming credit, not scored on amount" if a.get("is_credit") else f"{ratio}x the usual amount"),
        "hour": a["hour"],
        "usual_hours": f"{base['hour_from']:02d}-{base['hour_to']:02d}",
        "payee": "new" if a["new_payee"] else "known",
        "location": "mismatch" if a["geo_mismatch"] else "usual",
        "is_credit": bool(a.get("is_credit")),
        "customer_history_days": base["history_days"],
        # numeric baseline, used by the mock stand-in only; harmless extra context for Laya
        "usual_amount_inr": base["median"], "usual_spread_inr": base["mad"],
        "usual_hour_from": base["hour_from"], "usual_hour_to": base["hour_to"],
    }


def questions(names: list[str], custom: dict | None = None) -> dict:
    """Turn option_sets.json entries (and an optional custom question) into Laya question dicts."""
    out, sets = {}, option_sets()
    for n in names:
        s = sets[n]
        if "options" in s:
            out[n] = {"type": "choice", "instructions": s["question"],
                      "criteria": {o["label"]: o.get("description") or o["label"] for o in s["options"]}}
        elif "scale" in s:
            out[n] = {"type": "score", "instructions": s["question"], "criteria": list(s["scale"])}
        else:
            out[n] = {"type": "noul", "instructions": s["statement"]}
    if custom:
        out["custom"] = {"type": "choice", "instructions": custom.get("question", "Which option applies?"),
                         "criteria": {k: (v or k) for k, v in custom["options"].items()}}
    return out


TX_QUESTIONS = ["decision", "severity", "is_fraud", "anomaly"]
TICKET_QUESTIONS = ["department", "action", "urgency"]
