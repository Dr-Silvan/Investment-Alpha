"""Stop-rule study for the stage-v2 plan (research only, nothing in the app uses it).

Question (2026-12-10): with the plan's stop, first-touch success drops ~30%p versus
holding 20 sessions without a stop. Is the stop too tight, and does the analysis gauge
(buy votes on the decision day) separate the bad cases?

For every episode that reached stage 2 / 3 / 4, the same entry as edge_lab.stage_stats
(next open after the signal / after the reaction bar / the entry itself) is traded with:

  stop   'z0.5' 'z1.0' 'z1.5' 'z2.0'  zone bottom - k*ATR (z0.5 = current plan), 'none'
  basis  'low'    exit when the low touches the stop (gap below: at the open)
         'close'  exit at the close when the close ends below the stop
  target 't1'     exit at T1 (unchanged), 'hold' no target
  time   close of the 20th session

Each result row: n, win rate, mean, median, 5th percentile, worst, stop / target share.
Rows are split by gate: all, buy0 (no buy vote), buy1+ and buy2+ on the decision day.
Overlapping trades are not removed: descriptive, not a validation. S&P 500 is already
seen data, so a rule picked here is a candidate to record forward, not a verdict.

CLI: python -m edge_lab.stop_study HISTORY_DIR --market SPY.json --out stop_study.json
     (also writes stop_study.md next to it)
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .stages import RULES, TickerData, run_episode

STOPS = ('z0.5', 'z1.0', 'z1.5', 'z2.0', 'none')
BASES = ('low', 'close')
TARGETS = ('t1', 'hold')
GATES = ('all', 'buy0', 'buy1+', 'buy2+')
STAGES = (2, 3, 4)
DAYS = 20


def trade(bars, e, price, stop, t1, basis='low', days=DAYS, cost_bps=10):
    """Enter at price on bar e. stop / t1 may be None. Returns (ret, how) or None."""
    x = e + days
    if price is None or e < 0 or x >= len(bars) or not price > 0:
        return None
    if stop is not None and not stop < price:
        return None
    if t1 is not None and not price < t1:
        t1 = None
    cost = cost_bps / 10000
    buy = price * (1 + cost)
    for d in range(e, x + 1):
        b = bars[d]
        out = None
        if stop is not None:
            if basis == 'low':
                if d > e and b['open'] <= stop:
                    out = (b['open'], 'stop')
                elif b['low'] <= stop:
                    out = (stop, 'stop')
        if out is None and t1 is not None:
            if d > e and b['open'] >= t1:
                out = (b['open'], 'target')
            elif b['high'] >= t1:
                out = (t1, 'target')
        if out is None and stop is not None and basis == 'close' and b['close'] < stop:
            out = (b['close'], 'stop')
        if out is None and d == x:
            out = (b['close'], 'time')
        if out:
            return out[0] * (1 - cost) / buy - 1, out[1]
    return None


def variants():
    for s in STOPS:
        for basis in (BASES if s != 'none' else ('-',)):
            for t in TARGETS:
                yield f'{s}|{basis}|{t}', s, basis, t


def gates(buy):
    out = ['all']
    if buy is not None:
        out.append('buy0' if buy == 0 else 'buy1+')
        if buy >= 2:
            out.append('buy2+')
    return out


def ticker_rows(data, signals, rules=RULES, gauge=True):
    """{strategy: {stage: {gate: {variant: [(ret, how), ...]}}}} for one ticker."""
    bars = data.bars
    g = None
    if gauge:
        from .gauge import Gauge
        g = Gauge(data)
    out = {}
    buf = rules['stop_buffer_atr']
    for sig in signals:
        ep = run_episode(data, sig, rules)
        if ep.outcome == 'incomplete' or ep.stage < 2 or ep.stop is None or ep.zone_low is None:
            continue
        atr = (ep.zone_low - ep.stop) / buf if buf else None
        if not atr or atr <= 0:
            continue
        bottom = ep.zone_low
        i, r3 = sig['index'], ep.reaction
        entries = {2: (i + 1, bars[i + 1]['open'] if i + 1 < len(bars) else None, i)}
        if r3 is not None:
            entries[3] = (r3 + 1, bars[r3 + 1]['open'] if r3 + 1 < len(bars) else None, r3)
        if ep.entry_session is not None:
            entries[4] = (ep.entry_index, ep.entry, ep.entry_index - 1)
        for stage, (e, price, day) in entries.items():
            buy = None
            if g is not None and day >= 0:
                buy = int(g.keys(day)[1][2:].split('-')[0])
            for name, s, basis, t in variants():
                stop = None if s == 'none' else bottom - float(s[1:]) * atr
                r = trade(bars, e, price, stop, ep.t1 if t == 't1' else None, basis)
                if r is None:
                    continue
                for gate in gates(buy):
                    (out.setdefault(ep.strategy, {}).setdefault(str(stage), {})
                        .setdefault(gate, {}).setdefault(name, []).append(r))
    return out


def merge(total, part):
    for s, stages in part.items():
        for st, gs in stages.items():
            for gate, vs in gs.items():
                for v, rows in vs.items():
                    total.setdefault(s, {}).setdefault(st, {}).setdefault(gate, {}).setdefault(v, []).extend(rows)


def summarize(rows):
    rets = sorted(r for r, _ in rows)
    n = len(rets)
    if not n:
        return None
    pick = lambda q: rets[min(n - 1, int(q * n))]
    return dict(n=n, win=sum(r > 0 for r in rets) / n, mean=sum(rets) / n, median=pick(0.5),
                p5=pick(0.05), worst=rets[0],
                stop=sum(h == 'stop' for _, h in rows) / n,
                target=sum(h == 'target' for _, h in rows) / n)


LABEL = {'z0.5': '구간 바닥 −0.5 ATR(지금)', 'z1.0': '−1.0 ATR', 'z1.5': '−1.5 ATR', 'z2.0': '−2.0 ATR',
         'none': '손절 없음', 'low': '장중', 'close': '종가', '-': '', 't1': '1차 목표 청산', 'hold': '목표 없이 20일'}


def markdown(result):
    pct = lambda x: f'{x * 100:+.2f}%'
    lines = [f"# 손절 규칙 비교 ({result['universe']}, {result['tickers']}종목, {result['start']}~{result['end']})", '',
             '기술 통계예요(겹치는 거래 포함, 이미 본 데이터). 후보 고르기용이고 확정은 앞으로의 기록으로 해요.', '']
    for s, stages in result['stats'].items():
        for st in ('3', '2', '4'):
            gs = stages.get(st)
            if not gs:
                continue
            lines += [f'## {s} · Stage {st}', '',
                      '| 조건 | 손절 | 기준 | 청산 | 건수 | 성공률 | 평균 | 중앙값 | 하위 5% | 최악 | 손절 비율 |',
                      '|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
            for gate in GATES:
                for name, row in gs.get(gate, {}).items():
                    s_, b_, t_ = name.split('|')
                    lines.append(f"| {gate} | {LABEL[s_]} | {LABEL[b_]} | {LABEL[t_]} | {row['n']} | "
                                 f"{row['win'] * 100:.1f}% | {pct(row['mean'])} | {pct(row['median'])} | "
                                 f"{pct(row['p5'])} | {pct(row['worst'])} | {row['stop'] * 100:.0f}% |")
            lines.append('')
    return '\n'.join(lines)


def _work(args):
    path, market, gauge = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 260:
            return None
        data = TickerData(Path(path).stem, bars, market)
        return dict(rows=ticker_rows(data, all_signals(data), gauge=gauge),
                    first=bars[0]['date'], last=bars[-1]['date'])
    except Exception as e:
        return dict(error=f'{Path(path).stem}: {e}')


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history')
    ap.add_argument('--market')
    ap.add_argument('--out', required=True)
    ap.add_argument('--universe', default='S&P 500')
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--no-gauge', action='store_true')
    a = ap.parse_args(argv)
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper() and p.stem != 'SPY')
    total, used, errors, first, last = {}, 0, [], None, None
    with ProcessPoolExecutor(a.workers) as pool:
        for part in pool.map(_work, [(str(p), market, not a.no_gauge) for p in files], chunksize=4):
            if part is None:
                continue
            if 'error' in part:
                errors.append(part['error'])
                continue
            merge(total, part['rows'])
            used += 1
            first = min(first or part['first'], part['first'])
            last = max(last or part['last'], part['last'])
    stats = {s: {st: {gate: {v: summarize(rows) for v, rows in vs.items()} for gate, vs in gs.items()}
                  for st, gs in stages.items()} for s, stages in total.items()}
    result = dict(version='stop-study-1', rules=RULES['version'], universe=a.universe, tickers=used,
                  start=first, end=last, errors=errors, stats=stats)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    out.with_suffix('.md').write_text(markdown(result))
    print(f'{used} tickers, {len(errors)} errors -> {out}')


if __name__ == '__main__':
    main()
