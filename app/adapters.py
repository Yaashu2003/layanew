"""Model adapters. One interface: predict(state, questions) -> {"answers": {...}, "usage": {...}}.

LayaAdapter   : real laya.Router (pip install laya; weights come from Hugging Face on first use).
MockAdapter   : STAND-IN formula so the whole app runs offline. It is a fixed rule, exactly the kind of
                thing Laya replaces. It is deliberately over-confident so the calibration page has work to do.
Both return the same normalised answer shape (see normalise()).
"""
import hashlib, math, os, random, re


def _entropy_conf(p):
    k = len(p)
    if k < 2:
        return 1.0
    h = -sum(x * math.log(x) for x in p if x > 0)
    return max(0.0, 1.0 - h / math.log(k))


def normalise(qid, qdef, raw):
    """Map a raw Laya answer to the app's shape.
    confidence      : concentration of the distribution, 0..1 (Laya's `confidence` = normalised entropy). Used for gating.
    top_p           : probability of the chosen option (what the reliability curve calibrates).
    """
    t = raw["type"]
    out = {"type": t}
    if t == "choice":
        probs = raw["probabilities"]
        out.update(choice=raw["choice"], probabilities=probs, options=list(probs))
    elif t == "score":
        probs = raw["probabilities"]
        legend = raw.get("legend") or {str(i): str(c) for i, c in enumerate(qdef["criteria"])}
        ordered = [probs[str(i)] for i in range(len(probs))]
        out.update(score=raw["score"], legend=legend, probabilities={legend[str(i)]: ordered[i] for i in range(len(ordered))},
                   options=[legend[str(i)] for i in range(len(ordered))],
                   choice=legend[str(min(len(ordered) - 1, int(round(raw["score"]))))])
    else:  # noul: Laya returns P(yes); retain it and the derived yes/no choice for analysis.
        p = float(raw["noul"])
        probs = {"yes": p, "no": 1 - p}
        out.update(noul=p >= 0.5, p_yes=round(p, 4), probabilities=probs, options=["yes", "no"], choice="yes" if p >= 0.5 else "no")
    vals = list(out["probabilities"].values())
    out["top_p"] = round(max(vals), 4)
    out["confidence"] = round(float(raw.get("confidence", _entropy_conf(vals))) if t != "noul" else _entropy_conf(vals), 4)
    return out


class LayaAdapter:
    name = "laya"
    simulated = False

    def __init__(self, model=None, task=None):
        from laya import Router  # imported lazily so the mock works without the package
        # The application uses English payment/ticket text by default. Preloading the
        # Router's full registry also downloads multilingual and typed-decision models,
        # turning the first operator request into a multi-minute cold start. The launcher
        # explicitly warms just the chosen checkpoint before opening Streamlit.
        self.router = Router(default=os.getenv("LAYA_DEFAULT_MODEL", "english"), preload=False, vega=None)
        self.model, self.task = model, task
        self.ready = False

    def warmup(self):
        self.router.preload([self.router.default])
        self.ready = True

    def predict(self, state, questions):
        kw = {k: v for k, v in (("model", self.model), ("task", self.task)) if v}
        res = self.router.predict(state, questions, **kw)
        self.ready = True
        answers = {qid: normalise(qid, questions[qid], raw) for qid, raw in res["answers"].items()}
        return {"answers": answers, "usage": res.get("usage", {}), "routing": res.get("routing")}

    def predict_batch(self, requests):
        prepared=[{**request, **({"model":self.model} if self.model else {}), **({"task":self.task} if self.task else {})} for request in requests]
        results=self.router.predict_batch(prepared)
        self.ready=True
        out=[]
        for request,result in zip(prepared,results):
            questions=request["questions"]
            answers={qid:normalise(qid,questions[qid],raw) for qid,raw in result["answers"].items()}
            out.append({"answers":answers,"usage":result.get("usage",{}),"routing":result.get("routing")})
        return out


# ---------------------------------------------------------------- mock (stand-in formula)
def _sig(x): return 1 / (1 + math.exp(-x))
def _seed(state, salt): return int(hashlib.md5((repr(sorted(state.items())) + salt).encode()).hexdigest()[:8], 16)


def _softmax(xs, power=1.0):
    m = max(xs); e = [math.exp(x - m) for x in xs]; s = sum(e)
    p = [x / s for x in e]
    p = [x ** power for x in p]; s = sum(p)
    return [x / s for x in p]


def stand_in_risk(state):
    """Stand-in risk: logit(p) = -3 + riskF. Same shape as the original simulator's counterfactual mock."""
    if "usual_amount_inr" not in state:
        return None
    amt, med, mad = state["amount_inr"], state["usual_amount_inr"], max(state["usual_spread_inr"], 1)
    z = 0 if state.get("is_credit") else abs(amt - med) / (1.4826 * mad)
    h = state["hour"]; off = h < state["usual_hour_from"] or h > state["usual_hour_to"]
    r = 3 * min(z / 8, 1) + 1.4 * off + 1.2 * (state["payee"] == "new") + 0.8 * (state["location"] == "mismatch")
    ev = state.get("event", "").lower()
    if "test payments" in ev or "two cities" in ev or "new device" in ev:
        r += 2.2  # patterns a statistical detector misses; a text-reading model should catch
    return r - 3 + (0.6 if z > 6 else 0)


TICKET_KW = {
    "department": {"Billing": ["charge", "debit", "refund", "fee", "statement", "interest", "emi", "chargeback", "duplicate"],
                   "Technical": ["app", "otp", "crash", "login", "error", "stuck", "pending", "upi transaction"],
                   "Account": ["kyc", "mobile", "close", "limit", "account", "unauthorised", "profile"],
                   "Other": ["thank", "timing", "feedback", "branch", "service", "how do i"]},
    "action": {"No action": ["thank", "timing", "feedback", "statement", "great", "how do i"],
               "Request info": ["update", "crash", "otp", "close", "limit", "interest", "mobile"],
               "Escalate": ["chargeback", "unauthorised", "kyc", "stuck", "403", "urgent"],
               "Refund": ["twice", "refund", "duplicate", "again", "debited"]},
}


def _kw_probs(text, table, rng, noise=0.9, power=1.5):
    t = text.lower(); keys = list(table)
    sc = [sum(2.0 for w in table[k] if w in t) + rng.gauss(0, noise) for k in keys]
    return keys, _softmax(sc, power)


class MockAdapter:
    name = "mock"
    simulated = True

    def predict(self, state, questions):
        answers = {}
        for qid, q in questions.items():
            rng = random.Random(_seed(state if isinstance(state, dict) else {"t": state}, qid))
            answers[qid] = normalise(qid, q, self._answer(qid, q, state, rng))
        return {"answers": answers, "usage": {"input_tokens": 120, "output_tokens": 0}, "routing": {"model": "mock-stand-in"}}

    def predict_batch(self, requests):
        return [self.predict(item["state"],item["questions"]) for item in requests]

    # ----- internals
    def _answer(self, qid, q, state, rng):
        text = state if isinstance(state, str) else (state.get("event") or state.get("body") or " ".join(map(str, state.values())))
        r = stand_in_risk(state) if isinstance(state, dict) else None
        p = None if r is None else _sig(r + rng.gauss(0, 0.45))
        t = q["type"]
        if qid == "decision" and p is not None:
            # risk -> approve / review / block, sharpened (over-confident on purpose)
            lg = [8 * (0.38 - p), 1.4 - 9 * abs(p - 0.55), 8 * (p - 0.72)]
            pr = _softmax(lg, 1.35); keys = list(q["criteria"])
            return {"type": "choice", "choice": keys[pr.index(max(pr))], "probabilities": dict(zip(keys, pr))}
        if qid == "severity" and p is not None:
            k = len(q["criteria"]); mu = p * (k - 1)
            pr = _softmax([-((i - mu) ** 2) / (2 * 0.55 ** 2) for i in range(k)])
            return {"type": "score", "score": sum(i * x for i, x in enumerate(pr)), "legend": {str(i): c for i, c in enumerate(q["criteria"])},
                    "probabilities": {str(i): x for i, x in enumerate(pr)}}
        if qid == "is_fraud" and p is not None:
            return {"type": "noul", "noul": min(0.995, max(0.005, p ** 1.15))}
        if qid == "anomaly" and p is not None:
            hist = state.get("customer_history_days", 365)
            lg = [3 * (0.35 - p), 1.2 - 6 * abs(p - 0.5), 3.5 * (p - 0.6), 0.7 if hist < 30 else -2.5]
            pr = _softmax(lg, 1.3); keys = list(q["criteria"])
            return {"type": "choice", "choice": keys[pr.index(max(pr))], "probabilities": dict(zip(keys, pr))}
        if qid in ("department", "action"):
            table = TICKET_KW[qid]; crit = list(q["criteria"])
            if all(k in table for k in crit):  # known labels (any subset, any order): keyword stand-in
                keys, pr = _kw_probs(text, {k: table[k] for k in sorted(crit)}, rng)
                pm = dict(zip(keys, pr)); pr2 = [pm[k] for k in crit]
                return {"type": "choice", "choice": crit[pr2.index(max(pr2))], "probabilities": dict(zip(crit, pr2))}
            return self._overlap(q, text, rng)
        if qid == "urgency":
            t_ = text.lower(); k = len(q["criteria"])
            base = 0.2 + 0.9 * any(w in t_ for w in ("chargeback", "unauthorised")) + 0.55 * any(w in t_ for w in ("urgent", "stuck", "403", "cancel", "twice", "kyc"))
            mu = min(k - 1, base * (k - 1) / 1.4 + rng.gauss(0, 0.25))
            pr = _softmax([-((i - mu) ** 2) / (2 * 0.7 ** 2) for i in range(k)])
            return {"type": "score", "score": sum(i * x for i, x in enumerate(pr)), "legend": {str(i): c for i, c in enumerate(q["criteria"])},
                    "probabilities": {str(i): x for i, x in enumerate(pr)}}
        if t == "choice":
            return self._overlap(q, text, rng)
        if t == "score":
            k = len(q["criteria"]); pr = _softmax([rng.gauss(0, 1) for _ in range(k)])
            return {"type": "score", "score": sum(i * x for i, x in enumerate(pr)), "legend": {str(i): str(c) for i, c in enumerate(q["criteria"])},
                    "probabilities": {str(i): x for i, x in enumerate(pr)}}
        return {"type": "noul", "noul": 0.5 + rng.gauss(0, 0.1)}

    def _overlap(self, q, text, rng):
        words = set(re.findall(r"[a-z0-9]+", text.lower())); keys = list(q["criteria"])
        sc = []
        for k in keys:
            toks = set(re.findall(r"[a-z0-9]+", (k + " " + str(q["criteria"][k])).lower()))
            sc.append(2.0 * len(words & toks) + rng.gauss(0, 0.5))
        pr = _softmax(sc, 1.2)
        return {"type": "choice", "choice": keys[pr.index(max(pr))], "probabilities": dict(zip(keys, pr))}


def make_adapter(mode: str = "auto"):
    """mode: laya | mock | auto (try Laya, fall back to the mock with a visible reason)."""
    if mode == "mock":
        return MockAdapter(), None
    try:
        return LayaAdapter(), None
    except Exception as e:  # weights unreachable, package missing, no network ...
        if mode == "laya":
            raise
        return MockAdapter(), f"Laya unavailable ({type(e).__name__}); using mock stand-in"
