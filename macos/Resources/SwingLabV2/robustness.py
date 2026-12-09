"""Predeclared descriptive diagnostics. Never selects or activates a strategy."""
from collections import defaultdict,Counter
from statistics import mean

def nonoverlap(rows):
    kept=[];blocked={}
    for r in sorted(rows,key=lambda r:(r['session'],r['ticker'])):
        key=(r['ticker'],r['variant'],r['family'],r['horizon'])
        if r['session']<=blocked.get(key,''):continue
        kept.append(r)
        # Reserve pending order days, then holding window, irrespective of eventual profit.
        blocked[key]=r['reserved_until']
    return kept

def stats(rows,cost=0):
    done=[r for r in rows if r['status']=='completed'];v=[r['metrics']['return']-cost for r in done]
    return dict(observations=len(rows),completed=len(v),statuses=dict(Counter(r['status'] for r in rows)),win_rate=mean(x>0 for x in v) if v else None,mean_return=mean(v) if v else None,mean_mae=mean(r['metrics']['max_loss'] for r in done) if done else None)

def analyze(rows):
    result=[]
    groups=defaultdict(list)
    for r in rows:groups[(r['role'],r['variant'],r['family'],r['horizon'])].append(r)
    for key,group in sorted(groups.items()):
        kept=nonoverlap(group);completed=[r for r in kept if r['status']=='completed']
        tickers=defaultdict(list);years=defaultdict(list);regimes=defaultdict(list)
        for r in kept:
            years[r['session'][:4]].append(r);regimes[r['regime']].append(r)
            if r['status']=='completed':tickers[r['ticker']].append(r)
        ticker_means={t:mean(r['metrics']['return'] for r in a) for t,a in tickers.items()}
        result.append(dict(key=key,all_signals=stats(group),nonoverlap=stats(kept),excluded_overlap=len(group)-len(kept),years={y:stats(a) for y,a in sorted(years.items())},market_regimes={y:stats(a) for y,a in regimes.items()},ticker_equal_weight_mean=mean(ticker_means.values()) if tickers else None,tickers={t:stats(a) for t,a in tickers.items()},leave_one_ticker_out={t:mean(r['metrics']['return'] for r in completed if r['ticker']!=t) for t in tickers if len(tickers)>1},cost_sensitivity={str(bp)+'bps':stats(kept,bp/10000) for bp in (0,10,25,50)},excluding_irregular=stats([r for r in kept if not r['irregular']])))
    # CMF pass/fail comparison uses identical baseline signal opportunities (not independently de-overlapped subsets).
    comparisons=[]
    for key,base in groups.items():
        if key[1]!='B-D':continue
        for mode,selected in [('all',base),('nonoverlap_baseline',nonoverlap(base))]:
            passing=[r for r in selected if r['cmf20'] is not None and r['cmf20']>0]
            failing=[r for r in selected if r['cmf20'] is not None and r['cmf20']<=0]
            comparisons.append(dict(key=key,mode=mode,pass_group=stats(passing),fail_group=stats(failing),unknown=stats([r for r in selected if r['cmf20'] is None]),threshold_stability={str(th):stats([r for r in selected if r['cmf20'] is not None and r['cmf20']>th]) for th in (-.05,0,.05)}))
    # D2 confirmation shares setup episode; missing confirmation is retained, never discarded as a loss.
    pairs=[]
    lookup={(r['ticker'],r['family'],r['horizon'],r['setup_session']):r for r in rows if r['variant']=='D2'}
    for r in rows:
        if r['variant']!='B-D' or not r['setup_start']:continue
        other=lookup.get((r['ticker'],r['family'],r['horizon'],r['session']))
        pairs.append(dict(ticker=r['ticker'],role=r['role'],family=r['family'],horizon=r['horizon'],setup=r['session'],baseline_status=r['status'],baseline_return=r['metrics']['return'] if r['metrics'] else None,confirmation=other['session'] if other else None,candidate_status=other['status'] if other else 'no_confirmation',candidate_return=other['metrics']['return'] if other and other['metrics'] else None))
    return dict(groups=result,cmf_same_opportunity=comparisons,price_confirmation_pairs=pairs)
