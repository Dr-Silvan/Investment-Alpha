"""Run one candidate on one window and record it.

python -m edge_lab.midterm.run S1 --window dev --panel P.npz --etf DIR --records research/midterm
Appends one line per (variant, horizon) to trials.csv and writes
reports/<card>-<window>-<variant>.json. Windows are fixed in README.md.
"""
import argparse
import csv
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import lab, panel as panel_mod, portfolio, signals

WINDOWS = {'dev': ('2003-01-01', '2015-01-01'), 'confirm': ('2015-01-01', '2021-01-01'),
           'sealed': ('2021-01-01', '2026-12-01')}
HORIZONS = (5, 21, 42, 63)
DATA = Path('/tmp/mt')  # data root (set by --data-root)


def candidate(name, P, w):
    i0, i1 = w
    if name in ('S1', 'S1-V1', 'S1-V2', 'S1-V3'):
        ev, still = signals.s1(P, i0, i1, use_fip=(name != 'S1-V1'))
        hold = 42 if name == 'S1-V2' else 63
        exit_fn = signals.s1_exit(still)
        if name == 'S1-V3':
            ev = {i: v for i, v in ev.items() if not below_200(P, i)}
        return ev, hold, exit_fn
    base = name.split('-')[0]
    if base == 'S2':
        earn = signals.earnings_rows(P, DATA / 'sec' / 'earnings.csv')
        growth = None if name == 'S2-V1' else signals.quarterly_growth(P, DATA / 'sec' / 'facts.csv')
        ev, exits = signals.s2(P, i0, i1, earn, growth)
        if name == 'S2-V2':  # delayed entry: signal row moves 3 sessions later (t0+5 entry)
            ev = {i + 3: v for i, v in ev.items()}
            exits = {(s + 3, j): x for (s, j), x in exits.items()}
        return ev, (42 if name == 'S2-V3' else 63), signals.s2_exit(exits)
    if base in ('K1', 'K2', 'K3', 'K4'):
        ev, hold, _ = candidate('S3', P, w)
        c = P.close
        if base == 'K1':
            ev = {i: v for i, v in ev.items() if not below_200(P, i) and not high_vol(P, i)}
        elif base == 'K2':
            earn = signals.earnings_rows(P, DATA / 'sec' / 'earnings.csv')
            spy = P.spy['adjclose'].values
            def ear_ok(i, j):
                days = [t0 for t0 in earn.get(j, []) if i - 63 <= t0 + 1 <= i]
                if not days:
                    return False
                t0 = days[-1]
                return c[t0 + 1, j] / c[t0 - 2, j] - 1 - (spy[t0 + 1] / spy[t0 - 2] - 1) > 0
            ev = {i: [(j, s) for j, s in v if ear_ok(i, j)] for i, v in ev.items()}
        elif base == 'K3':
            s50 = signals._sma(c, 50)
            ev = {i: [(j, s) for j, s in v if c[i, j] > s50[i, j]] for i, v in ev.items()}
        elif base == 'K4':
            sim = signals.tenk_rank(P, DATA / 'sec' / 'tenk.csv')
            ev = {i: [(j, s) for j, s in v if sim(i, j) >= 0.5] for i, v in ev.items()}
        return {i: v for i, v in ev.items() if v}, hold, None
    if base == 'S5':
        return signals.s5(P, i0, i1, DATA / 'sec' / 'tenk.csv'), 63, None
    if base == 'S4':
        ev, s20 = signals.s4(P, i0, i1)
        return ev, 63, signals.s4_exit(P, s20)
    if base in ('S3', 'S3b'):
        import csv as _csv
        cik = {}
        col = {t: j for j, t in enumerate(P.tickers)}
        pit = DATA / 'sec' / 'pit_cik.json'
        if pit.exists():  # point-in-time map (data v2+): delisted names and changed CIKs included
            cik = {col[t]: v for t, v in json.loads(pit.read_text()).items() if t in col}
        else:
            for r in _csv.DictReader(open(DATA / 'sec' / 'earnings.csv')):
                if r['cik'] and r['ticker'] in col:
                    cik[col[r['ticker']]] = r['cik']
        kw = dict(min_people=2) if name == 'S3-V1' else {}
        if base == 'S3b':
            ev = signals.s3b(P, i0, i1, DATA / 'sec' / 'insider_purchases.csv', cik)
            return ev, 63, None
        ev = signals.s3(P, i0, i1, DATA / 'sec' / 'insider_purchases.csv', cik, **kw)
        if name == 'S3-V2':
            c = P.close
            ev = {i: [(j, s) for j, s in v if c[i, j] < c[i - 21, j]] for i, v in ev.items()}
            ev = {i: v for i, v in ev.items() if v}
        return ev, (42 if name == 'S3-V3' else 63), None
    if base == 'S10':
        return signals.s10(P, i0, i1, DATA / 'sec' / 'quality.csv', top=0.2 if name == 'S10-V1' else 0.1), 63, None
    if base == 'S9':
        return signals.s9(P, i0, i1, min_years=5 if name == 'S9-V1' else 3), 21, None
    if base == 'C0':
        ev, s50 = signals.c0(P, i0, i1)
        return ev, 63, signals.c0_exit(P, s50)
    raise SystemExit(f'unknown candidate {name}')


def high_vol(P, i):
    r = np.diff(np.log(P.spy['adjclose'].values[:i + 1]))
    if len(r) < 400:
        return False
    vol = np.array([r[k - 126:k].std() for k in range(126, len(r) + 1, 5)])
    return vol[-1] >= np.quantile(vol, 0.8)


def below_200(P, i):
    spy = P.spy['adjclose'].values
    return i >= 200 and spy[i] < np.nanmean(spy[i - 199:i + 1])


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:10]


def code_hash():
    try:
        return subprocess.check_output(['git', 'rev-parse', '--short', 'HEAD'], text=True).strip()
    except Exception:
        return ''


def evaluate(name, P, window_name, data_version):
    w = P.slice(*WINDOWS[window_name])
    ev, hold, exit_fn = candidate(name, P, w)
    ii, jj = signals.to_arrays(ev)
    out = dict(candidate=name, window=window_name, data=data_version, n_signals=int(len(ii)),
               signals_per_year=round(len(ii) / ((w[1] - w[0]) / 252), 1), events={}, portfolio={})
    for H in HORIZONS:
        for delist in ('cash', 'minus30', 'minus100'):
            R = lab.forward_returns(P, H, delist=delist)
            r = lab.study(P, (ii, jj), H, w, R=R)
            out['events'][f'{H}d/{delist}'] = r.row()
    for slots in (5, 10):
        eq, trades = portfolio.simulate(P, ev, w, slots=slots, hold=hold, exit_fn=exit_fn)
        m = portfolio.metrics(eq, P.spy['adjclose'])
        m['trades'] = int(len(trades))
        m['avg_trade'] = round(float(trades.ret.mean()), 4) if len(trades) else None
        m['median_days'] = (int((trades.exit.map(str).astype('datetime64[ns]') -
                                 trades.entry.map(str).astype('datetime64[ns]')).dt.days.median())
                            if len(trades) else None)
        out['portfolio'][f'{slots} slots'] = m
    out['random_portfolio'] = random_baseline(P, ev, w, hold)
    p5 = out['portfolio']['5 slots']
    rb = out['random_portfolio']
    p5['excess_vs_random'] = round(p5['cagr'] - rb['median_cagr'], 4)
    p5['random_percentile'] = round(float(np.mean(np.array(rb['cagrs']) < p5['cagr'])), 2)
    return out


def random_baseline(P, ev, w, hold, sims=30, slots=5):
    """Same signal days and counts, random liquid member stocks instead: the
    portfolio a signal-free picker would have had in this (survivor-biased) universe."""
    cagrs = []
    days = {i: len(v) for i, v in ev.items()}
    for s in range(sims):
        rng = np.random.default_rng(1000 + s)
        fake = {}
        for i, k in days.items():
            cols = np.nonzero(P.member[i])[0]
            pick = rng.choice(cols, size=min(k, len(cols)), replace=False)
            fake[i] = [(int(j), float(rng.random())) for j in pick]
        eq, _ = portfolio.simulate(P, fake, w, slots=slots, hold=hold)
        cagrs.append(round(float(eq.iloc[-1] ** (252 / len(eq)) - 1), 4))
    return dict(median_cagr=float(np.median(cagrs)), p10=float(np.quantile(cagrs, .1)),
                p90=float(np.quantile(cagrs, .9)), cagrs=cagrs)


def grade(res):
    """Card rule: A candidate = 63d event CI>0 & t>2 AND 5-slot excess>0 & years>=8/12.
    Roadmap G2: borderline (0 < excess, 1.5 <= t < 2) -> 'B후보' sent to the confirm window.
    Roadmap D6: fewer than 5 years of development data -> at most B."""
    e = res['events']['63d/cash']
    yrs = int(e['years_positive'].split('/')[1]) if e.get('years_positive') else 0
    p5 = res['portfolio']['5 slots']
    ev_pass = e['ci_stock'][0] > 0 and e['t_stock'] > 2
    yb, yn = map(int, p5['years_beat'].split('/'))
    pf_pass = p5['excess'] > 0 and yb >= round(yn * 8 / 12) and p5.get('excess_vs_random', 0) > 0
    if ev_pass and pf_pass:
        return 'A후보' if yrs >= 5 else 'B(기간<5년)'
    if ev_pass:
        return 'B'
    if e['excess_stock'] > 0 and 1.5 <= e['t_stock'] < 2:
        return 'B후보(경계)'
    if e['excess_stock'] > 0 and e['t_stock'] > 0:
        return 'C'
    return 'D'


def record(res, records, card_path):
    records = Path(records)
    (records / 'reports').mkdir(parents=True, exist_ok=True)
    tag = f"{res['candidate']}-{res['window']}-{res['data']}"
    (records / 'reports' / f'{tag}.json').write_text(json.dumps(res, indent=1, ensure_ascii=False, default=str))
    g = grade(res)
    now = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')
    with open(records / 'trials.csv', 'a', newline='') as f:
        w = csv.writer(f)
        for H in HORIZONS:
            e = res['events'][f'{H}d/cash']
            w.writerow([now, res['candidate'].split('-')[0], res['candidate'], res['window'], code_hash(),
                        sha(card_path), f'{H}일 같은종목대비 초과', e['excess_stock'], e['t_stock'],
                        e['years_positive'], g if H == 63 else '', f"데이터 {res['data']}, n={e['n']}"])
        p = res['portfolio']['5 slots']
        w.writerow([now, res['candidate'].split('-')[0], res['candidate'], res['window'], code_hash(),
                    sha(card_path), '5슬롯 SPY 대비 연초과', p['excess'], '', p['years_beat'], '',
                    f"MDD {p['max_dd']}, 거래 {p['trades']}"])
    return g


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('candidate')
    a.add_argument('--window', default='dev', choices=list(WINDOWS))
    a.add_argument('--panel', required=True)
    a.add_argument('--etf', required=True)
    a.add_argument('--records', required=True)
    a.add_argument('--data', default='v1')
    a.add_argument('--data-root', default='/tmp/mt')
    x = a.parse_args(argv)
    global DATA
    DATA = Path(x.data_root)
    P = panel_mod.load(x.panel, x.etf)
    res = evaluate(x.candidate, P, x.window, x.data)
    base = x.candidate.split('-')[0]
    card = Path(x.records) / 'cards' / ('K-combos.md' if base.startswith('K') else f'{base}.md')
    g = record(res, x.records, card)
    print(json.dumps({k: res['events'][k] for k in ('21d/cash', '63d/cash', '63d/minus100')}, ensure_ascii=False))
    print(json.dumps({k: {kk: v[kk] for kk in v if kk != 'yearly'} for k, v in res['portfolio'].items()}))
    print('grade', g)


if __name__ == '__main__':
    main()
