"""Simulation + metrics. The stream is replayed from a decision cache so demos are deterministic and instant;
the cache is produced by scripts/precompute.py with whatever adapter is active (Laya live, or the mock)."""
import json, time
from functools import lru_cache
from pathlib import Path
import numpy as np, pandas as pd
from sklearn.metrics import roc_curve, auc, precision_recall_curve, f1_score
from . import features as F, policy as P, anomaly as AN, calibration as C
from .gateway import gateway

CACHE = F.DATA / "decisions_cache.json"
ANOM_LABEL = {"normal": "Normal", "unusual": "Unusual", "suspicious": "Suspicious", "insufficient": "Insufficient information"}
SERVICE_S = 6.0  # seconds a person needs per review case (stand-in constant, in simulated time)


def precompute(limit=None, progress=None):
    gw = gateway(); out = {"meta": dict(adapter=gw.adapter.name, simulated=gw.adapter.simulated, created=time.time()), "tx": {}, "tickets": {}}
    tx = F.transactions().head(limit) if limit else F.transactions()
    tk = F.tickets().head(limit) if limit else F.tickets()
    qs = F.questions(F.TX_QUESTIONS)
    tx_rows = tx.to_dict("records")
    # One Laya forward pass can score a batch of independent states. Keep batches
    # bounded so the first-run cache build works on ordinary CPU-only machines.
    batch_size = 32
    for start in range(0, len(tx_rows), batch_size):
        rows = tx_rows[start:start + batch_size]
        requests = [{"state": F.tx_state(F.attrs_of(e), F.baseline_of(e["customer_id"]), e["text"]), "questions": qs}
                    for e in rows]
        results = gw.decide_batch(requests, tag="precompute")
        for e, r in zip(rows, results):
            out["tx"][e["event_id"]] = dict(answers=r["answers"], ms=r["ms"])
        if progress: progress(min(start + len(rows), len(tx_rows)), len(tx_rows) + len(tk))
    qt = F.questions(F.TICKET_QUESTIONS)
    ticket_rows = tk.to_dict("records")
    for start in range(0, len(ticket_rows), batch_size):
        rows = ticket_rows[start:start + batch_size]
        requests = [{"state": {"body": e["text"]}, "questions": qt} for e in rows]
        results = gw.decide_batch(requests, tag="precompute")
        for e, r in zip(rows, results):
            out["tickets"][e["ticket_id"]] = dict(answers=r["answers"], ms=r["ms"])
        if progress: progress(len(tx_rows) + min(start + len(rows), len(ticket_rows)), len(tx_rows) + len(ticket_rows))
    out["meta"].update(adapter=gw.adapter.name, simulated=gw.adapter.simulated)
    CACHE.write_text(json.dumps(out)); frames.cache_clear(); gw.reset_counters()
    return out["meta"]


@lru_cache(1)
def frames():
    if not CACHE.exists():
        precompute()
    d = json.loads(CACHE.read_text()); tx = F.transactions().copy(); tk = F.tickets().copy()
    tx = tx[tx.event_id.isin(d["tx"])].reset_index(drop=True); tk = tk[tk.ticket_id.isin(d["tickets"])].reset_index(drop=True)
    rows = []
    for e in tx.itertuples():
        a = d["tx"][e.event_id]["answers"]; de, se, fr, an = a["decision"], a["severity"], a["is_fraud"], a["anomaly"]
        rows.append(dict(dec=de["choice"], pa=de["probabilities"]["Approve"], pr_=de["probabilities"]["Review"], pb=de["probabilities"]["Block"],
                         dec_conf=de["confidence"], dec_top=de["top_p"], p_risk=P.p_risk(de), sev=se["choice"], sev_score=se["score"],
                         fraud_p=fr["p_yes"], anom=an["choice"], anom_conf=an["confidence"], anom_top=an["top_p"],
                         anom_susp=an["probabilities"]["Suspicious"], anom_unus=an["probabilities"]["Unusual"], ms=d["tx"][e.event_id]["ms"],
                         dec_probs=[de["probabilities"][k] for k in ("Approve", "Review", "Block")],
                         anom_probs=[an["probabilities"][k] for k in ("Normal", "Unusual", "Suspicious", "Insufficient information")]))
    tx = pd.concat([tx, pd.DataFrame(rows)], axis=1)
    bases = {c: F.baseline_of(c) for c in tx.customer_id.unique()}
    tx["history_days"] = tx.customer_id.map(lambda c: bases[c]["history_days"])
    tx["if_score"] = AN.iforest_batch(tx)
    rows = []
    for e in tk.itertuples():
        a = d["tickets"][e.ticket_id]["answers"]
        rows.append({**{f"{q}_{k}": v for q in ("department", "action", "urgency") for k, v in
                        (("choice", a[q]["choice"]), ("conf", a[q]["confidence"]), ("top", a[q]["top_p"]), ("probs", [a[q]["probabilities"][o] for o in a[q]["options"]]))},
                     "ms": d["tickets"][e.ticket_id]["ms"]})
    tk = pd.concat([tk, pd.DataFrame(rows)], axis=1)
    return tx, tk, d["meta"]


def split(n): return np.arange(n) % 10  # <6 train, 6-7 val, >=8 test


# ------------------------------------------------------------------ Section 1: stream
def route_df(df, th, timeout=False):
    a, b, mc = th["approve_below"], th["block_above"], th["min_conf"]
    out = np.where(df.dec_conf < mc, "review", np.where(df.p_risk < a, "approve", np.where(df.p_risk > b, "block", "review")))
    out = pd.Series(out, index=df.index)
    if timeout:
        out[(df.sim_t >= 28) & (df.sim_t < 40)] = "review"
    return out


def timeline(scenario, th, timeout=False, service=SERVICE_S, window=0, width=75.0):
    """One 75-second window of a scenario (window 0, 1, 2 ...). Times in the result are relative to the window start."""
    tx, _, meta = frames(); full = tx[tx.scenario == scenario].sort_values("sim_t")
    n_windows = int(full.sim_t.max() // width) + 1; window = max(0, min(window, n_windows - 1)); start = window * width
    df = full[(full.sim_t >= start) & (full.sim_t < start + width)].copy(); df["sim_t"] = (df.sim_t - start).round(2)
    df["outcome"] = route_df(df, th, timeout)
    df["timed_out"] = timeout & (df.sim_t >= 28) & (df.sim_t < 40)
    # single-server review queue, FIFO
    free, dep = 0.0, {}
    for e in df[df.outcome == "review"].itertuples():
        start = max(free, e.sim_t); free = start + service; dep[e.Index] = free
    df["review_done"] = pd.Series(dep)
    T = int(width); ts = np.arange(0, T + 1)
    series = dict(t=ts.tolist())
    for o in ("approve", "review", "block"):
        arr = df[df.outcome == o].sim_t.values
        series[o] = [int((arr <= t).sum()) for t in ts]
    rd = df.review_done.dropna().values; arr = df[df.outcome == "review"].sim_t.values
    series["backlog"] = [int((arr <= t).sum() - (rd <= t).sum()) for t in ts]
    series["arrivals"] = [int(((df.sim_t > t - 1) & (df.sim_t <= t)).sum()) for t in ts]
    auto = df[df.outcome.isin(["approve", "block"])]
    ok = ((auto.outcome == auto.truth_decision)).astype(int)
    kpi = dict(events=len(df), automation_rate=round(len(auto) / max(1, len(df)), 3),
               auto_accuracy=round(float(ok.mean()), 3) if len(auto) else None,
               missed_fraud=int(((auto.outcome == "approve") & (auto.truth_decision == "block")).sum()),
               false_blocks=int(((auto.outcome == "block") & (auto.truth_decision == "approve")).sum()),
               median_ms=round(float(df.ms.median()), 1), p95_ms=round(float(df.ms.quantile(.95)), 1),
               max_backlog=max(series["backlog"]), urgent=int(((df.outcome == "review") & (df.p_risk > .5) & (df.dec_conf < th["min_conf"] + .15)).sum()))
    ev = df[["event_id", "sim_t", "text", "outcome", "dec", "p_risk", "dec_conf", "ms", "truth_decision", "kind", "timed_out"]].round(3)
    return dict(series=series, kpi=kpi, events=ev.to_dict("records"), ms=df.ms.round(1).tolist(), meta=meta, window=window, n_windows=n_windows, width=width)


# ------------------------------------------------------------------ Section 3: confidence
QTAB = {"decision": ("tx", "dec", "truth_decision", ["Approve", "Review", "Block"], "dec_probs"),
        "anomaly": ("tx", "anom", "truth_anomaly", ["Normal", "Unusual", "Suspicious", "Insufficient information"], "anom_probs"),
        "department": ("tk", "department_choice", "label_dept", ["Billing", "Technical", "Account", "Other"], "department_probs"),
        "action": ("tk", "action_choice", "label_action", ["No action", "Request info", "Escalate", "Refund"], "action_probs"),
        "urgency": ("tk", "urgency_choice", "label_urgency", ["Low", "Medium", "High", "Critical"], "urgency_probs")}


def _qframe(q):
    tx, tk, _ = frames(); src, ch, tr, opts, pc = QTAB[q]; df = tx if src == "tx" else tk
    truth = df[tr].map(lambda v: ANOM_LABEL.get(v, v.capitalize() if q == "decision" else v))
    y = truth.map(lambda v: opts.index(v) if v in opts else -1).values
    probs = np.array(df[pc].tolist(), float); conf = df[ch.replace("choice", "conf") if src == "tk" else {"dec": "dec_conf", "anom": "anom_conf"}[ch]].values
    top = probs.max(1); pred = probs.argmax(1); return df, opts, y, probs, conf, top, pred


def confidence_metrics(q="decision", min_conf=0.25):
    df, opts, y, probs, conf, top, pred = _qframe(q); correct = (pred == y).astype(int); sp = split(len(df))
    tr, te = sp < 6, sp >= 8
    fit = sp < 8  # train + val choose T; the held-out 20% (test) reports the result
    grid = np.linspace(0.5, 4.0, 36)
    T = float(grid[int(np.argmin([C.ece(C.scale(probs[fit], t).max(1), correct[fit]) for t in grid]))])
    cal = C.scale(probs, T); ctop = cal.max(1)
    order = np.argsort(-conf); cov, acc = [], []
    for k in np.linspace(0.05, 1.0, 20):
        n = int(len(order) * k); cov.append(round(k, 2)); acc.append(round(float(correct[order[:n]].mean()), 4))
    bands = [(0, .2), (.2, .4), (.4, .6), (.6, .8), (.8, 1.01)]
    bands = [dict(band=f"{lo:.1f}-{min(hi, 1):.1f}", n=int(m.sum()), acc=round(float(correct[m].mean()), 3) if m.sum() else None)
             for lo, hi in bands for m in [(conf >= lo) & (conf < hi)]]
    auto = conf >= min_conf
    out = dict(question=q, n=len(df), accuracy=round(float(correct.mean()), 4), mean_conf=round(float(conf.mean()), 3), mean_top_p=round(float(top.mean()), 3),
               low_conf_share=round(float((conf < min_conf).mean()), 3), temperature=round(T, 2),
               ece_before=round(C.ece(top[te], correct[te]), 4), ece_after=round(C.ece(ctop[te], correct[te]), 4),
               brier_before=round(C.brier(top[te], correct[te]), 4), brier_after=round(C.brier(ctop[te], correct[te]), 4),
               rel_before=C.reliability(top[te], correct[te]), rel_after=C.reliability(ctop[te], correct[te]),
               conf_hist=np.histogram(conf, bins=20, range=(0, 1))[0].tolist(), bands=bands, coverage=cov, cov_acc=acc,
               auto_share=round(float(auto.mean()), 3), auto_accuracy=round(float(correct[auto].mean()), 4) if auto.any() else None,
               acc_confident=round(float(correct[conf >= .5].mean()), 3) if (conf >= .5).any() else None,
               acc_unsure=round(float(correct[conf < .5].mean()), 3) if (conf < .5).any() else None,
               scatter=dict(conf=np.round(conf[::8], 3).tolist(), top=np.round(top[::8], 3).tolist(), ok=correct[::8].tolist()))
    if q == "decision":
        tx = df; d = tx[tx.scenario == "drift"].sort_values("sim_t"); k = 100
        out["drift"] = dict(t=d.sim_t.rolling(k).mean().dropna().round(1).tolist()[::10],
                            conf=d.dec_conf.rolling(k).mean().dropna().round(3).tolist()[::10],
                            low=(d.dec_conf < min_conf).rolling(k).mean().dropna().round(3).tolist()[::10],
                            acc=((d.dec.str.lower() == d.truth_decision).astype(int)).rolling(k).mean().dropna().round(3).tolist()[::10])
        n_ = tx[tx.scenario == "normal"]; out["drift"]["baseline_conf"] = round(float(n_.dec_conf.mean()), 3)
    return out


# ------------------------------------------------------------------ Section 4: anomaly
def anomaly_metrics(flag_line=0.5, th=None):
    tx, _, _ = frames(); th = {**P.DEFAULTS, **(th or {}), "flag_line": flag_line}
    df = tx.copy(); pos = (df.kind == "fraud").astype(int).values
    df["flag"] = df.stat_score >= flag_line; df["laya_susp"] = df.anom == "Suspicious"
    outs = []
    for r in df.itertuples():
        outs.append(P.combine(bool(r.flag), dict(choice=r.anom, confidence=r.anom_conf), th)["outcome"])
    df["combined"] = outs; df["laya_score"] = df.anom_susp + 0.5 * df.anom_unus
    curves = {}
    if_mode, if_reason = AN.iforest_mode()
    model_curve = ("Isolation Forest", df.if_score) if if_mode == "Isolation Forest" else ("Statistical score fallback (same formula)", df.if_score)
    for name, sc in (("Statistical formula", df.stat_score), model_curve, ("Laya (P suspicious + half P unusual)", df.laya_score)):
        fpr, tpr, _ = roc_curve(pos, sc); pr_, rc_, _ = precision_recall_curve(pos, sc)
        curves[name] = dict(fpr=fpr[::max(1, len(fpr) // 60)].round(3).tolist(), tpr=tpr[::max(1, len(tpr) // 60)].round(3).tolist(), auc=round(float(auc(fpr, tpr)), 3),
                            rec=rc_[::max(1, len(rc_) // 60)].round(3).tolist(), prec=pr_[::max(1, len(pr_) // 60)].round(3).tolist())

    def prf(pred):
        pred = np.asarray(pred).astype(int); tp = int(((pred == 1) & (pos == 1)).sum()); fp = int(((pred == 1) & (pos == 0)).sum()); fn = int(((pred == 0) & (pos == 1)).sum())
        p = tp / max(1, tp + fp); r = tp / max(1, tp + fn)
        return dict(precision=round(p, 3), recall=round(r, 3), f1=round(2 * p * r / max(1e-9, p + r), 3), flagged=int(pred.sum()), false_positives=fp, missed=fn)
    pr = {"Detector only": prf(df.flag), "Laya only (suspicious)": prf(df.laya_susp),
          "Combined (block or investigate)": prf(df.combined.isin(["block", "investigate"])), "Combined (block only)": prf(df.combined == "block")}
    cold = df.history_days < 30
    cs, comparisons = [], []
    for g, m in (("History under 30 days", cold), ("History 30 days or more", ~cold)):
        part = df[m]
        insufficient = part.anom == "Insufficient information"
        human = part.combined.isin(["investigate", "review"])
        # Detector-only benchmark: flag => block; otherwise approve. The combined
        # rule's investigate/review outcomes count as work sent to a person.
        detector = np.where(part.flag, "block", "approve")
        detector_wrong = detector != part.truth_decision
        auto = part.combined.isin(["approve", "block"])
        combined_wrong_auto = auto & (part.combined != part.truth_decision)
        cs.append(dict(group=g, n=int(m.sum()), laya_insufficient=round(float(insufficient.mean()), 3),
                       fraud_to_a_person=round(float(df[m & (df.kind == "fraud")].combined.isin(["block", "investigate", "review"]).mean()), 3) if (m & (df.kind == "fraud")).any() else None))
        comparisons.append(dict(
            group=g, n=int(len(part)),
            detector_wrong_auto=int(detector_wrong.sum()),
            combined_wrong_auto=int(combined_wrong_auto.sum()),
            wrong_auto_decisions_avoided=int((detector_wrong & human).sum()),
            wrong_auto_decisions_avoided_by_insufficient=int((detector_wrong & insufficient & human).sum()),
            human_reviews=int(human.sum()),
            extra_human_reviews_per_1000=round(float(human.mean() * 1000), 1) if len(part) else 0,
            insufficient_rate=round(float(insufficient.mean()), 3),
            insufficient_reviews_per_1000=round(float((insufficient & human).mean() * 1000), 1) if len(part) else 0,
        ))
    cm = pd.crosstab(df.flag.map({True: "Detector flags", False: "Detector quiet"}), df.anom).reindex(columns=list(ANOM_LABEL.values()), fill_value=0)
    flows = df.groupby([df.flag.map({True: "Detector flags", False: "Detector quiet"}), "anom", "combined"]).size().reset_index(name="n")
    scat = df.sample(900, random_state=2)[["amount", "hour", "kind", "stat_score", "if_score", "combined"]]
    return dict(prf=pr, curves=curves, iforest_mode=if_mode, iforest_note=if_reason, cold=cs, cold_comparison=comparisons, agreement=cm.reset_index().to_dict("list"), flows=flows.to_dict("records"),
                scatter=scat.to_dict("list"), dist=dict(legit=df[df.kind == "legit"].stat_score.round(2).tolist()[::3], fraud=df[df.kind == "fraud"].stat_score.round(2).tolist()),
                needless=int(((df.combined == "investigate") & (df.kind == "legit")).sum()),
                caught_only_by_laya=int((df.laya_susp & ~df.flag & (df.kind == "fraud")).sum()),
                caught_only_by_detector=int((df.flag & ~df.laya_susp & (df.kind == "fraud")).sum()),
                laya_overrides_detector=int((df.flag & (df.anom == "Normal") & (df.kind == "legit")).sum()),
                outcome_counts=df.combined.value_counts().to_dict(), flag_line=flag_line)


# ------------------------------------------------------------------ Section 2: tickets
def ticket_metrics():
    _, tk, meta = frames(); out = {"meta": meta, "n": len(tk), "questions": {}}
    for q in ("department", "action", "urgency"):
        df, opts, y, probs, conf, top, pred = _qframe(q); ok = pred == y; amb = df.ambiguous.values == 1
        cm = np.zeros((len(opts), len(opts)), int)
        for t, p in zip(y, pred):
            if t >= 0: cm[t, p] += 1
        out["questions"][q] = dict(options=opts, accuracy=round(float(ok.mean()), 4), macro_f1=round(float(f1_score(y, pred, average="macro")), 4),
                                   mean_conf=round(float(conf.mean()), 3), acc_clear=round(float(ok[~amb].mean()), 4), acc_ambiguous=round(float(ok[amb].mean()), 4),
                                   confusion=cm.tolist(), other_rate=round(float((np.array(opts)[pred] == "Other").mean()), 4) if "Other" in opts else None,
                                   mean_conf_correct=round(float(conf[ok].mean()), 3), mean_conf_wrong=round(float(conf[~ok].mean()), 3))
    return out


def option_count_eval(n=200, seed=3):
    """Live: restrict the department question to k options (always including the true label). No retraining anywhere."""
    _, tk, _ = frames(); rng = np.random.default_rng(seed); sample = tk.sample(n, random_state=seed); allo = ["Billing", "Technical", "Account", "Other"]
    desc = {o["label"]: o["description"] for o in F.option_sets()["department"]["options"]}; res = []
    for k in (2, 3, 4):
        ok = 0
        for r in sample.itertuples():
            others = [o for o in allo if o != r.label_dept]; subset = [r.label_dept] + list(rng.choice(others, k - 1, replace=False))
            rng.shuffle(subset)
            q = {"department": {"type": "choice", "instructions": F.option_sets()["department"]["question"], "criteria": {o: desc[o] for o in subset}}}
            a = gateway().decide({"body": r.text}, q, tag="eval-option-count")["answers"]["department"]; ok += a["choice"] == r.label_dept
        res.append(dict(options=k, accuracy=round(ok / n, 4), chance=round(1 / k, 3)))
    return res


def order_bias_eval(n=150, seed=5):
    """Same options in reverse order. Differences here are position bias, not information."""
    _, tk, _ = frames(); sample = tk.sample(n, random_state=seed); s = F.option_sets()["department"]; flips, dp = 0, []
    for r in sample.itertuples():
        a = gateway().decide({"body": r.text}, F.questions(["department"]), tag="eval-order")["answers"]["department"]
        q = F.questions(["department"]); q["department"]["criteria"] = dict(reversed(list(q["department"]["criteria"].items())))
        b = gateway().decide({"body": r.text}, q, tag="eval-order")["answers"]["department"]
        flips += a["choice"] != b["choice"]; dp.append(abs(a["probabilities"][a["choice"]] - b["probabilities"][a["choice"]]))
    return dict(n=n, choice_changed_share=round(flips / n, 4), mean_abs_prob_shift=round(float(np.mean(dp)), 4), simulated=gateway().adapter.simulated)


# ------------------------------------------------------------------ Section 5: golden set
@lru_cache(2)
def golden_eval(th_key=None):
    """Run the 400 golden variants through the model and compare with the oracle label set (synthetic, formula-made)."""
    from . import counterfactual as CF
    g = F.golden(); tx = F.transactions().set_index("event_id"); rows = []; th = dict(th_key) if th_key else None
    base_cache = {}
    for ev, grp in g.groupby("event_id"):
        e = tx.loc[ev]; b = F.baseline_of(e.customer_id); a = F.attrs_of(e)
        o = CF.evaluate(a, b, th, e.text); vs = CF.single_changes(a, b)
        for r in grp.itertuples():
            key = {"amount": "amount", "hour": "time", "new_payee": "payee", "geo_mismatch": "location"}[r.changed]
            n = CF.evaluate(vs[key], b, th)
            rows.append(dict(event_id=ev, changed=r.changed, model_flip=int(n["outcome"] != o["outcome"]), oracle_flip=int(r.flipped),
                             d_p=round((n["p_risk"] or 0) - (o["p_risk"] or 0), 3), base=o["outcome"], new=n["outcome"], oracle=r.oracle_decision))
    df = pd.DataFrame(rows)
    by = df.groupby("changed").agg(model_flip_rate=("model_flip", "mean"), oracle_flip_rate=("oracle_flip", "mean"), mean_abs_dp=("d_p", lambda s: s.abs().mean())).round(3).reset_index()
    # monotonicity: adding a risk factor must not lower risk
    viol, tested = 0, 0
    for ev in g.event_id.unique()[:60]:
        e = tx.loc[ev]; b = F.baseline_of(e.customer_id); a = F.attrs_of(e); o = CF.evaluate(a, b, th, e.text)["p_risk"]
        for attr in ("new_payee", "geo_mismatch"):
            if a[attr] == 0:
                tested += 1; viol += CF.evaluate(dict(a, **{attr: 1}), b, th)["p_risk"] < o - 0.02
    return dict(by_attribute=by.to_dict("list"), flip_agreement=round(float((df.model_flip == df.oracle_flip).mean()), 3), model_flip_rate=round(float(df.model_flip.mean()), 3),
                oracle_flip_rate=round(float(df.oracle_flip.mean()), 3), monotonic_tested=tested, monotonic_violations=int(viol), n=len(df))
