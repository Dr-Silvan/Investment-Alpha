"""Past trades for the III · 전략 연구 toggles (research display only).

Every signal of the five app strategies is traded with every toggle OFF, and each trade keeps the
values the toggles test (grade, signal RSI, reaction volume, ATR %, R:R, target strength), so the app
can switch a toggle and recount instantly. The plan-changing choices are traded both ways up front:
plan (w1 zone stop in 0.5-2 ATR / w0 zone stop anywhere / ws structural stop) x entry (limit1, open, limit3)
x exit (A, B, C, H) x stop on/off = 72 combinations.

Same rules as edge_lab.stages run_episode_v3 / edge_lab.rescore: first reaction bar within 10
sessions (15 for Discount 50/200 and the touch variants), plan at its close (edge_lab.planning), 10bps per side, 60-session cap. Excess = return
minus the same ticker's mean open-to-close return over the same holding length (rescore.bench_curve).
Repeated signals that share a reaction bar count once.

Output (columnar JSON):
  trades: s (strategy index), t (ticker index), d (signal date), g, rsi, vol, atrp
  plans:  {"w1"|"w0": {"rr": [...], "strong": [...]}}           (null = no plan)
  results: {"w1|limit1|A|s1": {"r": [ret], "x": [excess], "f": "codes"}}
  codes: t target, T 2nd target, s stop, S raised stop, r runner sold, m 60 sessions,
         u not filled, - no plan
  examples: {strategy: one recent default-rule trade that reached T1, with a close path}

CLI: python -m edge_lab.trade_book HISTORY_DIR --market SPY.json --universe "S&P 500" --out book.json
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import operating, plans
from .planning import plan_at
from .rescore import bench_curve, reaction
from .stages import TickerData, reaction_window

VERSION = 'trade-book-4'  # 2026-12-11: plan 'ws' (structural stop) and exit H added
STRATEGIES = operating.STRATEGIES
ENTRIES = ('limit1', 'open', 'limit3')
EXITS = ('A', 'B', 'C', 'H')
WINDOWS = {'w1': (plans.STOP_MIN, plans.STOP_MAX), 'w0': (0.0, 99.0), 'ws': (0.0, 99.0)}  # ws = structural plan
COMBOS = [f'{w}|{e}|{x}|{s}' for w in WINDOWS for e in ENTRIES for x in EXITS for s in ('s1', 's0')]
CODE = {'target': 't', 'target2': 'T', 'stop': 's', 'raised_stop': 'S', 'runner_sell': 'r', 'time': 'm'}


def r4(x):
    return None if x is None else round(float(x), 4)


def default_ok(strategy, row):
    """Does a trade pass the strategy's default Stage 0-3 toggles (for picking examples)?"""
    cfg = operating.default(strategy)
    return (operating.rsi_ok(cfg, row['rsi']) and operating.grade_ok(cfg, row['g'])
            and (not cfg['reaction_volume'] or (row['vol'] is not None and row['vol'] < 1.5))
            and (not cfg['volatility'] or (row['atrp'] is not None and row['atrp'] >= 0.03)))


def default_combo(strategy):
    cfg = operating.default(strategy)
    w = 'ws' if cfg.get('plan') == 'structure' else 'w1' if cfg['stop_window'] else 'w0'
    return f"{w}|{cfg['entry']}|{cfg['exit']}|{'s1' if cfg['stop'] else 's0'}"


def ticker_trades(data, signals):
    """Rows for one ticker: dict(s, d, g, rsi, vol, atrp, plans={w: (rr, strong)}, res={combo: (ret, excess, code)}),
    and the example candidates {strategy: example}."""
    bars = data.bars
    bench = bench_curve(bars)
    rows, seen, examples = [], set(), {}
    for sig in signals:
        s = sig['strategy']
        if s not in STRATEGIES:
            continue
        r = reaction(data, sig, reaction_window(s))
        if r is None or r + 1 + plans.MAX_HOLD >= len(bars) or (s, r) in seen:
            continue
        seen.add((s, r))
        i = sig['index']
        atr, avg = data.atr(r), data.vol_avg[r]
        row = dict(s=s, d=data.dates[i], g=data.grade(i), rsi=data.rsi(i),
                   vol=bars[r]['volume'] / avg if avg else None,
                   atrp=atr / bars[r]['close'] if atr else None, plans={}, res={})
        made = {}
        for w, window in WINDOWS.items():
            plan, _ = plan_at(data, sig, r, window=window, mode='structure' if w == 'ws' else 'zone')
            made[w] = plan
            row['plans'][w] = None if plan is None else (plan['rr'], plan['t1_zone']['strength'] >= 3)
            for e_mode in ENTRIES:
                got = plans.enter(bars, r, plan, e_mode)[0] if plan is not None else None
                for x in EXITS:
                    for st in ('s1', 's0'):
                        key = f'{w}|{e_mode}|{x}|{st}'
                        if plan is None:
                            row['res'][key] = (None, None, '-')
                            continue
                        if got is None:
                            row['res'][key] = (None, None, 'u')
                            continue
                        e, price = got
                        res = plans.simulate(bars, e, price, plan if st == 's1' else dict(plan, stop=0.0), x)
                        if res is None:
                            row['res'][key] = (None, None, '-')
                            continue
                        b = bench[res['held']] if res['held'] < len(bench) else None
                        row['res'][key] = (res['ret'], None if b is None else res['ret'] - b,
                                           CODE.get(res['first'], 'm'))
                        if key == default_combo(s) and res['first'] == 'target' and default_ok(s, row):
                            examples[s] = example(data, sig, r, e, price, plan, res)
        rows.append(row)
    return rows, examples


def example(data, sig, r, e, price, plan, res):
    i, x = sig['index'], e + res['held']
    lo, hi = max(0, i - 15), min(len(data.bars), x + 6)
    return dict(ticker=data.ticker, signal=data.dates[i], reaction=data.dates[r], entry_session=data.dates[e],
                exit_session=data.dates[x], entry=r4(price), stop=r4(plan['stop']), t1=r4(plan['t1']), ret=r4(res['ret']),
                start=data.dates[lo], marks=dict(signal=i - lo, reaction=r - lo, entry=e - lo, exit=x - lo),
                close=[r4(b['close']) for b in data.bars[lo:hi]])


def _work(args):
    path, market = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 300:
            return None
        data = TickerData(Path(path).stem, bars, market)
        rows, examples = ticker_trades(data, all_signals(data))
        return dict(ticker=data.ticker, rows=rows, examples=examples, first=bars[0]['date'], last=bars[-1]['date'])
    except Exception as e:
        return dict(error=f'{Path(path).stem}: {type(e).__name__}: {e}')


def build(parts, universe):
    """Columnar book from per-ticker parts (list of _work results)."""
    tickers, trades = [], dict(s=[], t=[], d=[], g=[], rsi=[], vol=[], atrp=[])
    pl = {w: dict(rr=[], strong=[]) for w in WINDOWS}
    res = {k: dict(r=[], x=[], f=[]) for k in COMBOS}
    examples, errors, first, last = {}, [], None, None
    for part in parts:
        if part is None:
            continue
        if 'error' in part:
            errors.append(part['error'])
            continue
        first = min(first or part['first'], part['first'])
        last = max(last or part['last'], part['last'])
        t = len(tickers)
        tickers.append(part['ticker'])
        for s, ex in part['examples'].items():
            if s not in examples or ex['signal'] > examples[s]['signal']:
                examples[s] = ex
        for row in part['rows']:
            trades['s'].append(STRATEGIES.index(row['s']))
            trades['t'].append(t)
            trades['d'].append(row['d'])
            trades['g'].append(row['g'])
            for k in ('rsi', 'vol', 'atrp'):
                trades[k].append(r4(row[k]))
            for w in WINDOWS:
                p = row['plans'][w]
                pl[w]['rr'].append(None if p is None else r4(p[0]))
                pl[w]['strong'].append(None if p is None else p[1])
            for k in COMBOS:
                a, b, c = row['res'][k]
                res[k]['r'].append(r4(a))
                res[k]['x'].append(r4(b))
                res[k]['f'].append(c)
    for k in COMBOS:
        res[k]['f'] = ''.join(res[k]['f'])
    return dict(version=VERSION, universe=universe, start=first, end=last, strategies=list(STRATEGIES),
                tickers=tickers, combos=COMBOS, trades=trades, plans=pl, results=res, examples=examples,
                defaults=operating.DEFAULTS, errors=errors)


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history')
    ap.add_argument('--market')
    ap.add_argument('--universe', default='S&P 500')
    ap.add_argument('--out', required=True)
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args(argv)
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper() and p.stem != 'SPY')
    with ProcessPoolExecutor(a.workers) as pool:
        parts = list(pool.map(_work, [(str(p), market) for p in files], chunksize=2))
    book = build(parts, a.universe)
    Path(a.out).write_text(json.dumps(book, ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    n = len(book['trades']['s'])
    print(f"{a.universe}: {len(book['tickers'])} tickers, {n} trades, {len(book['errors'])} errors -> {a.out}")


if __name__ == '__main__':
    main()
