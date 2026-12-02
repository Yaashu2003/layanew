"""Counterfactual analysis (our extension, not a Laya feature).

Change ONE detail of an event, re-submit it to Laya, compare. Every variant is one extra Laya request.
This measures MODEL SENSITIVITY, not causation.
"""
import itertools, time
from . import features as F, policy as P
from .gateway import gateway

LAB_Q = ["decision", "severity", "is_fraud"]
SAFE = dict(approve=0, review=1, block=2)


def evaluate(a: dict, base: dict, th=None, summary=None, tag="cf") -> dict:
    """One Laya request, three questions (Choice + Score + Noul)."""
    state = F.tx_state(a, base, summary)
    r = gateway().decide(state, F.questions(LAB_Q), tag=tag)
    d, s, f = r["answers"]["decision"], r["answers"]["severity"], r["answers"]["is_fraud"]
    rt = P.route(d, th)
    return dict(attrs=dict(a), outcome=rt["outcome"], p_risk=rt["p_risk"], reason=rt["reason"],
                probs={k.lower(): v for k, v in d["probabilities"].items()}, confidence=d["confidence"], top_p=d["top_p"],
                severity=s["choice"], severity_score=round(s["score"], 2), severity_probs=s["probabilities"],
                is_fraud=f["noul"], p_fraud=f["p_yes"], ms=r["ms"], cache_hit=r["cache_hit"])


class Meter:
    """Counts requests and real model calls used by a block of work."""
    def __enter__(self):
        g = gateway(); self.c0, self.h0, self.l0 = g.calls, g.hits, len(g.lat); self.t0 = time.time(); return self
    def __exit__(self, *e): pass
    def report(self):
        g = gateway(); calls = g.calls - self.c0; reqs = calls + g.hits - self.h0
        cost = sum(g.lat[self.l0:]) / 3.6e6 * 0.35
        return dict(requests=reqs, model_calls=calls, cache_hits=reqs - calls, est_compute_cost_usd=round(cost, 7),
                    wall_s=round(time.time() - self.t0, 2))


def risky_amount(a, base): return 2000 if abs(a["amount"] - base["median"]) > 3 * 1.4826 * base["mad"] else 60000
def off(a, base): return a["hour"] < base["hour_from"] or a["hour"] > base["hour_to"]


def single_changes(a, base):
    """The representative one-detail changes used for the tornado chart and the 'variants' list."""
    return {
        "amount": dict(a, amount=risky_amount(a, base)),
        "time": dict(a, hour=11 if off(a, base) else 3),
        "payee": dict(a, new_payee=1 - a["new_payee"]),
        "location": dict(a, geo_mismatch=1 - a["geo_mismatch"]),
        "all risk removed": dict(a, amount=base["median"], hour=12, new_payee=0, geo_mismatch=0),
    }


def compare(orig: dict, new: dict) -> dict:
    return dict(flipped=orig["outcome"] != new["outcome"], d_p_risk=round((new["p_risk"] or 0) - (orig["p_risk"] or 0), 4),
                d_confidence=round(new["confidence"] - orig["confidence"], 4),
                changed=[k for k in orig["attrs"] if orig["attrs"][k] != new["attrs"][k]])


def sensitivity(a, base, th=None, summary=None):
    with Meter() as m:
        o = evaluate(a, base, th, summary)
        rows = []
        for name, v in single_changes(a, base).items():
            n = evaluate(v, base, th)
            rows.append(dict(change=name, to=n["outcome"], p_risk=n["p_risk"], **compare(o, n)))
        rows.sort(key=lambda r: -abs(r["d_p_risk"]))
    return dict(original=o, variants=rows, usage=m.report())


STORIES = {
    "A": [("amount", 2000), ("hour", 11), ("new_payee", 0), ("geo_mismatch", 0)],
    "B": [("hour", 3), ("geo_mismatch", 1), ("amount", 48000)],
    "C": [("amount", 60000), ("new_payee", 1), ("hour", 3), ("geo_mismatch", 1)],
}


def story(a, base, steps, th=None, summary=None):
    """Apply changes cumulatively, one detail per step, and report where the decision flips."""
    with Meter() as m:
        cur = dict(a); o = evaluate(cur, base, th, summary); out = [dict(step="Original", **o)]
        prev = o
        for attr, val in steps:
            cur = dict(cur, **{attr: val}); n = evaluate(cur, base, th)
            out.append(dict(step=f"{attr} -> {val}", flipped=n["outcome"] != prev["outcome"], **n)); prev = n
    return dict(steps=out, usage=m.report())


def smallest_flip(a, base, th=None, summary=None, grid=None, hour_grid=None, top=4):
    """Try every single change and every pair of changes; rank by fewest details, then smallest amount change."""
    cs = F.cases(); grid = grid or cs["amount_grid"]; hg = hour_grid or sorted(set(cs["hour_grid"] + [0, 6, 9, 12, 15, 18, 21]))
    with Meter() as m:
        o = evaluate(a, base, th, summary)
        opts = {"amount": [v for v in grid if v != a["amount"]], "hour": [v for v in hg if v != a["hour"]],
                "new_payee": [1 - a["new_payee"]], "geo_mismatch": [1 - a["geo_mismatch"]]}
        flips, single_flip = [], set()
        for attr, vals in opts.items():
            for v in vals:
                n = evaluate(dict(a, **{attr: v}), base, th)
                if n["outcome"] != o["outcome"]:
                    single_flip.add((attr, v)); flips.append(dict(changes=[(attr, v)], result=n))
        for (a1, v1s), (a2, v2s) in itertools.combinations(opts.items(), 2):
            for v1 in v1s:
                for v2 in v2s:
                    if (a1, v1) in single_flip or (a2, v2) in single_flip:
                        continue
                    n = evaluate(dict(a, **{a1: v1, a2: v2}), base, th)
                    if n["outcome"] != o["outcome"]:
                        flips.append(dict(changes=[(a1, v1), (a2, v2)], result=n))

        def key(f):
            amt = sum(abs(v - a["amount"]) for k, v in f["changes"] if k == "amount")
            return (len(f["changes"]), amt, abs((f["result"]["p_risk"] or 0) - (o["p_risk"] or 0)) * -1)
        flips.sort(key=key)
    cards = [dict(changes=[{"attr": k, "from": a[k], "to": v} for k, v in f["changes"]], outcome=f["result"]["outcome"],
                  p_risk=f["result"]["p_risk"], confidence=f["result"]["confidence"]) for f in flips[:top]]
    return dict(original=o, found=len(flips), top=cards, usage=m.report())


def heatmap(a, base, th=None, amounts=None, hours=None):
    amounts = amounts or F.cases()["amount_grid"]; hours = hours or [0, 3, 6, 9, 12, 15, 18, 21]
    with Meter() as m:
        z = [[evaluate(dict(a, amount=am, hour=h), base, th)["p_risk"] for h in hours] for am in amounts]
    return dict(amounts=amounts, hours=hours, p_risk=z, usage=m.report())


def information_sensitivity(a, base, summary=None):
    """Mask contextual facts, then restore one at a time to estimate their value.

    This is a controlled prompt-sensitivity probe: a low-information baseline is
    compared with versions that each add exactly one known fact.
    """
    from .gateway import gateway
    fields = {
        "customer history": ("customer_history_days", base["history_days"], "days of customer history"),
        "usual hours": ("usual_hours", f"{base['hour_from']:02d}-{base['hour_to']:02d}", "usual transaction hours"),
        "payee status": ("payee", "new" if a["new_payee"] else "known", "whether the payee is new or known"),
        "location status": ("location", "mismatch" if a["geo_mismatch"] else "usual", "whether the location matches the customer's usual location"),
    }
    state = F.tx_state(a, base, summary)
    masked = dict(state)
    masked.update(event=f"UPI transaction {F.inr(a['amount'])} at {a['hour']:02d}:00", amount_vs_usual="unknown",
                  usual_hours="unknown", customer_history_days=None, payee="unknown", location="unknown")
    q = F.questions(["anomaly"])
    before = gateway().stats(); t0 = time.perf_counter()
    baseline_answer = gateway().decide(masked, q, tag="cf-information")["answers"]["anomaly"]
    rows = []
    for label, (key, value, explanation) in fields.items():
        variant_state = dict(masked, **{key: value})
        answer = gateway().decide(variant_state, q, tag="cf-information")["answers"]["anomaly"]
        rows.append({"fact": label, "value": value, "description": explanation,
                     "answer": answer, "flipped": answer["choice"] != baseline_answer["choice"],
                     "from": baseline_answer["choice"], "to": answer["choice"],
                     "confidence_shift": round(answer["confidence"] - baseline_answer["confidence"], 4),
                     "top_probability_shift": round(answer["top_p"] - baseline_answer["top_p"], 4)})
    rows.sort(key=lambda x: abs(x["confidence_shift"]), reverse=True)
    after = gateway().stats()
    return {"masked_answer": baseline_answer, "variants": rows,
            "usage": {"requests": after["model_calls"] + after["cache_hits"] - before["model_calls"] - before["cache_hits"],
                      "model_calls": after["model_calls"] - before["model_calls"],
                      "cache_hits": after["cache_hits"] - before["cache_hits"],
                      "wall_s": round(time.perf_counter() - t0, 2)},
            "interpretation": "Sensitivity probe, not a causal or factual claim. The masked starting prompt is hypothetical."}
