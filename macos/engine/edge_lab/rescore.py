"""Re-score every strategy with the plan agreed on 2026-12-10 (research only; the app, the
stage-v2 statistics and the baseline engine files are untouched).

Strategies: Discount 50/200 (+ touch variants), Swing AVWAP, Harmonics and the four new
candidates (edge_lab.candidates). For each signal: the first reaction bar within 10
sessions (stages.is_reaction), the evidence zones at its close (edge_lab.levels), the plan
(edge_lab.plans), then every entry mode (open / limit1 / limit3) x exit (A / B / C).

Strategy-specific evidence
- Swing AVWAP: the AVWAP is one source (family avwap) and never the stop by itself; 75% of the
  way from Discount 50 to Premium as a target source (family range).
- Discount: the signal's zone top and bottom (family discount), the close before each gap down
  in the leg from the 60-session high (family gap), 50% / 70% of the way to Premium (range).
- Harmonics: X and the PRZ (family harmonic); plans.harmonic_plan (T1 38.2% AD, T2 61.8%).
- New candidates: their key prices (family anchor), required in the stop zone.
'current' = the app's stage-v2.1 plan entered the same way (open after the reaction bar):
stop zone bottom - 0.5 ATR intraday, T1 or 20 sessions. It is the comparison baseline.

Each trade is also compared with buying the same ticker on any day and holding as long
('excess'). S&P 500 is already-seen data; a rule chosen here needs S&P 600 once.

CLI: python -m edge_lab.rescore HISTORY_DIR --market SPY.json --out rescore.json
     [--workers 4] [--confirm 1|2] [--no-patterns] [--only STRATEGY ...] [--stop-window 0.5,2] [--no-filters]
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import plans
from .candidates import NAMES as NEW, new_signals, rs_percentiles
from .levels import Evidence, cluster
from .stages import TickerData, is_reaction, run_episode
from .stage_stats import plan_trade

ENTRIES = ('open', 'limit1', 'limit3')
EXITS = ('A', 'B', 'C')
REACTION = 10
# Per-strategy limits (2026-12-10, user-approved after edge_lab.diagnose on S&P 500; fitted on
# seen data, so S&P 600 has to confirm them). ret60 = 60-session return at the signal day,
# rsi = signal-day RSI(14), reaction_volume = reaction-bar volume / 20-day average.
FILTERS = {
    'POC 재지지': dict(ret60_min=0.07),
    '52주 신고가 첫 눌림': dict(rsi_max=65.0, rr_max=2.0),
    '실적 갭 AVWAP': dict(ret60_max=0.22),
    'Discount 200': dict(reaction_volume_max=1.5),
    # second round (2026-12-10, user-approved): same reaction-volume limit for the other
    # Discount rules, RSI 30-40 for the touch variants, volatile names for RS pullback / Swing.
    'Discount 50': dict(reaction_volume_max=1.5),
    'Discount 200 터치': dict(reaction_volume_max=1.5, rsi_min=30.0, rsi_max=40.0),
    'Discount 50 터치': dict(reaction_volume_max=1.5, rsi_min=30.0, rsi_max=40.0),
    '상대강도 눌림': dict(atr_pct_min=0.03),
    'Swing AVWAP': dict(atr_pct_min=0.03),
}


def blocked(data, sig, r, f):
    """Name of the first limit the signal fails, or None."""
    i, bars = sig['index'], data.bars
    ret60 = bars[i]['close'] / bars[i - 60]['close'] - 1 if i >= 60 else None
    if 'ret60_min' in f and (ret60 is None or ret60 < f['ret60_min']):
        return 'filter:ret60_min'
    if 'ret60_max' in f and (ret60 is None or ret60 > f['ret60_max']):
        return 'filter:ret60_max'
    rsi = data.rsi(i)
    if 'rsi_max' in f and (rsi is None or rsi > f['rsi_max']):
        return 'filter:rsi_max'
    if 'rsi_min' in f and (rsi is None or rsi < f['rsi_min']):
        return 'filter:rsi_min'
    if 'atr_pct_min' in f:
        atr = data.atr(r)
        if not atr or atr / bars[r]['close'] < f['atr_pct_min']:
            return 'filter:atr_pct_min'
    avg = data.vol_avg[r]
    if 'reaction_volume_max' in f and (not avg or bars[r]['volume'] >= f['reaction_volume_max'] * avg):
        return 'filter:reaction_volume_max'
    return None
PERIODS = (('17-19', '2017', '2019'), ('20-22', '2020', '2022'), ('23-26', '2023', '2026'))


class Context:
    def __init__(self, data):
        from discount_signals import evaluate
        self.data = data
        self.layers = [{l['period']: l for l in day['layers']} for day in evaluate(data.objs)]

    def toward_premium(self, d, period, share):
        l = self.layers[d].get(period) if d < len(self.layers) else None
        if not l or l.get('top') is None or l.get('premium_bottom') is None or not l['premium_bottom'] > l['top']:
            return None
        return l['top'] + share * (l['premium_bottom'] - l['top'])


def extras(ctx, sig, r):
    """(levels, required family) for the strategy of sig at reaction bar r."""
    s, bars = sig['strategy'], ctx.data.bars
    if s == 'Swing AVWAP':
        out = [('avwap', 'AVWAP', sig.get('vwap'))]
        p = ctx.toward_premium(r, 50, 0.75)
        if p:
            out.append(('range', '75% to premium', p))
        return out, None
    if s.startswith('Discount'):
        out = [('discount', 'zone top', sig.get('top')), ('discount', 'zone bottom', sig.get('bottom'))]
        i = sig['index']
        hi_k = max(range(max(0, i - 60), i + 1), key=lambda k: bars[k]['high'])
        out += [('gap', 'before gap down', bars[k - 1]['close']) for k in range(hi_k + 1, r + 1)
                if bars[k]['open'] < bars[k - 1]['low']]
        period = int(s.split()[1])
        for share in (0.5, 0.7):
            p = ctx.toward_premium(r, period, share)
            if p:
                out.append(('range', f'{int(share * 100)}% to premium', p))
        return out, None
    if s == 'Harmonics':
        out = [('harmonic', 'PRZ low', sig.get('prz_low')), ('harmonic', 'PRZ high', sig.get('prz_high'))]
        if sig.get('xad'):
            out.append(('harmonic', 'X', sig['xad'][0]))
        return out, None
    if s in NEW:
        return [('anchor', n, p) for n, p in sig['anchors']], 'anchor'
    return [], None


def reaction(data, sig):
    i = sig['index']
    rsi0 = data.rsi(i)
    for d in range(i + 1, min(len(data.bars) - 1, i + REACTION + 1)):
        if is_reaction(data, sig, None, d, rsi0):
            return d
    return None


def bench_curve(bars, since=200, horizon=plans.MAX_HOLD):
    """Mean return of buying any session's open and selling the close h sessions later."""
    o = np.array([b['open'] for b in bars[since:]], dtype=float)
    c = np.array([b['close'] for b in bars[since:]], dtype=float)
    k = (1 - plans.COST) / (1 + plans.COST)
    out = []
    for h in range(horizon + 1):
        if len(o) <= h:
            out.append(None)
            continue
        out.append(float(np.mean(c[h:] * k / o[:len(o) - h] - 1)))
    return out


def ticker_rows(data, signals, confirm=1, patterns=True, window=(plans.STOP_MIN, plans.STOP_MAX), filters=None):
    ctx = Context(data)
    ev = Evidence(data, patterns=patterns)
    bars = data.bars
    bench = bench_curve(bars)
    rows, skips, seen = {}, {}, set()

    def put(s, key, item):
        rows.setdefault(s, {}).setdefault(key, []).append(item)

    for sig in signals:
        s = sig['strategy']
        r = reaction(data, sig)
        if r is None or r + 1 + plans.MAX_HOLD >= len(bars):
            skips.setdefault(s, {}).setdefault('no_reaction' if r is None else 'incomplete', 0)
            skips[s]['no_reaction' if r is None else 'incomplete'] += 1
            continue
        if (s, r) in seen:
            continue
        seen.add((s, r))
        year = bars[r + 1]['date'][:4]
        if s not in NEW:
            ep = run_episode(data, sig)
            if ep.reaction is not None and ep.stop is not None and ep.t1 is not None:
                e = ep.reaction + 1
                res = plan_trade(bars, e, bars[e]['open'], ep.stop, ep.t1) if e < len(bars) else None
                if res is not None:
                    put(s, 'current', dict(ret=res[0], first=res[3], held=None, year=year, capped=False, filled=True))
        f = (filters or {}).get(s, {})
        why = blocked(data, sig, r, f) if f else None
        if why:
            skips.setdefault(s, {}).setdefault(why, 0)
            skips[s][why] += 1
            continue
        atr = data.atr(r)
        if not atr:
            continue
        extra, require = extras(ctx, sig, r)
        zl = cluster(ev.levels(r, atr, [x for x in extra if x[2]]), atr)
        ref = bars[r]['close']
        if s == 'Harmonics':
            if not sig.get('xad'):
                continue
            plan, why = plans.harmonic_plan(zl, ref, atr, *sig['xad'], window=window)
        else:
            plan, why = plans.make_plan(zl, ref, atr, require, window, f.get('rr_max'))
        if plan is None:
            skips.setdefault(s, {}).setdefault(why, 0)
            skips[s][why] += 1
            continue
        skips.setdefault(s, {}).setdefault('planned', 0)
        skips[s]['planned'] += 1
        for mode in ENTRIES:
            got, why = plans.enter(bars, r, plan, mode)
            for x in EXITS:
                key = f'{mode}·{x}'
                if got is None:
                    put(s, key, dict(ret=0.0, filled=False, why=why, year=year))
                    continue
                e, price = got
                res = plans.simulate(bars, e, price, plan, x, confirm=confirm)
                if res is None:
                    continue
                res.update(filled=True, year=year, stop_atr=(price - plan['stop']) / atr,
                           target_atr=(plan['t1'] - price) / atr)
                b = bench[res['held']] if res['held'] < len(bench) else None
                res['excess'] = None if b is None else res['ret'] - b
                put(s, key, res)
    return rows, skips


def summarize(items):
    filled = [x for x in items if x['filled']]
    if not items or not filled:
        return None
    rets = sorted(x['ret'] for x in filled)
    n = len(rets)
    held = [x['held'] for x in filled if x.get('held') is not None]
    exc = [x['excess'] for x in filled if x.get('excess') is not None]
    by = {}
    for label, a, b in PERIODS:
        xs = [x['ret'] for x in filled if a <= x['year'] <= b]
        by[label] = (sum(xs) / len(xs), len(xs)) if xs else None
    return dict(signals=len(items), n=n, fill=n / len(items), win=sum(x > 0 for x in rets) / n,
                mean=sum(rets) / n, median=rets[n // 2], p5=rets[int(0.05 * n)],
                stop_first=sum(x['first'] in ('stop', 'raised_stop') for x in filled) / n,
                per_signal=sum(x['ret'] for x in items) / len(items),
                hold=sum(held) / len(held) if held else None,
                excess=sum(exc) / len(exc) if exc else None,
                capped=sum(bool(x.get('capped')) for x in filled) / n, by_period=by)


STOP_BUCKETS = ((0, 0.5), (0.5, 1.0), (1.0, 1.5), (1.5, 2.0), (2.0, 3.0), (3.0, 99))
BY_STOP_ROWS = ('open·A', 'limit1·A')


def by_stop(items):
    """Filled trades by stop distance from the fill (ATR): n, stop-first share, mean, win."""
    out = {}
    for lo, hi in STOP_BUCKETS:
        xs = [x for x in items if x['filled'] and x.get('stop_atr') is not None and lo <= x['stop_atr'] < hi]
        if xs:
            out[f'{lo:g}-{hi:g}' if hi < 99 else f'{lo:g}+'] = dict(
                n=len(xs), stop_first=sum(x['first'] in ('stop', 'raised_stop') for x in xs) / len(xs),
                mean=sum(x['ret'] for x in xs) / len(xs), win=sum(x['ret'] > 0 for x in xs) / len(xs),
                target_atr=sum(x['target_atr'] for x in xs) / len(xs))
    return out


def markdown(result):
    pct = lambda x: '—' if x is None else f'{x * 100:+.2f}%'
    share = lambda x: '—' if x is None else f'{x * 100:.0f}%'
    lines = [f"# 새 계획 규칙으로 다시 계산 ({result['tickers']}종목, {result['start']}~{result['end']})", '',
             f"전략별 제한 {'적용' if result.get('filters') else '없음'}, 손절 확인 {result['confirm']}일, 손절 거리 {result.get('stop_window')} ATR, 차트 패턴 {'포함' if result['patterns'] else '제외'}. "
             '진입 open=장개시 시장가, limit1·limit3=최고 진입가 지정가 1·3일. 청산 A=1차 목표 전부, '
             'B=뚫으면 보유, C=절반+보유. current=지금 앱 방식(참고). 이미 본 데이터의 기술 통계.', '']
    for s, exits in result['stats'].items():
        sk = result['skips'].get(s, {})
        lines += [f'## {s}', '', '계획 단계: ' + ', '.join(f'{k} {v}' for k, v in sorted(sk.items())), '',
                  '| 방식 | 신호 | 체결 | 승률 | 평균 | 중앙값 | 하위 5% | 손절 먼저 | 신호당 | 보유일 | 무작위 대비 | 60일 상한 | 17-19 | 20-22 | 23-26 |',
                  '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
        for name in ['current'] + [f'{m}·{x}' for m in ENTRIES for x in EXITS]:
            r = exits.get(name)
            if not r:
                continue
            per = ' | '.join(pct(r['by_period'][p][0]) if r['by_period'][p] else '—' for p, _, _ in PERIODS)
            hold = f"{r['hold']:.1f}" if r['hold'] is not None else '—'
            lines.append(f"| {name} | {r['signals']} | {share(r['fill'])} | {share(r['win'])} | {pct(r['mean'])} | "
                         f"{pct(r['median'])} | {pct(r['p5'])} | {share(r['stop_first'])} | {pct(r['per_signal'])} | "
                         f"{hold} | {pct(r['excess'])} | {share(r['capped'])} | {per} |")
        lines.append('')
        for name in BY_STOP_ROWS:
            b = result.get('by_stop', {}).get(s, {}).get(name)
            if not b:
                continue
            lines += [f'손절 거리별 ({name}, 체결가에서 손절까지 ATR)', '',
                      '| 손절 거리 | 거래 | 손절 먼저 | 승률 | 평균 | 목표까지 평균 ATR |', '|---|---:|---:|---:|---:|---:|']
            for k, r in b.items():
                lines.append(f"| {k} | {r['n']} | {share(r['stop_first'])} | {share(r['win'])} | {pct(r['mean'])} | {r['target_atr']:.2f} |")
            lines.append('')
    return '\n'.join(lines)


def _work(args):
    path, market, rs, confirm, patterns, only, window, filters = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 300:
            return None
        data = TickerData(Path(path).stem, bars, market)
        sigs = all_signals(data) + new_signals(data, rs)
        if only:
            sigs = [x for x in sigs if x['strategy'] in only]
        rows, skips = ticker_rows(data, sigs, confirm, patterns, window, filters)
        return dict(rows=rows, skips=skips, first=bars[0]['date'], last=bars[-1]['date'])
    except Exception as e:
        return dict(error=f'{Path(path).stem}: {type(e).__name__}: {e}')


def main(argv=None):
    from .live import market_regime_from
    ap = argparse.ArgumentParser()
    ap.add_argument('history')
    ap.add_argument('--market')
    ap.add_argument('--out', required=True)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--tickers', help='only these tickers (file: one per line or a Symbol CSV); '
                    'the RS percentile still ranks against every history file')
    ap.add_argument('--confirm', type=int, default=1)
    ap.add_argument('--no-patterns', action='store_true')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--no-filters', action='store_true', help='ignore the per-strategy limits (FILTERS)')
    ap.add_argument('--stop-window', default=f'{plans.STOP_MIN},{plans.STOP_MAX}',
                    help='stop distance range in ATR, e.g. 0,3 for the first run')
    a = ap.parse_args(argv)
    window = tuple(float(x) for x in a.stop_window.split(','))
    market = market_regime_from(a.market) if a.market else {}
    files = all_files = sorted(p for p in Path(a.history).glob('*.json') if p.stem.isupper() and p.stem != 'SPY')
    if a.tickers:
        from .universe import read_tickers
        keep = set(read_tickers(a.tickers))
        files = [p for p in files if p.stem in keep]
        print(f'{len(files)} of {len(keep)} listed tickers have history')
    closes = {}
    for p in all_files:
        try:
            closes[p.stem] = [(b['date'], b['close']) for b in json.loads(p.read_text())['bars']]
        except Exception:
            pass
    rs = rs_percentiles(closes)
    del closes
    total, skips, used, errors, first, last = {}, {}, 0, [], None, None
    jobs = [(str(p), market, rs.get(p.stem, {}), a.confirm, not a.no_patterns, a.only, window,
             None if a.no_filters else FILTERS) for p in files]
    with ProcessPoolExecutor(a.workers) as pool:
        for part in pool.map(_work, jobs, chunksize=2):
            if part is None:
                continue
            if 'error' in part:
                errors.append(part['error'])
                continue
            for s, exits in part['rows'].items():
                for name, items in exits.items():
                    total.setdefault(s, {}).setdefault(name, []).extend(items)
            for s, d in part['skips'].items():
                for k, v in d.items():
                    skips.setdefault(s, {}).setdefault(k, 0)
                    skips[s][k] += v
            used += 1
            first = min(first or part['first'], part['first'])
            last = max(last or part['last'], part['last'])
    stats = {s: {name: summarize(items) for name, items in exits.items()} for s, exits in sorted(total.items())}
    by = {s: {name: by_stop(exits[name]) for name in BY_STOP_ROWS if name in exits} for s, exits in total.items()}
    result = dict(version='rescore-4', by_stop=by, stop_window=window, filters=None if a.no_filters else FILTERS, tickers=used, start=first, end=last, confirm=a.confirm,
                  patterns=not a.no_patterns, errors=errors, skips=skips, stats=stats)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    out.with_suffix('.md').write_text(markdown(result))
    print(f'{used} tickers, {len(errors)} errors -> {out}')


if __name__ == '__main__':
    main()
