"""Assemble the edge table: strategy x horizon versus the random-entry baseline."""
from collections import defaultdict
import numpy as np

from . import VERSION
from .baselines import random_entry_null, ticker_pools
from .events import drop_overlapping
from .outcomes import forward_return
from .stats import benjamini_hochberg, block_ids, cluster_bootstrap_ci

MIN_INDEPENDENT = 30


def verdict(row):
    """Stage-1 in-sample label. Out-of-sample checks come in stage 2."""
    if row['clusters'] < MIN_INDEPENDENT:
        return 'sample_too_small'
    if row['ci_low'] > 0 and row['q_value'] < 0.05:
        return 'in_sample_edge_candidate'
    if row['ci_high'] < 0:
        return 'worse_than_random'
    return 'no_evidence_of_edge'


def build(events, bars, start, end, horizons=(2, 10, 20), cost_bps=10,
          sims=2000, seed=0, dedupe=True):
    calendar = sorted({b['date'] for rows in bars.values() for b in rows})
    index = {t: {b['date']: i for i, b in enumerate(rows)} for t, rows in bars.items()}
    window = [e for e in events if start <= e.session <= end]
    rows = []
    for horizon in horizons:
        pools = ticker_pools(bars, start, end, horizon, cost_bps)
        chosen = drop_overlapping(window, bars, horizon) if dedupe else window
        groups = defaultdict(list)
        for e in chosen:
            r = forward_return(bars[e.ticker], index[e.ticker][e.session], horizon, cost_bps)
            if r is not None:
                groups[e.strategy].append((e, r))
        for strategy, items in sorted(groups.items()):
            tickers = [e.ticker for e, _ in items]
            returns = np.array([r for _, r in items])
            # Excess over each ticker's own average day removes "it just held good stocks".
            excess = returns - np.array([pools[t].mean() for t in tickers])
            clusters = block_ids([e.session for e, _ in items], calendar, horizon)
            low, high = cluster_bootstrap_ci(excess, clusters, sims, seed)
            null = random_entry_null(tickers, pools, sims, seed)
            mean = float(returns.mean())
            sessions = sorted(e.session for e, _ in items)
            middle = sessions[len(sessions) // 2]
            first = [r for e, r in items if e.session < middle]
            second = [r for e, r in items if e.session >= middle]
            rows.append(dict(
                strategy=strategy, horizon=horizon, n=len(items),
                clusters=int(len(np.unique(clusters))), mean=mean,
                win_rate=float((returns > 0).mean()), baseline_mean=float(null.mean()),
                excess=float(excess.mean()), ci_low=low, ci_high=high,
                p_value=float((np.sum(null >= mean) + 1) / (len(null) + 1)),
                first_half_mean=float(np.mean(first)) if first else None,
                second_half_mean=float(np.mean(second)) if second else None))
    for row, q in zip(rows, benjamini_hochberg([r['p_value'] for r in rows])):
        row['q_value'] = q
        row['verdict'] = verdict(row)
    return dict(version=VERSION, start=start, end=end, horizons=list(horizons),
                cost_bps_per_side=cost_bps, sims=sims, seed=seed, dedupe=dedupe,
                entry='next session open', baseline='same ticker, random day, same window',
                rows=rows)


LABELS = {
    'in_sample_edge_candidate': '표본 내 우위 후보',
    'no_evidence_of_edge': '우위 근거 없음',
    'worse_than_random': '무작위보다 나쁨',
    'sample_too_small': '표본 부족',
}


def markdown(result):
    lines = [f"# Edge Lab ({result['version']}) {result['start']} ~ {result['end']}", '',
             f"진입: 다음 거래일 시가 · 비용 편도 {result['cost_bps_per_side']}bps · "
             f"기준선: 같은 종목 무작위 날짜 · 중복 보유 제거: {'예' if result['dedupe'] else '아니오'}", '',
             '| 전략 | 보유일 | 신호 | 독립 구간 | 평균 | 무작위 | 초과 | 95% 구간 | q | 전반/후반 | 판정 |',
             '|---|---|---|---|---|---|---|---|---|---|---|']
    pct = lambda x: '-' if x is None else f'{x * 100:.2f}%'
    for r in result['rows']:
        lines.append(
            f"| {r['strategy']} | {r['horizon']} | {r['n']} | {r['clusters']} | {pct(r['mean'])} | "
            f"{pct(r['baseline_mean'])} | {r['excess'] * 100:+.2f}%p | "
            f"{r['ci_low'] * 100:+.2f} ~ {r['ci_high'] * 100:+.2f} | {r['q_value']:.3f} | "
            f"{pct(r['first_half_mean'])} / {pct(r['second_half_mean'])} | {LABELS[r['verdict']]} |")
    lines += ['', '표본 내 결과입니다. 기간·종목 분할 검증(2단계) 전에는 우위로 확정하지 않습니다. '
              '현재 관심종목 기반이면 생존편향이 남습니다.']
    return '\n'.join(lines)
