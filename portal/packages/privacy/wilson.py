"""Wilson score interval — the uncertainty band every figure carries.

At n=30-40 per question, and cells often in single digits, a bare percentage is
a lie of precision. The Wilson interval is used rather than the normal
approximation because it stays inside [0,1] and behaves at the extremes, which
is exactly where this cohort lives (many cells at 0 or at the full count).

Rendered as a visible whisker: at n=6 the enormous band teaches "thin data"
more effectively than any warning text.
"""
from __future__ import annotations

from math import sqrt

from .thresholds import WILSON_Z


def wilson_interval(k: int, n: int, z: float = WILSON_Z) -> tuple[float, float]:
    """Return (low, high) for k successes in n trials. n == 0 -> (0.0, 1.0),
    i.e. total ignorance, never a divide-by-zero or a fake point estimate."""
    if n <= 0:
        return (0.0, 1.0)
    if k < 0 or k > n:
        raise ValueError(f"k={k} outside [0, n={n}]")
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = (z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


def interval_width(k: int, n: int, z: float = WILSON_Z) -> float:
    lo, hi = wilson_interval(k, n, z)
    return hi - lo
