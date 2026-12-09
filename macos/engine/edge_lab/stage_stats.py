"""Per-stage outcome statistics for the stage-v2 rules (research display only).

For every strategy and every stage reached, the forward result from the moment the
stage was reached:

  stage 0  every session (baseline: next open, hold N sessions)
  stage 1  every buy candidate, next open after the signal
  stage 2  candidates that passed location + R:R, next open after the signal
  stage 3  candidates with a confirmed reaction bar, next open after that bar
  stage 4  entries, from the entry price
  stage 5  the managed trade (stop or 20 sessions); key 'rule' instead of N

Success = return after 10bps per side > 0. Overlapping trades are not removed, so
these are descriptive rates, not a validation (see edge_lab stage_study for that).

CLI: python -m edge_lab.stage_stats HISTORY_DIR --market SPY.json --out stats.json
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .stages import RULES, TickerData, run_episode

HORIZONS = (2, 10, 20)
STRATEGIES = ('Discount 50', 'Discount 200', 'Swing AVWAP', 'Harmonics')
VERSION = 'stage-v2-stats-1'


def _empty():
    return dict(n=0, wins=0, ret=0.0, gain=0.0, draw=0.0)


def _add(acc, ret, gain, draw):
    acc['n'] += 1
    acc['wins'] += ret > 0
    acc['ret'] += ret
    acc['gain'] += gain
    acc['draw'] += draw


def hold(bars, entry_index, entry_price, days, cost_bps=10):
    """Buy at entry_price on bar entry_index, sell close of bar entry_index + days."""
    e, x = entry_index, entry_index + days
    if entry_price is None or e < 0 or x >= len(bars) or not entry_price > 0:
        return None
    cost = cost_bps / 10000
    buy = entry_price * (1 + cost)
    window = bars[e:x + 1]
    return (bars[x]['close'] * (1 - cost) / buy - 1,
            max(b['high'] for b in window) / buy - 1,
            min(b['low'] for b in window) / buy - 1)


def ticker_stats(data, signals, start=200, rules=RULES):
    """Raw sums {strategy: {stage: {days|'rule': acc}}} for one ticker."""
    bars = data.bars
    out = {s: {str(k): {} for k in range(6)} for s in STRATEGIES}
    def put(strategy, stage, key, r):
        if r is None:
            return
        cell = out[strategy][str(stage)].setdefault(str(key), _empty())
        _add(cell, *r)
    for d in HORIZONS:
        for i in range(start, len(bars) - 1):
            r = hold(bars, i + 1, bars[i + 1]['open'], d)
            if r is None:
                break
            for s in STRATEGIES:
                put(s, 0, d, r)
    for sig in signals:
        ep = run_episode(data, sig, rules)
        if ep.outcome == 'incomplete':
            continue
        i = sig['index']
        nxt = bars[i + 1]['open'] if i + 1 < len(bars) else None
        for d in HORIZONS:
            put(ep.strategy, 1, d, hold(bars, i + 1, nxt, d))
            if ep.stage >= 2:
                put(ep.strategy, 2, d, hold(bars, i + 1, nxt, d))
            if ep.reaction is not None:
                r = ep.reaction
                put(ep.strategy, 3, d, hold(bars, r + 1, bars[r + 1]['open'] if r + 1 < len(bars) else None, d))
            if ep.entry_session is not None:
                put(ep.strategy, 4, d, hold(bars, ep.entry_index, ep.entry, d))
        if ep.ret is not None:
            last = data.index[ep.exit_session]
            window = bars[ep.entry_index:last + 1]
            buy = ep.entry * (1 + rules['cost_bps'] / 10000)
            put(ep.strategy, 5, 'rule', (ep.ret, max(b['high'] for b in window) / buy - 1,
                                         min(b['low'] for b in window) / buy - 1))
    return out


def merge(total, part):
    for s, stages in part.items():
        for k, cells in stages.items():
            for key, acc in cells.items():
                cell = total.setdefault(s, {}).setdefault(k, {}).setdefault(key, _empty())
                for f in acc:
                    cell[f] += acc[f]
    return total


def finish(total):
    """Sums -> {n, win, mean, gain, draw} (fractions)."""
    out = {}
    for s, stages in total.items():
        for k, cells in stages.items():
            for key, a in cells.items():
                n = a['n']
                out.setdefault(s, {}).setdefault(k, {})[key] = dict(
                    n=n, win=a['wins'] / n if n else None, mean=a['ret'] / n if n else None,
                    gain=a['gain'] / n if n else None, draw=a['draw'] / n if n else None)
    return out


def for_bars(bars, market=None, since=200):
    """Stats for one ticker's own history (used by the app). bars: list of dicts."""
    from .live import all_signals
    data = TickerData('LIVE', bars, market or {})
    return finish(ticker_stats(data, all_signals(data, since), since))


def _work(args):
    path, market = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 260:
            return None
        data = TickerData(Path(path).stem, bars, market)
        return ticker_stats(data, all_signals(data))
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
    a = ap.parse_args(argv)
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper())
    files = [p for p in files if p.stem not in ('SPY',)]
    total, used, errors, first, last = {}, 0, [], None, None
    with ProcessPoolExecutor(a.workers) as pool:
        for path, part in zip(files, pool.map(_work, [(str(p), market) for p in files], chunksize=4)):
            if part is None:
                continue
            if 'error' in part:
                errors.append(part['error'])
                continue
            merge(total, part)
            used += 1
            bars = json.loads(path.read_text())['bars']
            first = min(first or bars[0]['date'], bars[0]['date'])
            last = max(last or bars[-1]['date'], bars[-1]['date'])
    result = dict(version=VERSION, rules=RULES['version'], universe=a.universe, tickers=used,
                  start=first, end=last, horizons=list(HORIZONS), errors=errors, stats=finish(total))
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(f'{used} tickers, {len(errors)} errors -> {a.out}')


if __name__ == '__main__':
    main()
