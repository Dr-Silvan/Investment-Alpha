"""Stage 2: does an in-sample edge survive data it was not tuned on?

Three checks, each re-running the stage-1 table on a slice with its own baseline:
- holdout: a sealed final period, compared with the development period before it
- walk-forward: one table per calendar year, to see whether the sign is stable
- tickers: a reserved half of the universe, chosen by a fixed hash of the symbol
"""
from datetime import date
import hashlib

from .report import build

MIN_HOLDOUT_INDEPENDENT = 10


def reserved_tickers(tickers, salt='edge-lab-v1'):
    """Deterministic half of the universe; stable as tickers are added or removed."""
    return sorted(t for t in tickers if hashlib.sha256((salt + t).encode()).digest()[0] % 2)


def default_holdout_start(start, end, fraction=0.4):
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return date.fromordinal(b.toordinal() - int((b - a).days * fraction)).isoformat()


def _subset(bars, events, tickers):
    keep = set(tickers)
    return {t: v for t, v in bars.items() if t in keep}, [e for e in events if e.ticker in keep]


def _index(result):
    return {(r['strategy'], r['horizon']): r for r in result['rows']}


def _previous_day(day):
    return date.fromordinal(date.fromisoformat(day).toordinal() - 1).isoformat()


def validate(events, bars, start, end, holdout_start=None, reserved=None, horizons=(2, 10, 20),
             cost_bps=10, sims=2000, seed=0, dedupe=True):
    holdout_start = holdout_start or default_holdout_start(start, end)
    reserved = sorted(reserved) if reserved is not None else reserved_tickers(bars)
    development = [t for t in bars if t not in set(reserved)]
    args = dict(horizons=horizons, cost_bps=cost_bps, sims=sims, seed=seed, dedupe=dedupe)

    dev_bars, dev_events = _subset(bars, events, development)
    res_bars, res_events = _subset(bars, events, reserved)
    # Development = development tickers before the holdout. Everything else is unseen.
    dev = build(dev_events, dev_bars, start, _previous_day(holdout_start), **args)
    holdout = build(dev_events, dev_bars, holdout_start, end, **args)
    unseen_tickers = build(res_events, res_bars, start, _previous_day(holdout_start), **args)
    unseen_both = build(res_events, res_bars, holdout_start, end, **args)

    years = range(int(start[:4]), int(end[:4]) + 1)
    yearly = {}
    for year in years:
        a, b = max(start, f'{year}-01-01'), min(end, f'{year}-12-31')
        if a <= b:
            yearly[year] = _index(build(events, bars, a, b, **args))

    rows = []
    for key, d in sorted(_index(dev).items(), key=lambda kv: (kv[0][1], kv[0][0])):
        h = _index(holdout).get(key)
        u = _index(unseen_tickers).get(key)
        x = _index(unseen_both).get(key)
        signs = [y[key]['excess'] > 0 for y in yearly.values() if key in y]
        row = dict(strategy=key[0], horizon=key[1],
                   development=_brief(d), holdout=_brief(h), reserved_tickers=_brief(u),
                   reserved_and_holdout=_brief(x),
                   positive_years=sum(signs), years=len(signs))
        row['verdict'] = judge(d, h, u, x, row)
        rows.append(row)
    return dict(start=start, end=end, holdout_start=holdout_start, development_tickers=sorted(development),
                reserved_tickers=reserved, horizons=list(horizons), cost_bps_per_side=cost_bps,
                sims=sims, seed=seed, dedupe=dedupe, rows=rows)


def _brief(row):
    if not row:
        return None
    keys = ('n', 'clusters', 'mean', 'baseline_mean', 'excess', 'ci_low', 'ci_high', 'q_value', 'verdict')
    return {k: row[k] for k in keys}


def judge(dev, holdout, reserved, both, row):
    """Pre-registered stage-2 rule (see README). Changing it after seeing results starts a new study."""
    checks = [x for x in (holdout, reserved, both) if x]
    stable = row['years'] and row['positive_years'] / row['years'] >= 0.6
    if dev['verdict'] == 'sample_too_small':
        # Too few independent periods to test, but report a direction that never flips.
        if len(checks) == 3 and dev['excess'] > 0 and all(x['excess'] > 0 for x in checks) and stable:
            return 'consistent_but_small'
        return 'development_sample_too_small'
    if dev['verdict'] != 'in_sample_edge_candidate':
        return 'no_development_edge'
    if not checks or any(x['clusters'] < MIN_HOLDOUT_INDEPENDENT for x in checks):
        return 'unseen_sample_too_small'
    held = all(x['excess'] > 0 and x['excess'] >= dev['excess'] / 2 for x in checks)
    if held and stable:
        return 'validated_edge'
    if all(x['excess'] > 0 for x in checks):
        return 'weakened_out_of_sample'
    return 'failed_out_of_sample'


LABELS = {
    'validated_edge': '검증 통과',
    'weakened_out_of_sample': '약해짐',
    'failed_out_of_sample': '검증 실패',
    'unseen_sample_too_small': '검증 표본 부족',
    'no_development_edge': '개발 구간 우위 없음',
    'development_sample_too_small': '개발 표본 부족',
    'consistent_but_small': '방향 일관 · 표본 부족',
}


def markdown(result):
    pct = lambda r: '-' if not r else f"{r['excess'] * 100:+.2f}%p ({r['clusters']})"
    lines = [f"# Edge Lab 2단계 검증 {result['start']} ~ {result['end']}", '',
             f"봉인 구간: {result['holdout_start']} 이후 · 예약 종목 {len(result['reserved_tickers'])}개: "
             f"{', '.join(result['reserved_tickers'])}", '',
             '각 칸은 같은 종목 무작위 진입 대비 초과수익, 괄호는 독립 구간 수입니다.', '',
             '| 전략 | 보유일 | 개발 | 봉인 기간 | 예약 종목 | 둘 다 처음 | 양(+)인 해 | 판정 |',
             '|---|---|---|---|---|---|---|---|']
    for r in result['rows']:
        lines.append(f"| {r['strategy']} | {r['horizon']} | {pct(r['development'])} | {pct(r['holdout'])} | "
                     f"{pct(r['reserved_tickers'])} | {pct(r['reserved_and_holdout'])} | "
                     f"{r['positive_years']}/{r['years']} | {LABELS[r['verdict']]} |")
    if result.get('ledger_warning'):
        lines += ['', '⚠️ ' + result['ledger_warning']]
    return '\n'.join(lines)
