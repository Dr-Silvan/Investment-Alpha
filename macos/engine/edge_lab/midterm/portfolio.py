"""Slot portfolio: at most K stocks, equal slots, signals any day.

Day loop over rows i (decisions at the close of i, trades at the open of i+1):
1. exits: positions whose exit rule fired at close i are sold at open i+1;
2. entries: today's signals ranked by score fill free slots (skip names
   already held and sectors already at the cap), bought at open i+1.
Each slot holds 1/K of equity at entry; idle cash earns nothing (stated, not
hidden). Positions whose prices stop (delisted) are closed at the last close
with the chosen delist haircut.
"""
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .lab import DELIST


@dataclass
class Position:
    j: int
    entry_i: int
    entry_px: float
    weight: float  # equity fraction at entry


def simulate(panel, signals, window, slots=5, hold=63, exit_fn=None, sector_cap=2,
             cost=0.0015, delist='cash'):
    """signals: dict row -> list of (j, score). exit_fn(i, pos) -> bool (sell at open i+1).
    Returns daily equity Series (close-to-close marked) and a trade list."""
    i0, i1 = window
    o, c = panel.open, panel.close
    cash, pos, trades = 1.0, [], []
    equity = np.full(i1 - i0, np.nan)
    pending_exit, pending_entry = [], []
    for i in range(i0, i1):
        # trades at today's open (decided yesterday)
        for p in pending_exit:
            px = o[i, p.j]
            if np.isnan(px):
                px = c[i - 1, p.j]
            value = p.weight * px / p.entry_px * (1 - cost)
            cash += value
            trades.append((panel.tickers[p.j], panel.dates[p.entry_i].date(), panel.dates[i].date(),
                           px / p.entry_px * (1 - cost) / (1 + cost) - 1))
            pos.remove(p)
        nav_open = cash + sum(p.weight * _px(o, c, i, p) / p.entry_px for p in pos)
        for j in pending_entry:
            px = o[i, j]
            if np.isnan(px) or len(pos) >= slots:
                continue
            w = min(nav_open / slots, cash)
            if w <= 1e-9:
                continue
            cash -= w
            pos.append(Position(j, i, px * (1 + cost), w))
        pending_exit, pending_entry = [], []
        # delisted: stop today
        for p in list(pos):
            if np.isnan(c[i, p.j]) and (i + 1 >= len(c) or np.isnan(c[i:, p.j]).all()):
                last = c[:i, p.j][~np.isnan(c[:i, p.j])][-1]
                hit = DELIST[delist] or 0.0
                cash += p.weight * last / p.entry_px * (1 + hit) * (1 - cost)
                trades.append((panel.tickers[p.j], panel.dates[p.entry_i].date(), panel.dates[i].date(),
                               last / p.entry_px * (1 + hit) - 1))
                pos.remove(p)
        equity[i - i0] = cash + sum(p.weight * _mark(c, i, p) / p.entry_px for p in pos)
        # decisions at today's close
        for p in pos:
            held = i - p.entry_i + 1
            if held >= hold or (exit_fn is not None and exit_fn(i, p)):
                pending_exit.append(p)
        free = slots - len(pos) + len(pending_exit)
        if free > 0 and i in signals:
            held_j = {p.j for p in pos if p not in pending_exit}
            sectors = {}
            for p in pos:
                if p not in pending_exit:
                    sectors[panel.sector[p.j]] = sectors.get(panel.sector[p.j], 0) + 1
            for j, score in sorted(signals[i], key=lambda x: -x[1]):
                if free == 0:
                    break
                if j in held_j or not panel.member[i, j]:
                    continue
                s = panel.sector[j]
                if sector_cap and sectors.get(s, 0) >= sector_cap:
                    continue
                pending_entry.append(j)
                held_j.add(j)
                sectors[s] = sectors.get(s, 0) + 1
                free -= 1
    eq = pd.Series(equity, index=panel.dates[i0:i1])
    return eq, pd.DataFrame(trades, columns=['ticker', 'entry', 'exit', 'ret'])


def _px(o, c, i, p):
    v = o[i, p.j]
    return v if not np.isnan(v) else _mark(c, i, p)


def _mark(c, i, p):
    v = c[i, p.j]
    if np.isnan(v):
        prev = c[:i, p.j]
        prev = prev[~np.isnan(prev)]
        return prev[-1] if len(prev) else p.entry_px
    return v


def metrics(eq, spy_close):
    """Annualized return, SPY excess, max drawdown, years beating SPY."""
    spy = spy_close.reindex(eq.index)
    yrs = len(eq) / 252
    cagr = eq.iloc[-1] ** (1 / yrs) - 1
    spy_cagr = (spy.iloc[-1] / spy.iloc[0]) ** (1 / yrs) - 1
    dd = (eq / eq.cummax() - 1).min()
    ye = eq.groupby(eq.index.year).last() / eq.groupby(eq.index.year).first() - 1
    ys = spy.groupby(spy.index.year).last() / spy.groupby(spy.index.year).first() - 1
    beat = (ye > ys)
    daily = eq.pct_change().dropna()
    sharpe = daily.mean() / daily.std() * np.sqrt(252) if daily.std() > 0 else np.nan
    return dict(cagr=round(cagr, 4), spy_cagr=round(spy_cagr, 4), excess=round(cagr - spy_cagr, 4),
                max_dd=round(dd, 4), sharpe=round(sharpe, 2), years_beat=f'{int(beat.sum())}/{len(beat)}',
                yearly=(ye - ys).round(4).to_dict())
