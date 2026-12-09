"""Statistics that respect clustering: signals bunch up on the same days and overlap in time."""
import numpy as np


def block_ids(sessions, calendar, horizon):
    """Assign each signal to a time block of `horizon` sessions.

    Signals in the same block share most of their holding window, so they are
    resampled together instead of being treated as independent.
    """
    position = {d: i for i, d in enumerate(calendar)}
    return np.array([position[s] // max(1, horizon) for s in sessions])


def cluster_bootstrap_ci(values, clusters, sims=2000, seed=0, level=0.95):
    """Percentile CI of the mean, resampling whole clusters with replacement."""
    values = np.asarray(values, dtype=float)
    labels, inverse = np.unique(clusters, return_inverse=True)
    sums = np.bincount(inverse, weights=values)
    sizes = np.bincount(inverse)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(labels), size=(sims, len(labels)))
    means = sums[pick].sum(axis=1) / sizes[pick].sum(axis=1)
    tail = (1 - level) / 2
    return float(np.quantile(means, tail)), float(np.quantile(means, 1 - tail))


def benjamini_hochberg(pvalues):
    """BH-adjusted q-values, same order as the input."""
    p = np.asarray(pvalues, dtype=float)
    n = len(p)
    if not n:
        return []
    order = np.argsort(p)
    ranked = p[order] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(q, 1)
    return out.tolist()
