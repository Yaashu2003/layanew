"""Application policy. Lives in the APPLICATION, never inside the model: the model answers, this carries it out.

p_risk = P(block) + 0.5 * P(review)  (expected risk from the Choice probabilities).
confidence gate uses the concentration confidence (0 = flat, 1 = certain).
"""
DEFAULTS = dict(approve_below=0.30, block_above=0.80, min_conf=0.25, flag_line=0.50, confident_at=0.40)


def p_risk(decision_answer: dict) -> float:
    p = decision_answer["probabilities"]
    return round(p.get("Block", 0) + 0.5 * p.get("Review", 0), 4)


def route(decision_answer: dict | None, th: dict | None = None) -> dict:
    th = {**DEFAULTS, **(th or {})}
    if decision_answer is None:
        return dict(outcome="review", p_risk=None, reason="no answer (timeout): fall back to a person")
    pr, conf = p_risk(decision_answer), decision_answer["confidence"]
    if conf < th["min_conf"]:
        return dict(outcome="review", p_risk=pr, reason=f"confidence {conf:.2f} below minimum {th['min_conf']:.2f}")
    if pr < th["approve_below"]:
        return dict(outcome="approve", p_risk=pr, reason="risk below approve line")
    if pr > th["block_above"]:
        return dict(outcome="block", p_risk=pr, reason="risk above block line")
    return dict(outcome="review", p_risk=pr, reason="risk between the two lines")


def urgent(decision_answer: dict, th: dict | None = None) -> bool:
    """High risk AND low confidence: jump the review queue."""
    th = {**DEFAULTS, **(th or {})}
    return p_risk(decision_answer) > 0.5 and decision_answer["confidence"] < th["min_conf"] + 0.15


def combine(detector_flag: bool, anomaly_answer: dict | None, th: dict | None = None) -> dict:
    """Detector x Laya combining rule (our extension, not a Laya feature)."""
    th = {**DEFAULTS, **(th or {})}
    if anomaly_answer is None:
        return dict(outcome="review", why="no Laya answer")
    c, conf = anomaly_answer["choice"], anomaly_answer["confidence"]
    sure = conf >= th["confident_at"]
    if c == "Insufficient information" or conf < th["min_conf"]:
        return dict(outcome="review", why="Laya unsure or lacks information")
    if c == "Unusual":
        return dict(outcome="investigate", why="Laya: unusual")
    if c == "Suspicious":
        return dict(outcome="block" if (detector_flag and sure) else "investigate",
                    why="both agree, confident" if (detector_flag and sure) else "only one side suspicious / not confident")
    # Normal
    return dict(outcome="approve" if (not detector_flag and sure) else "investigate",
                why="both say normal, confident" if (not detector_flag and sure) else "detector flags but Laya says normal (or not confident)")
