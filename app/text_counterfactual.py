"""Text-only counterfactuals for ticket triage.

The edits are probes of model sensitivity. Some change the ticket's meaning, so
the result is not evidence of causation or of a correct response.
"""
import re
import time

from . import features as F
from .gateway import gateway


EDITS = [
    ("urgently", re.compile(r"\burgently\b", re.I), ""),
    ("twice → once", re.compile(r"\btwice\b", re.I), "once"),
    ("stuck → delayed", re.compile(r"\bstuck\b", re.I), "delayed"),
    ("pending → processing", re.compile(r"\bpending\b", re.I), "processing"),
    ("unauthorised → unrecognized", re.compile(r"\bunauthori[sz]ed\b", re.I), "unrecognized"),
    ("refund → charge reversal", re.compile(r"\brefund\b", re.I), "charge reversal"),
]


def variants(text: str):
    out = []
    seen = {text}
    for label, pattern, replacement in EDITS:
        changed, n = pattern.subn(replacement, text, count=1)
        changed = re.sub(r"\s+", " ", changed).strip()
        if n and changed and changed not in seen:
            seen.add(changed)
            out.append({"edit": label, "text": changed})
    return out


def _predict(text, questions):
    return gateway().decide({"body": text}, F.questions(questions), tag="cf-text")


def _compact(answers):
    return {qid: {"choice": ans["choice"], "confidence": ans["confidence"],
                  "probabilities": ans["probabilities"]} for qid, ans in answers.items()}


def evaluate(text: str, questions=None):
    questions = questions or F.TICKET_QUESTIONS
    before = gateway().stats()
    t0 = time.perf_counter()
    original = _predict(text, questions)["answers"]
    results = []
    for variant in variants(text):
        changed = _predict(variant["text"], questions)["answers"]
        shifts = {}
        for qid in questions:
            a, b = original[qid], changed[qid]
            shifts[qid] = {
                "flipped": a["choice"] != b["choice"],
                "from": a["choice"], "to": b["choice"],
                "top_probability_shift": round(b["top_p"] - a["top_p"], 4),
                "confidence_shift": round(b["confidence"] - a["confidence"], 4),
            }
        results.append({**variant, "answers": _compact(changed), "comparison": shifts})
    after = gateway().stats()
    return {
        "original_text": text,
        "original_answers": _compact(original),
        "variants": results,
        "usage": {
            "requests": (after["model_calls"] + after["cache_hits"]) - (before["model_calls"] + before["cache_hits"]),
            "model_calls": after["model_calls"] - before["model_calls"],
            "cache_hits": after["cache_hits"] - before["cache_hits"],
            "wall_s": round(time.perf_counter() - t0, 2),
        },
        "interpretation": "Sensitivity probe only. Edits can change meaning; inspect each variant before treating a flip as a model flaw.",
    }
