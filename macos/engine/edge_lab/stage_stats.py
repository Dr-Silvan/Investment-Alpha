"""Per-stage outcome statistics for the stage-v2 rules (research display only).

For every strategy and every stage reached, the forward result from the moment the
stage was reached:

  stage 0  every session (baseline: next open, hold N sessions)
  stage 1  every buy candidate, next open after the signal
  stage 2  candidates that passed location + R:R, next open after the signal
  stage 3  candidates with a confirmed reaction bar, next open after that bar
  stage 4  entries, from the entry price
  stage 5  the managed trade (stage-v3: close stop / T1 / 60 sessions); key 'rule' instead of N

Every episode result (stages 1-5) is also split by the signal-day RSI(14) bucket
(edge_lab.live.rsi_bucket): by_rsi[strategy][stage][days|'plan'|'rule'][bucket].

Stages 1-4 also get key 'plan' (Stage 1: the signal-close plan or the reference plan, edge_lab.planning.zone_map): the same entry traded with the episode's own plan
(stage-v3: edge_lab.planning, a close below the stop sells at the next open, T1 limit,
60-session cap; stage-v2: stop / T1 / 20 sessions). Those cells add hit_t1 / hit_stop shares.

Repeated candidates of a strategy within 10 sessions are one dip, traded by its first episode to pass
Stage 3 (dip_episodes()).
Success = return after 10bps per side > 0. Overlapping trades are not removed, so
these are descriptive rates, not a validation (see edge_lab stage_study for that).

With gauge=True the same results are also split by the analysis gauge on the decision
day (edge_lab.gauge): by_gauge[strategy][stage][days][key], key = 'x:<votes>' (same nine
votes), 'c:<buy>-<sell>' or 'r:<sell-share bucket>'. Stage 0 is stored once under '*'.
Decision day: signal day (stages 0-2), reaction bar (3), the day before entry (4, 5).

CLI: python -m edge_lab.stage_stats HISTORY_DIR --market SPY.json --out stats.json [--gauge]
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .stages import RULES, TickerData, run_episode

HORIZONS = (2, 10, 20)
STRATEGIES = ('Discount 50', 'Discount 200', 'Discount 50 터치', 'Discount 200 터치', 'Swing AVWAP', 'Harmonics')
VERSION = 'stage-v3.1-stats-5'
PLAN_DAYS = 20
MIN_EXACT = 10  # exact gauge keys with fewer cases are dropped from the bundled file


def _empty():
    return dict(n=0, wins=0, ret=0.0, gain=0.0, draw=0.0, tgt=0, stp=0)


def _add(acc, ret, gain, draw, how=None):
    acc['n'] += 1
    acc['tgt'] += how == 'target'
    acc['stp'] += how == 'stop'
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


def plan_trade(bars, entry_index, entry_price, stop, t1, days=PLAN_DAYS, cost_bps=10):
    """Enter at entry_price on bar entry_index; exit at the stop, T1 or the close of bar
    entry_index + days, whichever comes first. Returns (ret, gain, draw, how) or None."""
    e, x = entry_index, entry_index + days
    if (entry_price is None or stop is None or t1 is None or e < 0 or x >= len(bars)
            or not stop < entry_price < t1):
        return None
    cost = cost_bps / 10000
    buy = entry_price * (1 + cost)
    hi, lo = entry_price, entry_price
    for d in range(e, x + 1):
        b = bars[d]
        hi, lo = max(hi, b['high']), min(lo, b['low'])
        if d > e and b['open'] <= stop:
            price, how = b['open'], 'stop'
        elif b['low'] <= stop:
            price, how = stop, 'stop'
        elif d > e and b['open'] >= t1:
            price, how = b['open'], 'target'
        elif b['high'] >= t1:
            price, how = t1, 'target'
        elif d == x:
            price, how = b['close'], 'time'
        else:
            continue
        return price * (1 - cost) / buy - 1, hi / buy - 1, lo / buy - 1, how
    return None


def _trade(bars, e, price, ep, which, rules):
    """The plan trade: stage-v3 uses the episode's own evidence plan (exit A, 60 sessions),
    stage-v2 the stop / T1 / 20-session rule."""
    if rules.get('plan') == 'v3':
        from .planning import plan_trade as v3_trade
        p = getattr(ep, which, None)
        return v3_trade(bars, e, price, p) if p is not None else None
    return plan_trade(bars, e, price, ep.stop, ep.t1)


EPISODE_GAP = 10  # sessions; the reaction window


def dips(signals, gap=EPISODE_GAP):
    """Group a strategy's candidates into dips: a candidate within `gap` sessions of the previous one
    belongs to the same dip (Discount rules repeat the candidate every day inside the zone)."""
    last, groups = {}, {}
    out = []
    for sig in sorted(signals, key=lambda x: x['index']):
        s = sig['strategy']
        if s in last and sig['index'] - last[s] <= gap:
            groups[s].append(sig)
        else:
            groups[s] = [sig]
            out.append(groups[s])
        last[s] = sig['index']
    return out


def episodes(signals, gap=EPISODE_GAP):
    """First candidate of each dip (kept for callers that only need one signal per dip)."""
    return [g[0] for g in dips(signals, gap)]


def dip_episodes(data, signals, rules=RULES):
    """One (signal, episode) per dip, as the live system would trade it: every candidate is followed,
    and the first episode to pass Stage 3 (earliest reaction bar) is the dip's trade; a dip with none
    counts by its first candidate. Uses only what was known at each step."""
    for group in dips(signals):
        eps = [(sig, run_episode(data, sig, rules)) for sig in group]
        passed = [x for x in eps if x[1].stage >= 3 and x[1].reaction is not None]
        yield min(passed, key=lambda x: (x[1].reaction, x[0]['index'])) if passed else eps[0]


def ticker_stats(data, signals, start=200, rules=RULES, gauge=False):
    """Raw sums {strategy: {stage: {days|'rule': acc}}} for one ticker (+ '_gauge' split).

    gauge: False, 'events' (split stages 1-5 only) or 'full' (also the stage 0 baseline).
    """
    bars = data.bars
    out = {s: {str(k): {} for k in range(6)} for s in STRATEGIES}
    g, split = None, {}
    if gauge:
        from .gauge import Gauge
        g = Gauge(data)
        memo = {}
        def keys(i):
            if i not in memo:
                memo[i] = g.keys(i)
            return memo[i]
    rsi_split, bucket = {}, None
    def put(strategy, stage, key, r, day=None, all_strategies=False):
        if r is None:
            return
        if not all_strategies:
            _add(out[strategy][str(stage)].setdefault(str(key), _empty()), *r)
            if bucket is not None and stage > 0:
                cell = rsi_split.setdefault(strategy, {}).setdefault(str(stage), {}).setdefault(str(key), {})
                _add(cell.setdefault(bucket, _empty()), *r)
        if g is not None and day is not None and day >= 0:
            cells = split.setdefault('*' if all_strategies else strategy, {}).setdefault(str(stage), {}).setdefault(str(key), {})
            for k in keys(day):
                _add(cells.setdefault(k, _empty()), *r)
    for d in HORIZONS:
        for i in range(start, len(bars) - 1):
            r = hold(bars, i + 1, bars[i + 1]['open'], d)
            if r is None:
                break
            for s in STRATEGIES:
                put(s, 0, d, r)
            if gauge == 'full':  # every-day baseline split: costly, universe runs only
                put(None, 0, d, r, i, all_strategies=True)
    for sig, ep in dip_episodes(data, signals, rules):
        if ep.outcome == 'incomplete':
            continue
        i = sig['index']
        from .live import rsi_bucket
        bucket = rsi_bucket(sig.get('rsi'))
        nxt = bars[i + 1]['open'] if i + 1 < len(bars) else None
        r3 = ep.reaction
        o3 = bars[r3 + 1]['open'] if r3 is not None and r3 + 1 < len(bars) else None
        if rules.get('plan') == 'v3':  # Stage 1: the plan at the signal close, or the reference plan
            from .planning import plan_trade as v3_trade, zone_map
            p1 = getattr(ep, '_p2', None) or zone_map(data, sig, i)
            put(ep.strategy, 1, 'plan', v3_trade(bars, i + 1, nxt, p1) if p1 and nxt else None, i)
        if ep.stage >= 2:
            put(ep.strategy, 2, 'plan', _trade(bars, i + 1, nxt, ep, '_p2', rules), i)
        if r3 is not None and ep.stage >= 3:
            put(ep.strategy, 3, 'plan', _trade(bars, r3 + 1, o3, ep, '_p3', rules), r3)
        if ep.entry_session is not None:
            put(ep.strategy, 4, 'plan', _trade(bars, ep.entry_index, ep.entry, ep, '_p3', rules), ep.entry_index - 1)
        for d in HORIZONS:
            put(ep.strategy, 1, d, hold(bars, i + 1, nxt, d), i)
            if ep.stage >= 2:
                put(ep.strategy, 2, d, hold(bars, i + 1, nxt, d), i)
            if ep.reaction is not None and ep.stage >= 3:
                r = ep.reaction
                put(ep.strategy, 3, d, hold(bars, r + 1, bars[r + 1]['open'] if r + 1 < len(bars) else None, d), r)
            if ep.entry_session is not None:
                put(ep.strategy, 4, d, hold(bars, ep.entry_index, ep.entry, d), ep.entry_index - 1)
        if ep.ret is not None:
            last = data.index[ep.exit_session]
            window = bars[ep.entry_index:last + 1]
            buy = ep.entry * (1 + rules['cost_bps'] / 10000)
            put(ep.strategy, 5, 'rule', (ep.ret, max(b['high'] for b in window) / buy - 1,
                                         min(b['low'] for b in window) / buy - 1), ep.entry_index - 1)
    if g is not None:
        out['_gauge'] = split
    out['_rsi'] = rsi_split
    return out


def ticker_cases(data, signals, rules=RULES, limit=25, before=5, after=25):
    """This ticker's past episodes, newest first (at most `limit` per strategy), for the app's case list.

    Each case: strategy, signal date, stage reached, outcome, plan levels, the plan
    trade from the furthest entry reached (4: actual entry, 3: after the reaction bar,
    2: after the signal) and a short close path (dates/closes) for a mini chart."""
    bars, out = data.bars, []
    for sig, ep in dip_episodes(data, signals, rules):
        if ep.outcome == 'incomplete':
            continue
        i = sig['index']
        if ep.entry_session is not None:
            at, e, price = 4, ep.entry_index, ep.entry
        elif ep.reaction is not None and ep.stage >= 3 and ep.reaction + 1 < len(bars):
            at, e, price = 3, ep.reaction + 1, bars[ep.reaction + 1]['open']
        elif ep.stage >= 2 and i + 1 < len(bars):
            at, e, price = 2, i + 1, bars[i + 1]['open']
        else:
            at, e, price = None, None, None
        trade = _trade(bars, e, price, ep, '_p2' if at == 2 else '_p3', rules) if at else None
        plain = hold(bars, i + 1, bars[i + 1]['open'], PLAN_DAYS) if i + 1 < len(bars) else None
        lo, hi = max(0, i - before), min(len(bars), i + after + 1)
        r = lambda x: None if x is None else round(x, 4)
        out.append(dict(strategy=ep.strategy, session=data.dates[i], stage=ep.stage, outcome=ep.outcome,
                        rsi=None if sig.get('rsi') is None else round(sig['rsi'], 1),
                        stop=r(ep.stop), t1=r(ep.t1), entry_stage=at,
                        entry_session=data.dates[e] if at else None, entry=r(price) if at else None,
                        plan=dict(ret=r(trade[0]), how=trade[3]) if trade else None,
                        hold20=r(plain[0]) if plain else None,
                        path=dict(start=data.dates[lo], signal=i - lo, entry=(e - lo) if at else None,
                                  close=[r(b['close']) for b in bars[lo:hi]])))
    out.sort(key=lambda c: c['session'], reverse=True)
    kept, seen = [], {}
    for c in out:  # newest `limit` per strategy
        seen[c['strategy']] = seen.get(c['strategy'], 0) + 1
        if seen[c['strategy']] <= limit:
            kept.append(c)
    return kept


def merge(total, part):
    part = dict(part)
    for split in ('_gauge', '_rsi'):
        if split not in part:
            continue
        g = part.pop(split)
        dst = total.setdefault(split, {})
        for s, stages in g.items():
            for k, horizons in stages.items():
                for h, cells in horizons.items():
                    for key, acc in cells.items():
                        cell = dst.setdefault(s, {}).setdefault(k, {}).setdefault(h, {}).setdefault(key, _empty())
                        for f in acc:
                            cell[f] += acc[f]
    for s, stages in part.items():
        for k, cells in stages.items():
            for key, acc in cells.items():
                cell = total.setdefault(s, {}).setdefault(k, {}).setdefault(key, _empty())
                for f in acc:
                    cell[f] += acc[f]
    return total


def _cell(a, plan=False):
    n = a['n']
    r = lambda x: round(x, 5)
    out = dict(n=n, win=r(a['wins'] / n) if n else None, mean=r(a['ret'] / n) if n else None,
               gain=r(a['gain'] / n) if n else None, draw=r(a['draw'] / n) if n else None)
    if plan:
        out.update(hit_t1=r(a['tgt'] / n) if n else None, hit_stop=r(a['stp'] / n) if n else None)
    return out


def finish(total):
    """Sums -> {n, win, mean, gain, draw} (fractions). The gauge split is left out (finish_gauge)."""
    out = {}
    for s, stages in total.items():
        if s.startswith('_'):
            continue
        for k, cells in stages.items():
            for key, a in cells.items():
                out.setdefault(s, {}).setdefault(k, {})[key] = _cell(a, key == 'plan')
    return out


def finish_gauge(total, min_exact=0, split='_gauge'):
    """by_gauge[strategy][stage][days][key] -> cell; exact keys below min_exact are dropped.
    split='_rsi' finishes the RSI split the same way."""
    out = {}
    for s, stages in (total.get(split) or {}).items():
        for k, horizons in stages.items():
            for h, cells in horizons.items():
                kept = {key: _cell(a, h == 'plan') for key, a in cells.items()
                        if not (key.startswith('x:') and a['n'] < min_exact)}
                out.setdefault(s, {}).setdefault(k, {})[h] = kept
    return out


def for_bars(bars, market=None, since=200, gauge=False):
    """Stats for one ticker's own history (used by the app). bars: list of dicts."""
    from .live import all_signals
    data = TickerData('LIVE', bars, market or {})
    total = ticker_stats(data, all_signals(data, since), since, gauge='events' if gauge else False)
    return (finish(total), finish_gauge(total)) if gauge else finish(total)


def _work(args):
    path, market, gauge = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 260:
            return None
        data = TickerData(Path(path).stem, bars, market)
        return ticker_stats(data, all_signals(data), gauge='full' if gauge else False)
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
    ap.add_argument('--gauge', action='store_true', help='also split results by the analysis gauge')
    a = ap.parse_args(argv)
    market = market_regime_from(a.market) if a.market else {}
    files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper())
    files = [p for p in files if p.stem not in ('SPY',)]
    total, used, errors, first, last = {}, 0, [], None, None
    with ProcessPoolExecutor(a.workers) as pool:
        for path, part in zip(files, pool.map(_work, [(str(p), market, a.gauge) for p in files], chunksize=4)):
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
    result['by_rsi'] = finish_gauge(total, split='_rsi')
    if a.gauge:
        result['by_gauge'] = finish_gauge(total, MIN_EXACT)
        result['min_exact'] = MIN_EXACT
    Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(f'{used} tickers, {len(errors)} errors -> {a.out}')


if __name__ == '__main__':
    main()
