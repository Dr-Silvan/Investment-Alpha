"""Research (2026-12-10): rules that raise the trade count while keeping the stage-v3 edge.

Agreed in words with the user before running; app unchanged. Each dip (stage_stats.dips) is traded by:

  base   stage-v3 as in the app: first reaction bar within 10 sessions, plan at its close, next-day
         entry (open if <= max entry, else a limit there for that session), exit A.
  r15/r20  the same with a 15 / 20 session reaction window.
  z5/z10/z20  no reaction bar: at the close of the dip's first candidate with a stage-2 plan, a buy
         limit at min(close, support zone top, max entry) for 5 / 10 / 20 sessions. A gap to or below
         the stop or a close below the stop before the fill cancels it. Fill at the open when the open
         is at or under the limit, else at the limit. Same plan, exit A (close below stop -> next open,
         T1 limit sells all, 60-session cap). The strategy's own signal-day limits apply (Swing ATR >= 3%);
         the reaction-volume limit has no reaction bar to read and is skipped.

Per strategy and period (by signal date: pick 2017-2022, confirm 2023-): dips, trades, fill rate,
win rate, mean / median return, mean excess over the same ticker's any-day hold of the same length
(rescore.bench_curve), and return per dip (sum of returns / dips).

CLI: python -m edge_lab.more_trades HISTORY_DIR --market SPY.json --out rows.json [--tickers 종목목록.txt]
     python -m edge_lab.more_trades --summary rows.json [rows2.json ...]
"""
import argparse
import json
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import operating, plans
from .planning import blocked, plan_at
from .rescore import bench_curve
from .stage_stats import dips
from .stages import RULES, TickerData, run_episode

STRATEGIES = operating.STRATEGIES
REACTION_WINDOWS = {'base': 10, 'r15': 15, 'r20': 20}
LIMIT_DAYS = {'z5': 5, 'z10': 10, 'z20': 20}
VARIANTS = tuple(REACTION_WINDOWS) + tuple(LIMIT_DAYS)
PICK = ('2017-01-01', '2022-12-31')
CONFIRM = ('2023-01-01', '9999-12-31')
START = 200


def limit_fill(bars, i, limit, stop, days):
    """(index, price) of a buy limit placed at the close of bar i, or (None, reason)."""
    for d in range(i + 1, min(len(bars), i + 1 + days)):
        b = bars[d]
        if b['open'] <= stop:
            return None, 'gap_below_stop'
        if b['open'] <= limit:
            return (d, b['open']), None
        if b['low'] <= limit:
            return (d, limit), None
        if b['close'] < stop:
            return None, 'closed_below_stop'
    return None, 'unfilled'


def trade(bars, bench, e, price, plan):
    """(ret, excess, hold, how) for exit A from fill bar e, or None when history runs out."""
    if not price > plan['stop']:
        return None
    res = plans.simulate(bars, e, price, plan, 'A')
    if res is None:
        return None
    b = bench[res['held']] if res['held'] < len(bench) else None
    how = 'target' if res['first'] == 'target' else 'stop' if res['first'] in ('stop', 'raised_stop') else 'time'
    return res['ret'], None if b is None else res['ret'] - b, res['held'] + 1, how


def dip_reaction(data, group, window):
    """The dip's stage-v3 trade with a reaction window of `window` sessions (as stage_stats.dip_episodes)."""
    rules = dict(RULES, reaction_window=window, reaction_windows={})
    eps = [run_episode(data, sig, rules) for sig in group]
    if any(ep.outcome == 'incomplete' for ep in eps):
        return 'incomplete', None
    passed = [ep for ep in eps if ep.stage >= 3 and ep.reaction is not None]
    if not passed:
        return ('reaction_fail' if any(ep.reaction is not None for ep in eps) else 'no_reaction'), None
    ep = min(passed, key=lambda x: (x.reaction, x.signal))
    if ep.outcome != 'entered' or ep.ret is None:
        return ep.outcome if ep.outcome != 'entered' else 'incomplete', None
    return 'entered', (ep.entry_index, ep.entry, ep._p3)


def dip_limit(data, group, days):
    """The dip's zone-limit trade, or (reason, None)."""
    bars = data.bars
    for sig in group:
        i = sig['index']
        if i + days + plans.MAX_HOLD >= len(bars):
            return 'incomplete', None
        cfg = operating.default(sig['strategy'])
        f, window = operating.limits(cfg)
        f = {k: v for k, v in f.items() if k != 'reaction_volume_max'}
        if f and blocked(data, sig, i, f):
            continue
        plan, _ = plan_at(data, sig, i, window=window)
        if plan is None or operating.plan_ok(cfg, plan):
            continue
        close = bars[i]['close']
        limit = min(close, plan['stop_zone']['top'], plans.max_entry(plan))
        if not limit > plan['stop']:
            continue
        got, why = limit_fill(bars, i, limit, plan['stop'], days)
        if got is None:
            return why, None
        return 'entered', (got[0], got[1], plan)
    return 'no_plan', None


def ticker_rows(data, signals):
    bars, bench = data.bars, bench_curve(data.bars)
    rows = []
    sigs = [s for s in signals if s['strategy'] in STRATEGIES and s['index'] >= START]
    for group in dips(sigs):
        if group[-1]['index'] + max(LIMIT_DAYS.values()) + max(REACTION_WINDOWS.values()) + plans.MAX_HOLD + 2 >= len(bars):
            continue  # too recent for every variant to finish: left out of all of them alike
        row = dict(s=group[0]['strategy'], t=data.ticker, d=data.dates[group[0]['index']], v={})
        for name in VARIANTS:
            if name in REACTION_WINDOWS:
                why, got = dip_reaction(data, group, REACTION_WINDOWS[name])
            else:
                why, got = dip_limit(data, group, LIMIT_DAYS[name])
            if why == 'incomplete':
                row['v'][name] = 'incomplete'
                continue
            t = trade(bars, bench, *got) if got else None
            row['v'][name] = [round(t[0], 5), None if t[1] is None else round(t[1], 5), t[2], t[3],
                              data.dates[got[0]]] if t else why
        rows.append(row)
    return rows


def _work(args):
    path, market = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 300:
            return []
        data = TickerData(Path(path).stem, bars, market)
        return ticker_rows(data, all_signals(data))
    except Exception as e:
        return [dict(error=f'{Path(path).stem}: {type(e).__name__}: {e}')]


def _stats(rows, name):
    done = [r for r in rows if r['v'].get(name) != 'incomplete']
    trades = [r['v'][name] for r in done if isinstance(r['v'][name], list)]
    n, k = len(done), len(trades)
    if not k:
        return dict(dips=n, trades=0)
    rets = [t[0] for t in trades]
    ex = [t[1] for t in trades if t[1] is not None]
    sd = statistics.pstdev(ex) if len(ex) > 1 else 0
    mx = statistics.mean(ex) if ex else None
    return dict(dips=n, trades=k, fill=k / n if n else None, win=sum(r > 0 for r in rets) / k,
                mean=statistics.mean(rets), median=statistics.median(rets), excess=mx,
                excess_lo=None if mx is None else mx - 1.96 * sd / len(ex) ** 0.5,
                per_dip=sum(rets) / n if n else None, hold=statistics.mean(t[2] for t in trades),
                target=sum(t[3] == 'target' for t in trades) / k, stop=sum(t[3] == 'stop' for t in trades) / k)


def summarize(rows):
    out = {}
    for s in STRATEGIES:
        for label, (a, b) in (('pick', PICK), ('confirm', CONFIRM)):
            part = [r for r in rows if r['s'] == s and a <= r['d'] <= b]
            out[f'{s}|{label}'] = {v: _stats(part, v) for v in VARIANTS}
    return out


def table(summary):
    def pct(x):
        return '' if x is None else f'{x * 100:+.2f}%'
    lines = []
    for key, by in summary.items():
        lines.append(f'\n### {key}')
        lines.append('| 안 | 눌림 | 거래 | 체결률 | 승률 | 평균 | 중앙 | 무작위 대비(하한) | 눌림당 | 보유일 | 목표/손절 |')
        lines.append('|---|---|---|---|---|---|---|---|---|---|---|')
        for v, x in by.items():
            if not x.get('trades'):
                lines.append(f"| {v} | {x['dips']} | 0 |||||||||")
                continue
            lines.append(f"| {v} | {x['dips']} | {x['trades']} | {x['fill'] * 100:.0f}% | {x['win'] * 100:.1f}% | "
                         f"{pct(x['mean'])} | {pct(x['median'])} | {pct(x['excess'])} ({pct(x['excess_lo'])}) | "
                         f"{pct(x['per_dip'])} | {x['hold']:.0f} | {x['target'] * 100:.0f}/{x['stop'] * 100:.0f}% |")
    return '\n'.join(lines)


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history', nargs='?')
    ap.add_argument('--market')
    ap.add_argument('--out')
    ap.add_argument('--tickers', help='only these tickers (one per line or comma separated)')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--summary', nargs='+', help='print the tables of saved row files')
    a = ap.parse_args(argv)
    if a.summary:
        rows = [r for p in a.summary for r in json.loads(Path(p).read_text())['rows']]
        print(table(summarize(rows)))
        return
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper() and p.stem != 'SPY')
    if a.tickers:
        import re
        want = {t.strip().upper() for t in re.split(r'[\s,]+', Path(a.tickers).read_text()) if t.strip()}
        files = [p for p in files if p.stem in want]
    rows, errors = [], []
    with ProcessPoolExecutor(a.workers) as pool:
        for part in pool.map(_work, [(str(p), market) for p in files], chunksize=2):
            for r in part:
                (errors if 'error' in r else rows).append(r)
    Path(a.out).write_text(json.dumps(dict(rows=rows, errors=errors), ensure_ascii=False, separators=(',', ':')))
    print(f'{len(files)} tickers, {len(rows)} dips, {len(errors)} errors -> {a.out}')
    print(table(summarize(rows)))


if __name__ == '__main__':
    main()
