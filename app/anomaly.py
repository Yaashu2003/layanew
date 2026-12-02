"""Statistical anomaly detector (formula + Isolation Forest). The detector is ours; Laya adds the contextual read."""
import numpy as np
from functools import lru_cache
from . import features as F


def robust_z(amount, base, is_credit=False):
    if amount is None or is_credit:
        return 0.0
    return abs(amount - base["median"]) / (1.4826 * max(base["mad"], 1))


def off_hours(hour, base): return hour < base["hour_from"] or hour > base["hour_to"]


def stat_score(a: dict, base: dict) -> float:
    z = robust_z(a["amount"], base, a.get("is_credit"))
    s = 0.55 * min(z / 8, 1) + 0.20 * off_hours(a["hour"], base) + 0.15 * a["new_payee"] + 0.10 * a["geo_mismatch"]
    return round(float(s), 3)


def _feat(a, base):
    z = robust_z(a["amount"], base, a.get("is_credit"))
    return [min(z, 30), float(off_hours(a["hour"], base)), a["new_payee"], a["geo_mismatch"], a.get("is_credit", 0)]


@lru_cache(1)
def _iforest():
    try:
        from sklearn.ensemble import IsolationForest
    except Exception:
        # Some managed Windows installs block scikit-learn's compiled extension
        # DLLs. Keep the demo usable with its deterministic statistical score.
        return None, "scikit-learn Isolation Forest native extension could not be loaded"
    tx = F.transactions(); legit = tx[(tx.kind == "legit")].sample(1500, random_state=1)
    X = np.array([_feat(F.attrs_of(r), F.baseline_of(r["customer_id"])) for _, r in legit.iterrows()])
    return IsolationForest(n_estimators=150, random_state=1, contamination="auto").fit(X), None


def iforest_mode():
    model, reason = _iforest()
    return "Isolation Forest" if model is not None else "Statistical score fallback", reason


def iforest_score(a: dict, base: dict) -> float:
    """0..1, higher = more unusual, rank-normalised against legit training data."""
    model, _ = _iforest()
    if model is None:
        return stat_score(a, base)
    s = -model.score_samples(np.array([_feat(a, base)]))[0]
    return round(float(1 / (1 + np.exp(-12 * (s - 0.55)))), 3)


def iforest_batch(df) -> list:
    model, _ = _iforest()
    if model is None:
        return [stat_score(F.attrs_of(r), F.baseline_of(r["customer_id"])) for _, r in df.iterrows()]
    X = np.array([_feat(F.attrs_of(r), F.baseline_of(r["customer_id"])) for _, r in df.iterrows()])
    s = -model.score_samples(X)
    return [round(float(v), 3) for v in 1 / (1 + np.exp(-12 * (s - 0.55)))]
