"""Why do candidates lose? (research, 2026-12-10). Nothing here changes a rule.

For each signal of the chosen strategies:
1. raw edge: buy the open after the signal day (and, separately, after the reaction bar) and
   hold 5 / 10 / 20 sessions, minus the same ticker's any-day return over that length.
   This separates "the signal itself has no edge" from "the plan loses an edge that exists".
2. planned trades (limit1 entry, exit A, the current stop window) split by context at the
   reaction bar: market regime (SPY), stock EMA trend, signal-day RSI, reaction-bar volume,
   distance above EMA50 in ATR, next-open gap, plan strength and reward/risk.

CLI: python -m edge_lab.diagnose HISTORY_DIR --market SPY.json --out diag.json [--only ...]
"""
import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import plans
from .candidates import NAMES as NEW, new_signals, rs_percentiles
from .levels import Evidence, cluster
from .live import rsi_bucket
from .rescore import FILTERS, Context, bench_curve, blocked, extras, reaction
from .stages import TickerData

HORIZONS = (5, 10, 20)
DEFAULT = NEW + ('Discount 200',)
# --filters applies rescore.FILTERS before splitting, to look for limits on top of them.


def bucket(x, edges, labels):
    if x is None:
        return 'n/a'
    for e, l in zip(edges, labels):
        if x < e:
            return l
    return labels[-1]


def forward(bars, e, h, bench):
    if e + h >= len(bars) or bench[h] is None:
        return None
    k = (1 - plans.COST) / (1 + plans.COST)
    return bars[e + h]['close'] * k / bars[e]['open'] - 1 - bench[h]


def ticker_diag(data, signals, filters=None):
    ctx, ev, bars = Context(data), Evidence(data), data.bars
    bench = bench_curve(bars)
    out = {}
    for sig in signals:
        s, i = sig['strategy'], sig['index']
        acc = out.setdefault(s, dict(raw=[], trades=[]))
        r = reaction(data, sig)
        raw = dict(signal={h: forward(bars, i + 1, h, bench) for h in HORIZONS},
                   reaction={h: forward(bars, r + 1, h, bench) for h in HORIZONS} if r else None)
        acc['raw'].append(raw)
        if r is None or r + 1 + plans.MAX_HOLD >= len(bars):
            continue
        f = (filters or {}).get(s, {})
        if f and blocked(data, sig, r, f):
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
            plan, _ = plans.harmonic_plan(zl, ref, atr, *sig['xad'])
        else:
            plan, _ = plans.make_plan(zl, ref, atr, require, rr_max=f.get('rr_max'))
        if plan is None:
            continue
        got, _ = plans.enter(bars, r, plan, 'limit1')
        if got is None:
            continue
        res = plans.simulate(bars, got[0], got[1], plan, 'A')
        if res is None:
            continue
        e50, avg = data.s['EMA50'][r], data.vol_avg[r]
        tags = dict(
            regime=data.market.get(data.dates[r], 'n/a'),
            trend=data.trend(r),
            rsi=rsi_bucket(data.rsi(i)) or 'n/a',
            volume=bucket(bars[r]['volume'] / avg if avg else None, (1.5, 2.5), ('<1.5x', '1.5-2.5x', '2.5x+')),
            above_ema50=bucket((ref - e50) / atr if e50 else None, (0, 2, 4), ('<0', '0-2', '2-4', '4+ ATR')),
            gap=bucket(bars[r + 1]['open'] / ref - 1, (-0.005, 0.005), ('down', 'flat', 'up')),
            strength=str(min(plan['strength'], 4)) + ('+' if plan['strength'] >= 4 else ''),
            rr=bucket(plan['rr'], (2, 3), ('1.5-2', '2-3', '3+')),
            ret60=bucket(bars[i]['close'] / bars[i - 60]['close'] - 1 if i >= 60 else None,
                         (0, 0.07, 0.22), ('<0%', '0-7%', '7-22%', '22%+')),
            atr_pct=bucket(atr / ref, (0.02, 0.03), ('<2%', '2-3%', '3%+')),
            wait=bucket(r - i, (3, 6), ('1-2 days', '3-5 days', '6+ days')),
        )
        b = bench[res['held']] if res['held'] < len(bench) else None
        acc['trades'].append(dict(ret=res['ret'], excess=None if b is None else res['ret'] - b,
                                  stop=res['first'] == 'stop', tags=tags))
    return out


def mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs), len(xs)) if xs else (None, 0)


def summarize(acc):
    raw = {}
    for kind in ('signal', 'reaction'):
        rows = [x[kind] for x in acc['raw'] if x[kind]]
        raw[kind] = {h: mean([r[h] for r in rows]) for h in HORIZONS}
    tags = {}
    for t in acc['trades']:
        for k, v in t['tags'].items():
            tags.setdefault(k, {}).setdefault(v, []).append(t)
    split = {k: {v: dict(n=len(ts), mean=mean([t['ret'] for t in ts])[0],
                         excess=mean([t['excess'] for t in ts])[0],
                         stop=sum(t['stop'] for t in ts) / len(ts))
                 for v, ts in sorted(d.items())} for k, d in tags.items()}
    return dict(raw=raw, trades=len(acc['trades']), split=split)


def markdown(result):
    pct = lambda x: '—' if x is None else f'{x * 100:+.2f}%'
    lines = [f"# 후보 진단 ({result['tickers']}종목)", '',
             '무작위 대비 = 같은 종목을 아무 날이나 사서 같은 기간 보유한 것과의 차이.', '']
    for s, r in result['stats'].items():
        lines += [f'## {s}', '', '신호 자체의 우위(계획 없이 보유)', '',
                  '| 매수 시점 | 5일 | 10일 | 20일 |', '|---|---:|---:|---:|']
        for kind, name in (('signal', '신호 다음 날 시가'), ('reaction', '반응 봉 다음 날 시가')):
            cells = ' | '.join(f"{pct(r['raw'][kind][h][0])} (n={r['raw'][kind][h][1]})" for h in HORIZONS)
            lines.append(f'| {name} | {cells} |')
        lines += ['', f"계획 거래(지정가 1일, 1차 목표 전부) {r['trades']}건을 상황별로 나눔", '',
                  '| 기준 | 값 | 거래 | 평균 | 무작위 대비 | 손절 먼저 |', '|---|---|---:|---:|---:|---:|']
        for k, d in r['split'].items():
            for v, c in d.items():
                lines.append(f"| {k} | {v} | {c['n']} | {pct(c['mean'])} | {pct(c['excess'])} | {c['stop'] * 100:.0f}% |")
        lines.append('')
    return '\n'.join(lines)


def _work(args):
    path, market, rs, only, filters = args
    from .live import all_signals
    try:
        bars = json.loads(Path(path).read_text())['bars']
        if len(bars) < 300:
            return None
        data = TickerData(Path(path).stem, bars, market)
        sigs = [x for x in all_signals(data) + new_signals(data, rs) if x['strategy'] in only]
        return dict(acc=ticker_diag(data, sigs, filters))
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
    ap.add_argument('--only', nargs='*', default=list(DEFAULT))
    ap.add_argument('--filters', action='store_true')
    a = ap.parse_args(argv)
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
    total, used, errors = {}, 0, []
    with ProcessPoolExecutor(a.workers) as pool:
        for part in pool.map(_work, [(str(p), market, rs.get(p.stem, {}), set(a.only),
                                     FILTERS if a.filters else None) for p in files], chunksize=2):
            if part is None:
                continue
            if 'error' in part:
                errors.append(part['error'])
                continue
            used += 1
            for s, acc in part['acc'].items():
                t = total.setdefault(s, dict(raw=[], trades=[]))
                t['raw'] += acc['raw']
                t['trades'] += acc['trades']
    stats = {s: summarize(acc) for s, acc in sorted(total.items())}
    result = dict(version='diagnose-1', tickers=used, errors=errors, stats=stats)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    out.with_suffix('.md').write_text(markdown(result))
    print(f'{used} tickers, {len(errors)} errors -> {out}')


if __name__ == '__main__':
    main()
