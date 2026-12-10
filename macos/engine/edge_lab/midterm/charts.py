"""Report charts the roadmap requires for each judged candidate (research only).

python -m edge_lab.midterm.charts S3 --window dev --panel P.npz --etf DIR --out DIR
Writes <cand>-<window>.png with three panels:
1. 5-slot equity vs SPY and the random-portfolio 10-90% band;
2. yearly excess: 63-day events vs same stock, and 5-slot portfolio vs SPY;
3. random-portfolio CAGR distribution with the strategy's CAGR marked.
matplotlib is needed only here (not by the engine).
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from . import lab, panel as panel_mod, portfolio, run, signals


def _random_paths(P, ev, w, hold, sims=30, slots=5):
    days = {i: len(v) for i, v in ev.items()}
    paths, cagrs = [], []
    for s in range(sims):
        rng = np.random.default_rng(1000 + s)  # same seeds as run.random_baseline
        fake = {}
        for i, k in days.items():
            cols = np.nonzero(P.member[i])[0]
            pick = rng.choice(cols, size=min(k, len(cols)), replace=False)
            fake[i] = [(int(j), float(rng.random())) for j in pick]
        eq, _ = portfolio.simulate(P, fake, w, slots=slots, hold=hold)
        paths.append(eq.values)
        cagrs.append(eq.iloc[-1] ** (252 / len(eq)) - 1)
    return np.array(paths), np.array(cagrs)


def yearly_event_excess(P, ev, w, H=63):
    ii, jj = signals.to_arrays(ev)
    R = lab.forward_returns(P, H)
    _, stock_mean, _ = lab.baselines(P, R, w)
    keep = P.member[ii, jj] & ~np.isnan(R[ii, jj])
    ii, jj = ii[keep], jj[keep]
    ex = R[ii, jj] - stock_mean[jj]
    s = pd.Series(ex, index=P.dates[ii].year)
    return s.groupby(level=0).mean(), s.groupby(level=0).size()


def draw(name, P, window, out):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    w = P.slice(*run.WINDOWS[window])
    ev, hold, exit_fn = run.candidate(name, P, w)
    eq, _ = portfolio.simulate(P, ev, w, slots=5, hold=hold, exit_fn=exit_fn)
    spy = P.spy['adjclose'].reindex(eq.index)
    spy = spy / spy.iloc[0]
    paths, cagrs = _random_paths(P, ev, w, hold)
    cagr = eq.iloc[-1] ** (252 / len(eq)) - 1
    ym, yn = yearly_event_excess(P, ev, w)
    m = portfolio.metrics(eq, P.spy['adjclose'])
    py = pd.Series(m['yearly'])

    fig, ax = plt.subplots(3, 1, figsize=(9, 11))
    a = ax[0]
    a.fill_between(eq.index, np.quantile(paths, .1, axis=0), np.quantile(paths, .9, axis=0),
                   color='#c9c3b6', alpha=.6, label='random picks 10-90%')
    a.plot(eq.index, np.median(paths, axis=0), color='#8a8273', lw=1, label='random median')
    a.plot(spy.index, spy.values, color='#3d6fb6', lw=1.2, label='SPY')
    a.plot(eq.index, eq.values, color='#b8442f', lw=1.6, label=f'{name} 5 slots')
    a.set_yscale('log')
    a.set_title(f'{name} · {window} · growth of $1')
    a.legend(loc='upper left', fontsize=8)

    a = ax[1]
    yrs = sorted(set(ym.index) | set(py.index))
    x = np.arange(len(yrs))
    ev_v = [ym.get(y, np.nan) * 100 for y in yrs]
    pf_v = [py.get(y, np.nan) * 100 for y in yrs]
    a.bar(x - .2, ev_v, .4, color='#b8442f', label='63d events vs same stock (mean %)')
    a.bar(x + .2, pf_v, .4, color='#3d6fb6', label='5-slot portfolio vs SPY (%p)')
    for k, y in enumerate(yrs):
        if y in yn.index:
            a.text(k - .2, 0, f'n{yn[y]}', ha='center', va='bottom' if (ev_v[k] or 0) < 0 else 'top',
                   fontsize=7)
    a.axhline(0, color='k', lw=.6)
    a.set_xticks(x, [str(y) for y in yrs], rotation=45, fontsize=8)
    a.set_title('Yearly excess')
    a.legend(fontsize=8)

    a = ax[2]
    a.hist(cagrs * 100, bins=15, color='#c9c3b6', edgecolor='#8a8273')
    a.axvline(cagr * 100, color='#b8442f', lw=2, label=f'{name} {cagr * 100:.1f}%/yr')
    a.axvline(m['spy_cagr'] * 100, color='#3d6fb6', lw=1.5, ls='--', label=f"SPY {m['spy_cagr'] * 100:.1f}%/yr")
    a.set_title(f'Random-pick portfolios (30 runs): strategy beats {np.mean(cagrs < cagr):.0%}')
    a.set_xlabel('CAGR %')
    a.legend(fontsize=8)
    fig.tight_layout()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'{name}-{window}.png'
    fig.savefig(path, dpi=110)
    plt.close(fig)
    return path


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('candidates', nargs='+')
    a.add_argument('--window', default='dev', choices=list(run.WINDOWS))
    a.add_argument('--panel', required=True)
    a.add_argument('--etf', required=True)
    a.add_argument('--out', required=True)
    a.add_argument('--data-root', default='/tmp/mt')
    x = a.parse_args(argv)
    run.DATA = Path(x.data_root)
    P = panel_mod.load(x.panel, x.etf)
    for c in x.candidates:
        print(draw(c, P, x.window, x.out))


if __name__ == '__main__':
    main()
