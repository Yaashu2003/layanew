"""Confidence calibration: reliability curve, ECE, Brier, temperature scaling.
Laya checkpoints are reported to ship over-confident, so refit on your own labelled data before trusting probabilities."""
import numpy as np


def reliability(top_p, correct, bins=10):
    top_p, correct = np.asarray(top_p, float), np.asarray(correct, float)
    edges = np.linspace(0.0, 1.0, bins + 1); rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (top_p >= lo) & ((top_p < hi) | (hi == 1.0))
        if m.sum():
            rows.append(dict(lo=float(lo), hi=float(hi), n=int(m.sum()), conf=float(top_p[m].mean()), acc=float(correct[m].mean())))
    return rows


def ece(top_p, correct, bins=10):
    rows = reliability(top_p, correct, bins); n = sum(r["n"] for r in rows)
    return float(sum(r["n"] / n * abs(r["conf"] - r["acc"]) for r in rows)) if n else 0.0


def brier(top_p, correct):
    return float(np.mean((np.asarray(top_p, float) - np.asarray(correct, float)) ** 2))


def scale(probs, T):
    """Temperature-scale a probability vector: p_i^(1/T) renormalised (equals dividing log-probs by T)."""
    p = np.clip(np.asarray(probs, float), 1e-9, 1); q = p ** (1.0 / T)
    return q / q.sum(axis=-1, keepdims=True)


def fit_temperature(prob_rows, labels_idx, grid=np.linspace(0.5, 6, 56)):
    """prob_rows: list of probability vectors; labels_idx: index of the true option (or -1 if not an option)."""
    best, bT = 1e18, 1.0
    for T in grid:
        nll = 0.0
        for p, y in zip(prob_rows, labels_idx):
            q = scale(p, T); nll -= np.log(max(q[y], 1e-9)) if y >= 0 else np.log(1e-3)
        if nll < best: best, bT = nll, float(T)
    return bT
