"""Signal lab: event returns over 1-3 month horizons with honest baselines.

An event is (row i, column j, score): the signal is known at the close of
date i. Entry = adjusted open of i+1, exit = adjusted open of i+1+H (a
next-day market-on-open sale), cost per side `cost`.

Baselines for each event (all same entry/exit days):
- univ : equal-weight mean of every member stock (cross-sectional excess)
- stock: the same stock's mean H-day return over all its member days in the
         same date window ("random dates in the same stock")
- spy  : SPY
Inference treats events in the same H-day block as one observation
(block means, then t across blocks) and adds a block-bootstrap CI.
"""
import warnings
from dataclasses import dataclass

import numpy as np

from ..stats import cluster_bootstrap_ci

DELIST = {'cash': None, 'minus30': -0.30, 'minus100': -1.0}


def forward_returns(panel, horizon, cost=0.0015, delist='cash', entry='open'):
    """R[i, j] = return of buying open i+1 (entry='close': the close of i, a
    market-on-close order on the signal day) and selling open i+1+H.
    If prices stop before the exit (delisting), use the last close and then
    apply the delist rule."""
    o, c = panel.open, panel.close
    n = len(o)
    R = np.full(o.shape, np.nan)
    entry = o[1:n - horizon] if entry == 'open' else c[:n - 1 - horizon]
    exit_ = o[1 + horizon:]
    R[:n - 1 - horizon] = exit_ / entry * (1 - cost) / (1 + cost) - 1
    # delisted inside the window: last close in window
    gone = np.isnan(R[:n - 1 - horizon]) & ~np.isnan(entry)
    if gone.any():
        ii, jj = np.nonzero(gone)
        for i, j in zip(ii, jj):
            win = c[i + 1:i + 2 + horizon, j]
            last = win[~np.isnan(win)]
            if not len(last):
                continue
            if i + 1 + horizon < n and np.isnan(c[i + 1 + horizon:, j]).all():
                r = last[-1] / entry[i, j] * (1 - cost) / (1 + cost) - 1
                hit = DELIST[delist]
                R[i, j] = r if hit is None else (1 + r) * (1 + hit) - 1
    return R


def baselines(panel, R, window):
    i0, i1 = window
    mem = panel.member
    Rm = np.where(mem, R, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        univ = np.nanmean(Rm, axis=1)
        stock = np.nanmean(Rm[i0:i1], axis=0)
    spy_o = panel.spy['open'].values * panel.spy['adjclose'].values / panel.spy['close'].values
    return univ, stock, spy_o


@dataclass
class Result:
    horizon: int
    n: int
    blocks: int
    mean: float
    excess_univ: float
    excess_stock: float
    excess_spy: float
    t_stock: float
    t_univ: float
    ci_stock: tuple
    hit: float
    years_positive: str

    def row(self):
        return {k: (round(v, 4) if isinstance(v, float) else v) for k, v in self.__dict__.items()}


def study(panel, events, horizon, window, cost=0.0015, delist='cash', R=None):
    """events: arrays (i, j) inside window; returns Result."""
    i0, i1 = window
    if R is None:
        R = forward_returns(panel, horizon, cost, delist)
    univ, stock_mean, spy_o = baselines(panel, R, window)
    ii, jj = np.asarray(events[0]), np.asarray(events[1])
    keep = (ii >= i0) & (ii < i1) & panel.member[ii, jj] & ~np.isnan(R[ii, jj])
    ii, jj = ii[keep], jj[keep]
    r = R[ii, jj]
    n = len(r)
    if n == 0:
        return Result(horizon, 0, 0, *([np.nan] * 6), (np.nan, np.nan), np.nan, '')
    spy_r = np.array([spy_o[i + 1 + horizon] / spy_o[i + 1] - 1 if i + 1 + horizon < len(spy_o) else np.nan
                      for i in ii])
    ex_s = r - stock_mean[jj]
    ex_u = r - univ[ii]
    ex_m = r - spy_r
    blocks = (ii - i0) // horizon
    t_s = block_t(ex_s, blocks)
    t_u = block_t(ex_u, blocks)
    ci = cluster_bootstrap_ci(ex_s, blocks, sims=2000) if len(np.unique(blocks)) > 2 else (np.nan, np.nan)
    years = panel.dates[ii].year
    yr = {y: np.nanmean(ex_s[years == y]) for y in np.unique(years)}
    return Result(horizon, n, int(len(np.unique(blocks))), float(np.nanmean(r)), float(np.nanmean(ex_u)),
                  float(np.nanmean(ex_s)), float(np.nanmean(ex_m)), t_s, t_u, ci,
                  float(np.mean(r > 0)), f'{sum(v > 0 for v in yr.values())}/{len(yr)}')


def block_t(x, blocks):
    """t-statistic of the mean using block means (one value per H-day block)."""
    x = np.asarray(x, float)
    ok = ~np.isnan(x)
    labels, inv = np.unique(np.asarray(blocks)[ok], return_inverse=True)
    if len(labels) < 3:
        return float('nan')
    m = np.bincount(inv, weights=x[ok]) / np.bincount(inv)
    return float(m.mean() / (m.std(ddof=1) / np.sqrt(len(m)))) if m.std(ddof=1) > 0 else float('nan')


def random_events(panel, window, per_day, seed):
    """Placebo: `per_day` random member stocks per day (E2 check)."""
    rng = np.random.default_rng(seed)
    i0, i1 = window
    ii, jj = [], []
    for i in range(i0, i1):
        cols = np.nonzero(panel.member[i])[0]
        if len(cols):
            pick = rng.choice(cols, size=min(per_day, len(cols)), replace=False)
            ii += [i] * len(pick)
            jj += list(pick)
    return np.array(ii), np.array(jj)
