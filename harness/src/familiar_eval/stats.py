"""Statistics for eval results.

An eval is a sample: a few hundred cases out of all the things a person might ask. A score is therefore an estimate,
and a difference between two systems is only news if it is bigger than the luck of which cases were drawn. Three ideas,
after Miller, "Adding Error Bars to Evals" (2024):

* **Paired**: both systems answer the same cases, so compare case by case. What makes a case hard cancels out.
* **Clustered**: cases that are not independent (the turns of one conversation, near-duplicate files) are resampled
  together. Treating them as independent makes the interval too narrow.
* **Power**: say what the set could have detected. "No difference" from a set too small to see one is not a finding.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

Z_ALPHA = 1.96     # two-sided 95%
Z_POWER = 0.84     # 80% power


@dataclass
class Estimate:
    mean: float
    low: float
    high: float
    n: int            # cases
    clusters: int     # independent groups of cases
    se: float

    @property
    def mde(self) -> float:
        """Smallest true difference this set would detect 80% of the time, from the standard error."""
        return (Z_ALPHA + Z_POWER) * self.se


def _groups(values: np.ndarray, clusters: list[str] | None) -> tuple[np.ndarray, np.ndarray]:
    """Per-cluster sums and sizes."""
    if clusters is None:
        return values.astype(float), np.ones(len(values))
    index: dict[str, int] = {}
    ids = np.array([index.setdefault(c, len(index)) for c in clusters])
    sums = np.bincount(ids, weights=values, minlength=len(index))
    sizes = np.bincount(ids, minlength=len(index)).astype(float)
    return sums, sizes


def estimate(values, clusters: list[str] | None = None, rounds: int = 10_000, seed: int = 0) -> Estimate:
    """Mean of `values` with a 95% interval from resampling whole clusters (or single cases when none are given)."""
    v = np.asarray(values, float)
    if len(v) == 0:
        nan = float("nan")
        return Estimate(nan, nan, nan, 0, 0, nan)
    sums, sizes = _groups(v, clusters)
    k = len(sums)
    mean = float(v.mean())
    # Standard error of a ratio of means across clusters (the usual cluster-robust form).
    total = sizes.sum()
    resid = sums - mean * sizes
    se = float(np.sqrt(k / max(k - 1, 1) * np.sum(resid ** 2)) / total) if k > 1 else 0.0
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, k, (rounds, k))
    boot = sums[pick].sum(axis=1) / sizes[pick].sum(axis=1)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return Estimate(mean, float(lo), float(hi), len(v), k, se)


@dataclass
class Verdict:
    label: str                 # better | worse | can't tell
    delta: Estimate
    note: str

    def __str__(self) -> str:
        return f"{self.label}: {self.note}"


def paired(before, after, clusters: list[str] | None = None, rounds: int = 10_000, seed: int = 0) -> Estimate:
    """The mean of after − before over the same cases, with its interval."""
    diff = np.asarray(after, float) - np.asarray(before, float)
    return estimate(diff, clusters, rounds, seed)


def verdict(d: Estimate, name: str = "") -> Verdict:
    """A plain answer: the interval excludes zero (better or worse), or it does not (can't tell)."""
    pre = f"{name}: " if name else ""
    if d.n == 0 or d.mean != d.mean:
        return Verdict("can't tell", d, f"{pre}no cases in common")
    if d.low == d.high == d.mean == 0:
        return Verdict("can't tell", d, f"{pre}identical on every case")
    span = f"{d.mean:+.3f} (95% interval {d.low:+.3f} to {d.high:+.3f}, {d.n} cases in {d.clusters} groups)"
    if d.low > 0:
        return Verdict("better", d, f"{pre}{span}")
    if d.high < 0:
        return Verdict("worse", d, f"{pre}{span}")
    return Verdict("can't tell", d, f"{pre}{span}; this set can only detect changes of about ±{d.mde:.3f}")
