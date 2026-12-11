"""Research (2026-12-11): structural stops, fewer Fibonacci legs and a half/half exit.

Agreed in words with the user before running; the app and the operating rules are unchanged.
Each dip (stage_stats.dips) of the operating strategies is traded two ways on the same signals:

  base  stage-v3.1 as in the app (more_trades 'base' with the current per-strategy reaction window).
  new   the same stage flow (first reaction bar in the window, the strategy's limits, next-day entry:
        open when at or under the max entry, else a limit there) with a different plan and exit:
        - stop: Discount 50/200 (and touch) = the discount zone bottom - 0.25 ATR; Swing AVWAP = the
          swing low that anchors the AVWAP - 0.25 ATR. When a swing low, a chart-pattern level or a
          round number lies within 0.5 ATR under that base, the stop goes 0.25 ATR under it instead.
          No distance cap.
        - Fibonacci: only the last big down leg (20-bar pivots) and the last rebound up leg
          (8-bar pivots), retracements 0.382/0.5/0.618/0.786; no extensions. Other evidence as
          before (swing highs/lows, flips, Volume Profile, patterns, strategy levels), plus round
          numbers and the AVWAP anchored at the big leg's high.
        - T1: the first zone above the close with 2+ sources whose bottom - 0.1 ATR gives reward/risk
          >= 1.5 (within 15 ATR). Sell half there (limit).
        - T2: the next 2+ zone above T1 holding a big-leg 0.382/0.5 retracement, a gap origin, the
          high-anchored AVWAP or a pattern's measured target; bottom - 0.1 ATR. None -> T1 sells all.
        - after the T1 fill the rest's stop moves to the entry price; a close below the stop sells
          at the next open; 60-session cap; costs as plans.COST.

Rows hold both variants per dip. Periods by signal date: pick 2017-2022, confirm 2023-.

CLI: python -m edge_lab.plan_study HISTORY_DIR --market SPY.json --out rows.json
     python -m edge_lab.plan_study --summary rows.json
"""
import argparse
import json
import math
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import operating, plans
from .levels import cluster
from .more_trades import CONFIRM, PICK, START, trade
from .planning import blocked, context, evidence, extras
from .rescore import bench_curve
from .stage_stats import dips
from .stages import RULES, TickerData, is_reaction, reaction_window, run_episode

STRATEGIES = operating.STRATEGIES
RETRACE = (0.382, 0.5, 0.618, 0.786)
BUFFER = 0.25
NUDGE = 0.5
LIMIT_BELOW = 0.1
T1_MAX_ATR = 15.0
VARIANTS = ('base', 'new', 'final')
SWING_ATR_PCT = 0.02  # 'final': Swing AVWAP volatility limit 2% (stage-v3.1 uses 3%)
MAX_STOP_PCT = 0.15  # 'final': skip when the stop is more than 15% under the close
SUPPORT_ATR = 3.0   # 'final': Discount 50 (and touch) needs a 2+ support zone this close above the stop


def round_step(p):
    return 10 ** math.floor(math.log10(p)) / 2 if p > 0 else None


def new_levels(data, sig, d, atr):
    """Evidence levels at the close of d with the reduced Fibonacci set, round numbers, high AVWAP."""
    ev = evidence(data)
    extra, _ = extras(context(data), sig, d)
    out = [x for x in ev.levels(d, atr, [x for x in extra if x[2]]) if x[0] != 'fib']
    z20 = ev.zigzag(20, d, atr)
    downs = [(a, b) for a, b in zip(z20, z20[1:]) if a[0] == 'H']
    big = downs[-1] if downs else None
    if big:
        hi, lo = big[0][2], big[1][2]
        out += [('fib', f'Fib big {r}', lo + r * (hi - lo), 'big') for r in RETRACE]
        k0 = big[0][1]
        pv = sum((b['high'] + b['low'] + b['close']) / 3 * b['volume'] for b in data.bars[k0:d + 1])
        vol = sum(b['volume'] for b in data.bars[k0:d + 1])
        if vol > 0:
            out.append(('avwap_hi', 'AVWAP from high', pv / vol, 'avwap_hi'))
    z8 = ev.zigzag(8, d, atr)
    ups = [(a, b) for a, b in zip(z8, z8[1:]) if a[0] == 'L']
    if ups:
        lo, hi = ups[-1][0][2], ups[-1][1][2]
        out += [('fib', f'Fib rebound {r}', hi - r * (hi - lo), 'reb') for r in RETRACE]
    close = data.bars[d]['close']
    step = round_step(close)
    if step:
        k = math.floor((close - 20 * atr) / step)
        while k * step <= close + 20 * atr:
            if k > 0:
                out.append(('round', f'round {k * step:g}', k * step, 'round'))
            k += 1
    return out


def base_stop(data, sig, states):
    s = sig['strategy']
    if s.startswith('Discount'):
        return sig.get('bottom')
    if s == 'Swing AVWAP':
        st = states[sig['index']]
        i = sig['index']
        low20 = min(b['low'] for b in data.bars[max(0, i - 20):i + 1])
        a = st.anchor_price
        return a if a is not None and a < data.bars[i]['close'] else low20
    return None


def new_plan(data, sig, d, states, final=False):
    """(plan, None) or (None, reason) at the close of session d."""
    atr = data.atr(d)
    if not atr:
        return None, 'no_atr'
    base = base_stop(data, sig, states)
    if base is None:
        return None, 'no_base'
    lv = new_levels(data, sig, d, atr)
    ref = data.bars[d]['close']
    under = [p for f, n, p, _ in lv if base - NUDGE * atr <= p < base
             and (f == 'round' or f == 'pattern' or (f == 'hl' and n == 'swing low'))]
    stop = (min(under) if under else base) - BUFFER * atr
    if not stop < ref:
        return None, 'stop_above_close'
    risk = ref - stop
    zones = cluster(lv, atr)
    if final:
        if risk > MAX_STOP_PCT * ref:
            return None, 'stop_too_far'
        if sig['strategy'].startswith('Discount 50') and not any(
                z['strength'] >= 2 and z['top'] < ref and z['bottom'] > stop and z['bottom'] >= ref - SUPPORT_ATR * atr
                for z in zones):
            return None, 'no_support_zone'
    above = sorted((z for z in zones if z['bottom'] > ref and z['strength'] >= 2), key=lambda z: z['bottom'])
    t1z = next((z for z in above if z['bottom'] - LIMIT_BELOW * atr - ref >= plans.RR * risk
                and z['bottom'] <= ref + T1_MAX_ATR * atr), None)
    if t1z is None:
        return None, 'no_target'

    def t2_ok(z):
        return any(f in ('gap', 'avwap_hi') or n.startswith(('Fib big 0.382', 'Fib big 0.5'))
                   or (f == 'pattern' and 'target' in n) for f, n, _ in z['members'])
    t2z = next((z for z in above if z['bottom'] > t1z['top'] and t2_ok(z)), None)
    t1 = t1z['bottom'] - LIMIT_BELOW * atr
    t2 = t2z['bottom'] - LIMIT_BELOW * atr if t2z else None
    return dict(stop=stop, t1=t1, t2=t2, t1_zone=t1z, t2_zone=t2z, atr=atr, ref=ref,
                rr=(t1 - ref) / risk, strength=t1z['strength']), None


def simulate_half(bars, e, entry, plan, max_hold=plans.MAX_HOLD):
    """Half at T1, half at T2 (T1 when there is no T2); stop to entry after T1. dict or None."""
    last = e + max_hold
    if last >= len(bars):
        return None
    t2 = plan['t2'] if plan['t2'] is not None else plan['t1']
    legs = [dict(w=0.5, t=plan['t1'], done=False), dict(w=0.5, t=t2, done=False)]
    stop, sell_open, fills, first, hit1 = plan['stop'], False, [], None, False
    for d in range(e, last + 1):
        b = bars[d]
        if sell_open:
            for leg in legs:
                if not leg['done']:
                    fills.append((leg['w'], b['open']))
                    leg['done'] = True
            first = first or ('stop' if not hit1 else 'breakeven')
            break
        for leg in legs:
            if leg['done']:
                continue
            price = b['open'] if d > e and b['open'] >= leg['t'] else leg['t'] if b['high'] >= leg['t'] else None
            if price is not None:
                fills.append((leg['w'], price))
                leg['done'] = True
                first = first or 'target'
        if legs[0]['done'] and not hit1:
            hit1 = True
            stop = max(stop, entry)
        if all(leg['done'] for leg in legs):
            break
        if b['close'] < stop:
            sell_open = True
    for leg in legs:
        if not leg['done']:
            fills.append((leg['w'], bars[d]['close']))
            leg['done'] = True
            first = first or 'time'
    gross = sum(w * p * (1 - plans.COST) for w, p in fills)
    return dict(ret=gross / (entry * (1 + plans.COST)) - 1, held=d - e, first=first, t1=hit1)


def dip_base(data, group):
    eps = [run_episode(data, sig, RULES) for sig in group]
    if any(ep.outcome == 'incomplete' for ep in eps):
        return 'incomplete', None
    passed = [ep for ep in eps if ep.stage >= 3 and ep.reaction is not None]
    if not passed:
        return ('reaction_fail' if any(ep.reaction is not None for ep in eps) else 'no_reaction'), None
    ep = min(passed, key=lambda x: (x.reaction, x.signal))
    if ep.outcome != 'entered' or ep.ret is None:
        return ep.outcome if ep.outcome != 'entered' else 'incomplete', None
    return 'entered', (ep.entry_index, ep.entry, ep._p3)


def dip_new(data, group, states, final=False):
    """The stage-v3 flow with new_plan; returns (why, (e, price, plan)) for the dip's first trade."""
    bars = data.bars
    best, seen = None, False
    for sig in group:
        i = sig['index']
        cfg = operating.default(sig['strategy'])
        f, _ = operating.limits(cfg)
        if final and 'atr_pct_min' in f:
            f = dict(f, atr_pct_min=SWING_ATR_PCT)
        end = i + reaction_window(sig['strategy'], RULES)
        if end >= len(bars):
            return 'incomplete', None
        rsi0 = data.rsi(i)
        for d in range(i + 1, end + 1):
            if not is_reaction(data, sig, None, d, rsi0, RULES):
                continue
            why = ('filter:grade' if not operating.grade_ok(cfg, data.grade(i)) else
                   'filter:rsi' if not operating.rsi_ok(cfg, rsi0) else blocked(data, sig, d, f) if f else None)
            plan = None
            if why is None:
                plan, why = new_plan(data, sig, d, states, final)
            if plan is not None and (best is None or (d, i) < (best[0], best[1])):
                best = (d, i, plan, cfg)
            seen = True
            break
    if best is None:
        return ('reaction_fail' if seen else 'no_reaction'), None
    d, i, plan, cfg = best
    got, why = plans.enter(bars, d, plan, cfg['entry'])
    if got is None:
        return 'missed', None
    return 'entered', (got[0], got[1], plan)


def trade_new(bars, bench, e, price, plan):
    if not price > plan['stop']:
        return None
    res = simulate_half(bars, e, price, plan)
    if res is None:
        return None
    b = bench[res['held']] if res['held'] < len(bench) else None
    return res['ret'], None if b is None else res['ret'] - b, res['held'] + 1, res['first'], res['t1']


def ticker_rows(data, signals):
    from engine import calculate
    bars, bench = data.bars, bench_curve(data.bars)
    states = calculate(data.objs)
    rows = []
    sigs = [s for s in signals if s['strategy'] in STRATEGIES and s['index'] >= START]
    for group in dips(sigs):
        if group[-1]['index'] + 20 + plans.MAX_HOLD + 2 >= len(bars):
            continue
        row = dict(s=group[0]['strategy'], t=data.ticker, d=data.dates[group[0]['index']], v={})
        why, got = dip_base(data, group)
        if why == 'incomplete':
            continue
        t = trade(bars, bench, *got) if got else None
        row['v']['base'] = ([round(t[0], 5), None if t[1] is None else round(t[1], 5), t[2], t[3],
                             round((got[2]['ref'] - got[2]['stop']) / got[2]['atr'], 2)] if t else why)
        for name, final in (('new', False), ('final', True)):
            why, got = dip_new(data, group, states, final)
            if why == 'incomplete':
                break
            t = trade_new(bars, bench, *got) if got else None
            row['v'][name] = ([round(t[0], 5), None if t[1] is None else round(t[1], 5), t[2], t[3],
                               round((got[2]['ref'] - got[2]['stop']) / got[2]['atr'], 2), t[4],
                               got[2]['t2'] is not None] if t else why)
        if why == 'incomplete':
            continue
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
    trades = [r['v'][name] for r in rows if isinstance(r['v'].get(name), list)]
    n, k = len(rows), len(trades)
    if not k:
        return dict(dips=n, trades=0)
    rets = [t[0] for t in trades]
    ex = [t[1] for t in trades if t[1] is not None]
    sd = statistics.pstdev(ex) if len(ex) > 1 else 0
    mx = statistics.mean(ex) if ex else None
    return dict(dips=n, trades=k, win=sum(r > 0 for r in rets) / k, mean=statistics.mean(rets),
                median=statistics.median(rets), excess=mx,
                excess_lo=None if mx is None else mx - 1.96 * sd / len(ex) ** 0.5,
                per_dip=sum(rets) / n if n else None, hold=statistics.mean(t[2] for t in trades),
                stop=sum(t[3] in ('stop',) for t in trades) / k, target=sum(t[3] == 'target' for t in trades) / k,
                worst=min(rets), risk_atr=statistics.median(t[4] for t in trades))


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
        lines.append('| 안 | 눌림 | 거래 | 승률 | 평균 | 중앙 | 무작위 대비(하한) | 눌림당 | 보유일 | 목표 먼저/손절 먼저 | 손절 거리(ATR) | 최악 |')
        lines.append('|---|---|---|---|---|---|---|---|---|---|---|---|')
        for v, x in by.items():
            if not x.get('trades'):
                lines.append(f"| {v} | {x['dips']} | 0 ||||||||||")
                continue
            lines.append(f"| {v} | {x['dips']} | {x['trades']} | {x['win'] * 100:.1f}% | {pct(x['mean'])} | "
                         f"{pct(x['median'])} | {pct(x['excess'])} ({pct(x['excess_lo'])}) | {pct(x['per_dip'])} | "
                         f"{x['hold']:.0f} | {x['target'] * 100:.0f}/{x['stop'] * 100:.0f}% | {x['risk_atr']:.1f} | "
                         f"{pct(x['worst'])} |")
    return '\n'.join(lines)


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history', nargs='?')
    ap.add_argument('--market')
    ap.add_argument('--out')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--limit', type=int, help='first N tickers only (smoke test)')
    ap.add_argument('--summary', nargs='+')
    a = ap.parse_args(argv)
    if a.summary:
        rows = [r for p in a.summary for r in json.loads(Path(p).read_text())['rows']]
        print(table(summarize(rows)))
        return
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.replace('-', '').isupper() and p.stem != 'SPY')
    if a.limit:
        files = files[:a.limit]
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
