"""Strategy-native exits (research only, nothing in the app uses it). 2026-12-10.

Every strategy has so far been scored with one common plan (zone stop, T1, 20 sessions).
This study re-scores the same entries with each strategy's own exit logic, as the user
specified, next to the common plan, so a strategy is judged by its own rules.

Entry (decided 'C'): the open of the session after the Stage 3 reaction bar; skipped when
that open is at or below the stop. Costs 10bps per side. Safety cap: 60 sessions.

Swing AVWAP
  stop   a thin zone made of the AVWAP (engine.calculate) on the decision day and the
         current swing's Fibonacci retracements (0.5 / 0.618 / 0.786 of anchor low -> high)
         that lie within the cap of it; width <= ZONE_CAP_ATR x ATR. Exit at the close
         when the close ends below the zone bottom.
  target first of: the swing ends (AVWAP regime turns to a high anchor; exit at that
         close); the high reaches 75% of the Discount 50 -> Premium range; the high reaches
         the nearest of the previous swing high or the 1.272 / 1.618 extension.
Discount (50 / 200, and the touch variants)
  stop   unchanged (zone bottom - 0.5 ATR, intraday).
  target the nearest zone above the entry (+0.5 ATR) where at least two kinds of evidence
         overlap: Fibonacci retracements of the down leg, the close before a gap down in
         that leg, Volume Profile POC/VAH/VAL, and 50% / 70% of the way to Premium.
         Fallback when no zone: 50% of the way to Premium (counted in 'fallback').
Harmonics (textbook)
  stop   below X (intraday). target 38.2% of AD retraced from D (T1); 61.8% reported as T2.

Rows: strategy x exit -> n, win, mean, median, p5, stop / target share, average hold,
mean per held session, and the mean by period (2017-19 / 2020-22 / 2023-26).
S&P 500 is already-seen data: a rule picked here needs the unseen S&P 600 once.

CLI: python -m edge_lab.native_exits HISTORY_DIR --market SPY.json --out native.json
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .price_map import zones
from .stages import RULES, TickerData, run_episode
from .stage_stats import plan_trade

CAP = 60
ZONE_CAP_ATR = 1.0
COST = 10 / 10000
PERIODS = (('2017-19', '2017', '2019'), ('2020-22', '2020', '2022'), ('2023-26', '2023', '2026'))


def _fill(price, entry):
    return price * (1 - COST) / (entry * (1 + COST)) - 1


def run_exit(bars, e, entry, stop=None, stop_close=None, target=None, flip=None, cap=CAP):
    """Walk from bar e. stop: intraday level; stop_close: close-basis level; target: level
    (gap above fills at the open); flip(d) -> True exits at that close. Returns (ret, how, held)."""
    last = min(len(bars) - 1, e + cap)
    if e >= len(bars) or last <= e:
        return None
    for d in range(e, last + 1):
        b = bars[d]
        if stop is not None:
            if d > e and b['open'] <= stop:
                return _fill(b['open'], entry), 'stop', d - e
            if b['low'] <= stop:
                return _fill(stop, entry), 'stop', d - e
        if target is not None:
            if d > e and b['open'] >= target:
                return _fill(b['open'], entry), 'target', d - e
            if b['high'] >= target:
                return _fill(target, entry), 'target', d - e
        if stop_close is not None and b['close'] < stop_close:
            return _fill(b['close'], entry), 'stop', d - e
        if flip is not None and d > e and flip(d):
            return _fill(b['close'], entry), 'swing_end', d - e
    if last < e + cap:
        return None  # not enough history to finish
    return _fill(bars[last]['close'], entry), 'time', last - e


class Context:
    """Per-ticker series the native exits need (all causal: read at index <= the decision day)."""

    def __init__(self, data):
        from engine import calculate
        from discount_signals import evaluate
        self.data = data
        self.states = calculate(data.objs)
        self.layers = [{l['period']: l for l in day['layers']} for day in evaluate(data.objs)]

    def layer(self, d, period):
        l = self.layers[d].get(period) if d < len(self.layers) else None
        if not l or l.get('top') is None or l.get('premium_bottom') is None:
            return None
        return l

    def toward_premium(self, d, period, share):
        l = self.layer(d, period)
        if not l or not l['premium_bottom'] > l['top']:
            return None
        return l['top'] + share * (l['premium_bottom'] - l['top'])


def swing_native(ctx, ep, d, e, entry, atr):
    bars, st = ctx.data.bars, ctx.states[d]
    vwap = st.vwap
    if vwap is None:
        return None, {}
    lo = st.anchor_price if st.direction == 1 and st.anchor_price else min(b['low'] for b in bars[max(0, d - 60):d + 1])
    a = ctx.data.index.get(st.anchor_date, max(0, d - 60)) if st.anchor_date else max(0, d - 60)
    hi = max(b['high'] for b in bars[a:d + 1])
    fibs = [hi - r * (hi - lo) for r in (0.5, 0.618, 0.786)] if hi > lo else []
    members = [vwap] + [f for f in fibs if abs(f - vwap) <= ZONE_CAP_ATR * atr]
    top, bottom = max(members), min(members)
    bottom = max(bottom, top - ZONE_CAP_ATR * atr)
    if not entry > bottom:
        return None, {}
    floor = entry + 0.5 * atr
    cands = []
    p75 = ctx.toward_premium(d, 50, 0.75)
    if p75 and p75 > floor:
        cands.append(p75)
    swings = [p for p in ctx.data.map.small if p[3] <= d and p[0] == 'H' and p[2] > floor]
    if swings:
        cands.append(min(p[2] for p in swings[-6:]) if any(p[2] > floor for p in swings[-6:]) else swings[-1][2])
    if hi > lo:
        cands += [x for x in (lo + 1.272 * (hi - lo), lo + 1.618 * (hi - lo)) if x > floor]
    target = min(cands) if cands else None
    flip = lambda k: ctx.states[k].direction == -1 and ctx.states[k - 1].direction == 1
    r = run_exit(bars, e, entry, stop_close=bottom, target=target, flip=flip)
    return r, dict(zone=(bottom, top), target=target)


def discount_levels(ctx, ep, sig, d):
    bars = ctx.data.bars
    i = sig['index']
    start = max(0, i - 60)
    hi_k = max(range(start, i + 1), key=lambda k: bars[k]['high'])
    hi = bars[hi_k]['high']
    lo = min(b['low'] for b in bars[hi_k:d + 1])
    out = []
    if hi > lo:
        out += [('fib', f'Fib {r}', lo + r * (hi - lo)) for r in (0.382, 0.5, 0.618)]
    for k in range(hi_k + 1, d + 1):
        if bars[k]['open'] < bars[k - 1]['low']:
            out.append(('gap', 'gap', bars[k - 1]['close']))
    out += ctx.data.map.volume_levels(d)
    period = int(sig['strategy'].split()[1])
    for share in (0.5, 0.7):
        x = ctx.toward_premium(d, period, share)
        if x:
            out.append(('range', f'{int(share * 100)}% to premium', x))
    return out, period


def discount_native(ctx, ep, sig, d, e, entry, atr):
    levels, period = discount_levels(ctx, ep, sig, d)
    floor = entry + 0.5 * atr
    above = [z for z in zones(levels, atr) if z['bottom'] > floor]
    fallback = False
    if above:
        target = min(z['bottom'] for z in above)
    else:
        target = ctx.toward_premium(d, period, 0.5)
        fallback = True
        if target is None or target <= floor:
            target = None
    r = run_exit(ctx.data.bars, e, entry, stop=ep.stop, target=target)
    return r, dict(target=target, fallback=fallback)


def harmonics_native(ctx, ep, sig, d, e, entry, t2=False):
    xad = sig.get('xad')
    if not xad:
        return None, {}
    x, a, dd = xad
    if not (x < entry and a > dd):
        return None, {}
    target = dd + (0.618 if t2 else 0.382) * (a - dd)
    if target <= entry:
        return None, {}
    return run_exit(ctx.data.bars, e, entry, stop=x, target=target), dict(target=target)


def ticker_rows(data, signals, rules=RULES):
    """{strategy: {exit: [(ret, how, held, year)]}} for one ticker."""
    ctx = Context(data)
    bars = data.bars
    out = {}
    def put(s, name, r):
        if r is not None:
            out.setdefault(s, {}).setdefault(name, []).append((r[0], r[1], r[2], year))
    for sig in signals:
        ep = run_episode(data, sig, rules)
        r3 = ep.reaction
        if ep.outcome == 'incomplete' or r3 is None or ep.stop is None or r3 + 1 >= len(bars):
            continue
        e, entry = r3 + 1, bars[r3 + 1]['open']
        if not entry > ep.stop:
            continue
        year = bars[e]['date'][:4]
        atr = data.atr(r3) or 0
        if not atr:
            continue
        s = ep.strategy
        common = plan_trade(bars, e, entry, ep.stop, ep.t1) if ep.t1 and entry < ep.t1 else None
        if common is not None:
            put(s, 'common: stop·T1·20d', (common[0], common[3], None))
        put(s, 'hold 20d', run_exit(bars, e, entry, cap=20))
        if s == 'Swing AVWAP':
            r, _ = swing_native(ctx, ep, r3, e, entry, atr)
            put(s, 'native', r)
        elif s.startswith('Discount'):
            r, info = discount_native(ctx, ep, sig, r3, e, entry, atr)
            put(s, 'native', r)
            if r is not None and info.get('fallback'):
                put(s, 'native (fallback only)', r)
        elif s == 'Harmonics':
            put(s, 'native T1', harmonics_native(ctx, ep, sig, r3, e, entry)[0])
            put(s, 'native T2', harmonics_native(ctx, ep, sig, r3, e, entry, t2=True)[0])
    return out


def summarize(rows):
    rets = sorted(r[0] for r in rows)
    n = len(rets)
    if not n:
        return None
    held = [r[2] for r in rows if r[2] is not None]
    mean = sum(rets) / n
    avg_hold = sum(held) / len(held) if held else None
    by = {}
    for label, a, b in PERIODS:
        xs = [r[0] for r in rows if a <= r[3] <= b]
        by[label] = (sum(xs) / len(xs), len(xs)) if xs else None
    return dict(n=n, win=sum(x > 0 for x in rets) / n, mean=mean, median=rets[n // 2], p5=rets[int(0.05 * n)],
                stop=sum(r[1] == 'stop' for r in rows) / n, target=sum(r[1] == 'target' for r in rows) / n,
                swing_end=sum(r[1] == 'swing_end' for r in rows) / n, hold=avg_hold,
                per_day=mean / avg_hold if avg_hold else None, by_period=by)


def markdown(result):
    pct = lambda x: '—' if x is None else f'{x * 100:+.2f}%'
    lines = [f"# 전략 고유 청산 비교 ({result['tickers']}종목, {result['start']}~{result['end']})", '',
             '진입: 반응 봉 다음 날 시가(C). 기술 통계(겹치는 거래 포함, 이미 본 데이터).', '']
    for s, exits in result['stats'].items():
        lines += [f'## {s}', '', '| 청산 | 건수 | 승률 | 평균 | 중앙값 | 하위 5% | 손절 | 목표 | 스윙 종료 | 평균 보유 | 하루당 | 17-19 | 20-22 | 23-26 |',
                  '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for name, r in exits.items():
            if not r:
                continue
            per = ' | '.join(pct(r['by_period'][p][0]) if r['by_period'][p] else '—' for p, _, _ in PERIODS)
            hold = f"{r['hold']:.1f}" if r['hold'] is not None else '—'
            lines.append(f"| {name} | {r['n']} | {r['win'] * 100:.1f}% | {pct(r['mean'])} | {pct(r['median'])} | {pct(r['p5'])} | "
                         f"{r['stop'] * 100:.0f}% | {r['target'] * 100:.0f}% | {r['swing_end'] * 100:.0f}% | {hold} | {pct(r['per_day'])} | {per} |")
        lines.append('')
    return '\n'.join(lines)


def _work(args):
    path, market = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 260:
            return None
        data = TickerData(Path(path).stem, bars, market)
        return dict(rows=ticker_rows(data, all_signals(data)), first=bars[0]['date'], last=bars[-1]['date'])
    except Exception as e:
        return dict(error=f'{Path(path).stem}: {e}')


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history')
    ap.add_argument('--market')
    ap.add_argument('--out', required=True)
    ap.add_argument('--workers', type=int, default=4)
    a = ap.parse_args(argv)
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper() and p.stem != 'SPY')
    total, used, errors, first, last = {}, 0, [], None, None
    with ProcessPoolExecutor(a.workers) as pool:
        for part in pool.map(_work, [(str(p), market) for p in files], chunksize=4):
            if part is None:
                continue
            if 'error' in part:
                errors.append(part['error'])
                continue
            for s, exits in part['rows'].items():
                for name, rows in exits.items():
                    total.setdefault(s, {}).setdefault(name, []).extend(rows)
            used += 1
            first = min(first or part['first'], part['first'])
            last = max(last or part['last'], part['last'])
    stats = {s: {name: summarize(rows) for name, rows in exits.items()} for s, exits in total.items()}
    result = dict(version='native-exits-1', tickers=used, start=first, end=last, errors=errors, stats=stats)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    out.with_suffix('.md').write_text(markdown(result))
    print(f'{used} tickers, {len(errors)} errors -> {out}')


if __name__ == '__main__':
    main()
