"""Baselines: what would buying the same ticker on any day in the same window have done?"""
import numpy as np

from .outcomes import forward_return


def ticker_pools(bars, start, end, horizon, cost_bps=10):
    """Forward returns for every eligible day of each ticker within [start, end]."""
    pools = {}
    for ticker, rows in bars.items():
        values = [forward_return(rows, i, horizon, cost_bps)
                  for i, b in enumerate(rows) if start <= b['date'] <= end]
        pools[ticker] = np.array([v for v in values if v is not None])
    return pools


def random_entry_null(tickers, pools, sims=2000, seed=0):
    """Mean return of the same number of random-day entries in the same tickers.

    Each simulation draws one random day per event from that event's ticker, so the
    ticker mix matches exactly. Returns an array of simulated means.
    """
    rng = np.random.default_rng(seed)
    total = np.zeros(sims)
    counts = {}
    for t in tickers:
        counts[t] = counts.get(t, 0) + 1
    for ticker, n in counts.items():
        pool = pools[ticker]
        if not len(pool):
            raise ValueError(f'No baseline days for {ticker}')
        total += pool[rng.integers(0, len(pool), size=(sims, n))].sum(axis=1)
    return total / len(tickers)
