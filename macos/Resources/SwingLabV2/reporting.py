from collections import defaultdict
from statistics import mean,median
from robustness import nonoverlap,stats
from strategies import SPEC

def analyze(rows):
 # Exclude overlap BEFORE regime splitting; switching regime never frees a position.
 kept=nonoverlap(rows);groups=defaultdict(list)
 for r in kept:groups[(r['role'],r['variant'],r['regime'],r['horizon'])].append(r)
 tables=[]
 for key,a in sorted(groups.items()):
  years=defaultdict(list);tickers=defaultdict(list)
  for r in a:years[r['session'][:4]].append(r);tickers[r['ticker']].append(r)
  tables.append(dict(key=key,summary=stats(a),years={y:stats(x,.0025) for y,x in years.items()},tickers={t:stats(x,.0025) for t,x in tickers.items()},cost_sensitivity={str(bp):stats(a,bp/10000) for bp in (0,10,25,50)}))
 folds=[]
 for regime in ('up','down','mixed'):
  for year in range(2021,2027):
   boundary=f'{year}-01-01';train={};ranks=[]
   for variant in SPEC:
    a=[r for r in groups.get(('development',variant,regime,20),[]) if '2017-01-01'<=r['session']<boundary and r['reserved_until']<boundary]
    train[variant]=a
   base=stats(train['SW000'],.0025)
   for variant,a in train.items():
    if variant=='SW000':continue
    st=stats(a,.0025);done=[r for r in a if r['status']=='completed'];ys=[stats([r for r in a if r['session'].startswith(str(y))],.0025) for y in range(2017,year)]
    # A no-trade year does not count as a positive year.
    positive=sum(z['completed']>0 and z['mean_return']>0 for z in ys)/len(ys)
    if st['completed']<100 or len({r['ticker'] for r in done})<20 or st['mean_return']<=0 or base['mean_return'] is None or st['mean_return']<=base['mean_return'] or positive<.6:continue
    annual=median(z['mean_return'] if z['mean_return'] is not None else 0 for z in ys)
    ranks.append(((-annual,-st['mean_mae'],len(SPEC[variant]),variant),variant,st))
   ranks.sort();winner=ranks[0][1] if ranks else None
   test=[r for r in groups.get(('development',winner,regime,20),[]) if r['session'].startswith(str(year))] if winner else []
   baseline=[r for r in groups.get(('development','SW000',regime,20),[]) if r['session'].startswith(str(year))]
   folds.append(dict(regime=regime,evaluation_year=year,selected=winner,qualified=len(ranks),training=ranks[0][2] if ranks else None,evaluation=stats(test,.0025),baseline=stats(baseline,.0025)))
 return dict(groups=tables,walk_forward=folds,selection_status='research shortlist only; reserved-symbol validation not run; no automatic live deployment',limitations=['Development history already exposed; not pristine out-of-sample','Current-constituent survival bias; fixed universe','Per-ticker overlap removed; capital constraints and cross-ticker correlation remain','20day primary; 10/2 secondary; costs are round-trip deductions, not execution model','108 trials; no claim of statistical significance or guaranteed 60% success'])
