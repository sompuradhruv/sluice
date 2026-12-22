"""Uncertainty for the headline numbers: bootstrap intervals and a paired significance test."""
from __future__ import annotations

import math

import numpy as np


def bootstrap_ci(values, n_boot: int = 4000, seed: int = 0) -> tuple[float, float, float]:
    """(mean, lower, upper) with a 95% percentile bootstrap interval."""
    v = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = v[rng.integers(0, len(v), size=(n_boot, len(v)))].mean(1)
    return float(v.mean()), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def mcnemar_exact(a, b) -> tuple[int, int, float]:
    """Exact McNemar test on paired 0/1 outcomes.  Returns (a right & b wrong, a wrong & b right, two-sided p)."""
    a, b = np.asarray(a).astype(bool), np.asarray(b).astype(bool)
    n10, n01 = int((a & ~b).sum()), int((~a & b).sum())
    n, k = n10 + n01, min(n10, n01)
    if n == 0:
        return n10, n01, 1.0
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n
    return n10, n01, min(1.0, 2 * tail)


def compare(a, b, n_boot: int = 4000, seed: int = 0) -> dict:
    """Paired comparison of two systems scored on the same items."""
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(a), size=(n_boot, len(a)))
    d = (a[idx] - b[idx]).mean(1)
    n10, n01, p = mcnemar_exact(a, b)
    return {"diff": round(float((a - b).mean()), 4), "diff_lo": round(float(np.quantile(d, 0.025)), 4), "diff_hi": round(float(np.quantile(d, 0.975)), 4),
            "only_a_right": n10, "only_b_right": n01, "p": p}
