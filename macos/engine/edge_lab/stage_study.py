"""python -m edge_lab.stage_study --replay DIR --market SPY.json [--scope development]

Runs every buy candidate through the Stage engine (edge_lab.stages), manages the
trades, and compares them with map-based random-day trades in the same tickers.
Default scope is the development slice of --validate (development tickers, before
the sealed period), so the sealed period and reserved tickers stay untouched.
Writes stages.json / stages.md.
"""
import argparse
from collections import Counter, defaultdict
from datetime import date
import json
import random
import sqlite3
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from .splits import default_holdout_start, reserved_tickers
from .stages import RULES, TickerData, run_episode, simulate_plan, fixed_hold, as_row
from .stats import benjamini_hochberg, block_ids, cluster_bootstrap_ci

STRATEGIES = ('Discount 50', 'Discount 200', 'Swing AVWAP', 'Harmonics')
ABLATIONS = {
    'stage': {},
    'no_volume': {'skip_volume': True},
    'no_rsi': {'skip_rsi': True},
    'no_reclaim': {'skip_reclaim': True},
    'strong_only': {'require_strong': True},
}
RANDOM_DAYS = 150


def market_regime(path):
    from supplemental import ema, sma
    bars = json.loads(Path(path).read_text())['bars']
    closes = [b['close'] for b in bars]
    e21, e50, s200 = ema(closes, 21), ema(closes, 50), sma(closes, 200)
    out = {}
    for b, c, a, m, s in zip(bars, closes, e21, e50, s200):
        if s is None:
            continue
        out[b['date']] = 'hostile' if c < s else 'favorable' if a > m else 'neutral'
    return out


def load_signals(replay):
    path = Path(replay) / 'replay.sqlite3'
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute("SELECT ticker, session, strategy, payload FROM signals "
                          "WHERE kind='BUY_CANDIDATE' ORDER BY ticker, session").fetchall()
    out = defaultdict(list)
    for ticker, session, strategy, payload in rows:
        p = json.loads(payload)['source']
        sig = dict(session=session, strategy=strategy)
        if strategy.startswith('Discount'):
            period = int(strategy.split()[1])
            ev = next((e for e in p.get('discount', {}).get('events', [])
                       if e.get('period') == period and e.get('kind') == 'BUY_CANDIDATE'), None)
            if ev is None:
                continue
            sig.update(top=ev['top'], bottom=ev['bottom'])
        elif strategy == 'Swing AVWAP':
            sig.update(vwap=p.get('vwap'))
        out[ticker].append(sig)
    return out


def harmonics(bars_obj):
    """Bullish state per session and first-confirmation buy candidates with their PRZ."""
    from harmonics import timeline
    from harmonic_signals import evaluate
    history = timeline(bars_obj)
    states, signals = {}, []
    for i, b in enumerate(bars_obj):
        h = history[i]
        states[b.date] = h['state']
        if i < 200:
            continue
        r = evaluate(dict(status='valid', **h), b.date)
        if r['status'] == 'BUY_CANDIDATE':
            signals.append(dict(session=b.date, strategy='Harmonics',
                                prz_low=min(p['prz_low'] for p in r['patterns']),
                                prz_high=max(p['prz_high'] for p in r['patterns'])))
    return states, signals


def work(job):
    ticker, bars, signals, market, start, end, use_harmonics = job
    data = TickerData(ticker, bars, market)
    if use_harmonics:
        states, hs = harmonics(data.objs)
        data.harmonic_states = states
        signals = signals + hs
    out = dict(ticker=ticker, episodes={k: [] for k in ABLATIONS}, random=[], fixed=[])
    for sig in signals:
        if sig['strategy'] not in STRATEGIES or not (start <= sig['session'] <= end):
            continue
        i = data.index.get(sig['session'])
        if i is None or i < 200:
            continue
        sig = dict(sig, index=i)
        for name, extra in ABLATIONS.items():
            ep = run_episode(data, sig, dict(RULES, **extra))
            row = as_row(ep)
            row['signal_fixed20'] = fixed_hold(data, i + 1)
            if ep.entry_index is not None:
                row['entry_fixed20'] = fixed_hold(data, ep.entry_index)
            if name == 'stage' and ep.outcome == 'entered':
                row['score'], row['families'] = data.score(ep.entry_index - 1)
            out['episodes'][name].append(row)
    days = [i for i, d in enumerate(data.dates) if start <= d <= end and i >= 200]
    rng = random.Random(f'{ticker}-stage-v1')
    for i in sorted(rng.sample(days, min(RANDOM_DAYS, len(days)))):
        r = simulate_plan(data, i)
        if r is not None:
            out['random'].append(dict(session=data.dates[i], ret=r[0], hold=r[1]))
    for i in days:
        f = fixed_hold(data, i + 1)
        if f is not None:
            out['fixed'].append(f)
    return out


def summarize(trades, pools, calendar, key='ret', baseline='random', sims=2000, seed=0):
    if not trades:
        return dict(n=0)
    ret = np.array([t[key] for t in trades])
    base = np.array([pools[t['ticker']][baseline] for t in trades])
    excess = ret - base
    clusters = block_ids([t.get('entry_session') or t['session'] for t in trades], calendar, 20)
    lo, hi = cluster_bootstrap_ci(excess, clusters, sims, seed)
    # one-sided bootstrap p for excess > 0
    labels, inverse = np.unique(clusters, return_inverse=True)
    sums, sizes = np.bincount(inverse, weights=excess), np.bincount(inverse)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(labels), size=(sims, len(labels)))
    boot = sums[pick].sum(axis=1) / sizes[pick].sum(axis=1)
    centered = boot - boot.mean()
    p = float((np.sum(centered >= excess.mean()) + 1) / (sims + 1))
    out = dict(n=len(trades), clusters=int(len(labels)), mean=float(ret.mean()),
               baseline=float(base.mean()), excess=float(excess.mean()), ci_low=lo, ci_high=hi,
               p_value=p, win_rate=float((ret > 0).mean()))
    if key == 'ret':
        out.update(avg_r=float(np.mean([t['r_multiple'] for t in trades])),
                   avg_hold=float(np.mean([t['hold'] for t in trades])),
                   exits=dict(Counter(t['exit_reason'] for t in trades)))
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--replay', required=True, type=Path)
    p.add_argument('--market', required=True, type=Path, help='SPY history JSON (edge_lab.universe format)')
    p.add_argument('--scope', choices=('development', 'all'), default='development')
    p.add_argument('--holdout-start')
    p.add_argument('--no-harmonics', action='store_true')
    p.add_argument('--workers', type=int, default=4)
    p.add_argument('--output', type=Path)
    a = p.parse_args(argv)

    manifest = json.loads((a.replay / 'manifest.json').read_text())
    start, end = manifest['start'], manifest['asof']
    signals = load_signals(a.replay)
    tickers = sorted(f.stem for f in (a.replay / 'prices').glob('*.json'))
    if a.scope == 'development':
        holdout = a.holdout_start or default_holdout_start(start, end)
        reserved = set(reserved_tickers(tickers))
        tickers = [t for t in tickers if t not in reserved]
        end = date.fromordinal(date.fromisoformat(holdout).toordinal() - 1).isoformat()
    market = market_regime(a.market)
    jobs = [(t, json.loads((a.replay / 'prices' / f'{t}.json').read_text())['bars'],
             signals.get(t, []), market, start, end, not a.no_harmonics) for t in tickers]
    with Pool(a.workers) as pool:
        results = pool.map(work, jobs, chunksize=4)

    calendar = sorted({b['date'] for job in jobs for b in job[1]})
    pools = {}
    for r in results:
        rand = [x['ret'] for x in r['random']]
        pools[r['ticker']] = dict(random=float(np.mean(rand)) if rand else 0.0,
                                  fixed=float(np.mean(r['fixed'])) if r['fixed'] else 0.0)
    report = dict(rules=RULES, scope=a.scope, start=start, end=end, tickers=len(tickers),
                  random_trades=sum(len(r['random']) for r in results),
                  random_trade_mean=float(np.mean([x['ret'] for r in results for x in r['random']])),
                  funnel={}, trades={}, compare={}, ablation={}, score={}, families={}, grade={})
    eps = {k: [e for r in results for e in r['episodes'][k]] for k in ABLATIONS}
    rows_for_q = []
    for strategy in STRATEGIES + ('ALL',):
        mine = [e for e in eps['stage'] if strategy == 'ALL' or e['strategy'] == strategy]
        if not mine:
            continue
        report['funnel'][strategy] = dict(Counter(e['outcome'].split(':')[0] if e['outcome'].startswith('stage2')
                                                  else e['outcome'] for e in mine),
                                          signals=len(mine),
                                          stage2_reasons=dict(Counter(e['outcome'].split(':')[1] for e in mine
                                                                      if e['outcome'].startswith('stage2'))))
        entered = [e for e in mine if e['outcome'] == 'entered' and e['ret'] is not None]
        s = summarize(entered, pools, calendar)
        if s.get('n'):
            years = defaultdict(list)
            for e in entered:
                years[e['entry_session'][:4]].append(e['ret'] - pools[e['ticker']]['random'])
            s['years'] = {y: float(np.mean(v)) for y, v in sorted(years.items())}
            positive = sum(v > 0 for v in s['years'].values())
            s['positive_years'] = f"{positive}/{len(s['years'])}"
            s['verdict'] = ('sample_too_small' if s['clusters'] < 10 else
                            'validated' if s['ci_low'] > 0 and positive / len(s['years']) >= 0.6 else
                            'not_validated')
        report['trades'][strategy] = s
        if strategy != 'ALL' and s.get('n'):
            rows_for_q.append(s)
        stage1 = [dict(e, ret_fixed=e['signal_fixed20']) for e in mine if e['signal_fixed20'] is not None]
        stage4 = [dict(e, ret_fixed=e['entry_fixed20']) for e in entered if e.get('entry_fixed20') is not None]
        missed = [dict(e, ret_fixed=e['entry_fixed20']) for e in mine
                  if e['outcome'] == 'missed' and e.get('entry_fixed20') is not None]
        report['compare'][strategy] = {
            name: summarize(group, pools, calendar, key='ret_fixed', baseline='fixed')
            for name, group in (('stage1_signal_20d', stage1), ('stage4_entry_20d', stage4),
                                ('missed_20d', missed))}
        report['ablation'][strategy] = {}
        for name in ABLATIONS:
            group = [e for e in eps[name] if (strategy == 'ALL' or e['strategy'] == strategy)
                     and e['outcome'] == 'entered' and e['ret'] is not None]
            report['ablation'][strategy][name] = summarize(group, pools, calendar)
        buckets = {'0-1': [], '2': [], '3+': []}
        fam = defaultdict(list)
        grades = defaultdict(list)
        for e in entered:
            sc = e.get('score') or 0
            buckets['0-1' if sc <= 1 else '2' if sc == 2 else '3+'].append(e)
            for f in e.get('families') or []:
                fam[f].append(e)
            grades[e['grade']].append(e)
        report['score'][strategy] = {k: summarize(v, pools, calendar) for k, v in buckets.items()}
        report['families'][strategy] = {k: summarize(v, pools, calendar) for k, v in sorted(fam.items())}
        report['grade'][strategy] = {k: summarize(v, pools, calendar) for k, v in sorted(grades.items())}
    for row, q in zip(rows_for_q, benjamini_hochberg([r['p_value'] for r in rows_for_q])):
        row['q_value'] = q
    out = a.output or a.replay / 'stages'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'stages.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
    (out / 'episodes.jsonl').write_text('\n'.join(json.dumps(e, ensure_ascii=False) for e in eps['stage']))
    text = markdown(report)
    (out / 'stages.md').write_text(text)
    print(text)


def pct(x):
    return '-' if x is None else f'{x * 100:+.2f}%'


def line(name, s):
    if not s.get('n'):
        return f'| {name} | 0 | | | | | | |'
    return (f"| {name} | {s['n']} ({s['clusters']}) | {pct(s['mean'])} | {pct(s['baseline'])} | "
            f"{s['excess'] * 100:+.2f}%p | {s['ci_low'] * 100:+.2f} ~ {s['ci_high'] * 100:+.2f} | "
            f"{s['win_rate'] * 100:.0f}% | {s.get('avg_r', float('nan')):+.2f}R |")


VERDICT = dict(validated='검증 통과', not_validated='검증 실패', sample_too_small='표본 부족')
HEAD = ['| 구분 | 거래 (독립) | 평균 | 기준선 | 초과 | 95% 구간 | 승률 | 평균 R |', '|---|---|---|---|---|---|---|---|']


def markdown(r):
    L = [f"# Stage 연구 ({r['rules']['version']}) · {r['scope']} · {r['start']} ~ {r['end']} · {r['tickers']}종목", '',
         f"기준선: 같은 종목 무작위 날짜 {r['random_trades']}건에 같은 가격 지도·같은 청산 규칙 적용 (평균 {pct(r['random_trade_mean'])}). "
         f"비용 편도 {r['rules']['cost_bps']}bps.", '', '## 단계 통과 (깔때기)', '',
         '| 전략 | 신호 | 2단계 탈락 | 무효 | 만료 | 놓침 | 진입 | 기타 |', '|---|---|---|---|---|---|---|---|']
    for s, f in r['funnel'].items():
        other = f['signals'] - sum(f.get(k, 0) for k in ('stage2_fail', 'invalidated', 'expired', 'missed', 'entered'))
        L.append(f"| {s} | {f['signals']} | {f.get('stage2_fail', 0)} | {f.get('invalidated', 0)} | "
                 f"{f.get('expired', 0)} | {f.get('missed', 0)} | {f.get('entered', 0)} | {other} |")
    L += ['', '2단계 탈락 사유: ' + '; '.join(f"{s}: " + ', '.join(f'{k} {v}' for k, v in f['stage2_reasons'].items())
                                         for s, f in r['funnel'].items() if s != 'ALL'), '',
          '## Stage 4 진입 거래 (Stage 5 청산)', ''] + HEAD
    for s, t in r['trades'].items():
        L.append(line(s, t) + (f" q={t['q_value']:.3f}" if 'q_value' in t else '')
                 + (f" · 양(+)인 해 {t['positive_years']} · {VERDICT[t['verdict']]}" if 'verdict' in t else ''))
    L += ['', '청산 사유: ' + '; '.join(f"{s}: " + ', '.join(f'{k} {v}' for k, v in t.get('exits', {}).items())
                                    for s, t in r['trades'].items()), '',
          '## 기다린 값어치 (20일 고정 보유, 종목 평균 대비)', ''] + HEAD
    names = dict(stage1_signal_20d='신호 다음날 바로 매수', stage4_entry_20d='Stage 4 진입', missed_20d='놓친 거래')
    for s, c in r['compare'].items():
        for k, v in c.items():
            L.append(line(f'{s} · {names[k]}', v))
    L += ['', '## 조건 하나씩 빼보기 (탐색용)', ''] + HEAD
    labels = dict(stage='기본', no_volume='거래량 조건 제외', no_rsi='RSI 조건 제외',
                  no_reclaim='Discount 회복 조건 제외', strong_only='강한 자리만')
    for s, c in r['ablation'].items():
        for k, v in c.items():
            L.append(line(f'{s} · {labels[k]}', v))
    L += ['', '## 보조 점수별 (가설: 3 이상 > 0~1)', ''] + HEAD
    for s, c in r['score'].items():
        for k, v in c.items():
            L.append(line(f'{s} · 점수 {k}', v))
    L += ['', '## 계열별 (탐색용, 해당 계열이 좋음인 진입)', ''] + HEAD
    for s, c in r['families'].items():
        for k, v in c.items():
            L.append(line(f'{s} · {k}', v))
    L += ['', '## 환경 등급별', ''] + HEAD
    for s, c in r['grade'].items():
        for k, v in c.items():
            L.append(line(f'{s} · 등급 {k}', v))
    L += ['', ('개발 구간·개발 종목 결과입니다.' if r['scope'] == 'development' else '전체 기간·전체 종목 결과입니다.') + '  탐색용 표(빼보기·계열별)는 판정에 쓰지 않습니다. '
          '현재 구성종목 기준이라 생존편향이 남습니다.']
    return '\n'.join(L)


if __name__ == '__main__':
    main()
