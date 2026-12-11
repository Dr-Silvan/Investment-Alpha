"""B0: SPY with the R1 regime filter (no stock picking). Research baseline.

python -m edge_lab.midterm.baseline --etf DIR --window dev
"""
import argparse
import json

import numpy as np
import pandas as pd

from . import panel as panel_mod
from .run import WINDOWS


def regime_on(spy):
    """True where SPY close >= SMA200 and 126-day realized vol is below the
    80th percentile of its own history up to that day (no look-ahead)."""
    c = spy['adjclose']
    sma = c.rolling(200).mean()
    vol = np.log(c).diff().rolling(126).std() * np.sqrt(252)
    pct = vol.expanding(252).apply(lambda x: (x[:-1] < x[-1]).mean() if len(x) > 1 else np.nan, raw=True)
    return (c >= sma) & (pct < 0.80)


def simulate(spy, start, end, cost=0.0015):
    on = regime_on(spy)
    o = spy['open'] * spy['adjclose'] / spy['close']
    c = spy['adjclose']
    idx = spy.index[(spy.index >= start) & (spy.index < end)]
    eq, held, cash, units = [], False, 1.0, 0.0
    want_prev = False
    for k, d in enumerate(idx):
        # trade at today's open on yesterday's decision
        if want_prev and not held:
            units = cash * (1 - cost) / o[d]
            cash, held = 0.0, True
        elif not want_prev and held:
            cash = units * o[d] * (1 - cost)
            units, held = 0.0, False
        eq.append(cash + units * c[d])
        want_prev = bool(on[d])
    eq = pd.Series(eq, index=idx)
    bh = c[idx] / c[idx[0]]
    return eq, bh, float(pd.Series(on[idx]).mean())


def stats(eq):
    yrs = len(eq) / 252
    r = eq.pct_change().dropna()
    return dict(cagr=round(eq.iloc[-1] ** (1 / yrs) - 1, 4), max_dd=round((eq / eq.cummax() - 1).min(), 4),
                sharpe=round(r.mean() / r.std() * np.sqrt(252), 2))


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--etf', required=True)
    a.add_argument('--window', default='dev', choices=list(WINDOWS))
    x = a.parse_args(argv)
    spy = panel_mod._etf(x.etf, 'SPY')
    eq, bh, share = simulate(spy, *WINDOWS[x.window])
    s, b = stats(eq), stats(bh)
    out = dict(window=x.window, b0=s, spy=b, invested_share=round(share, 3),
               passed=bool(s['sharpe'] > b['sharpe'] and s['max_dd'] > b['max_dd']))
    print(json.dumps(out))


if __name__ == '__main__':
    main()
