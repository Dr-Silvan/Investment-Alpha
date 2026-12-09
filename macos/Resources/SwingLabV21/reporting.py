from collections import defaultdict,Counter
from statistics import mean,median
from robustness import nonoverlap,stats
from strategies import SPEC

LABELS={}
# Human-readable Korean labels; stable candidate IDs remain in reports.
LABELS.update(dict(zip(['C1','C2','C3','R1','R2','R3','V1','V2','V3','F1','F2','F3','O1','O2','O3','M1','M2','M3','A1','A2','A3','S1','S2','S3'],['상단 30% 마감','강한 양봉','긴 아래꼬리','RSI 40~70 상승','RSI 30 회복','RSI 30~50 상승','거래량 1.2배','거래량 1.5배','상승일 거래량 우세','CMF 양수','CMF 개선','CMF 양수·개선','OBV 평균선 위','OBV 평균선 상승','OBV 10일 고점 돌파','MACD 신호선 위','MACD 히스토그램 개선','MACD 상향 교차','상승 EMA50 위','상승 SMA200 위','상승 EMA20 위','Stochastic K>D','Stochastic 과매도 회복','Stochastic 중립대 상승'])))
for prefix,label in [('DR','RSI'),('DF','CMF'),('DO','OBV'),('DM','MACD'),('DS','Stochastic')]:
 for suffix,desc in [('B','일반 상승 다이버전스'),('H','숨은 상승 다이버전스'),('N','확인된 고점 비교에서 하락 다이버전스 없음')]:LABELS[prefix+suffix]=label+' '+desc

def name(variant):return ' + '.join(LABELS[c] for c in SPEC[variant]) if variant else '선정 보류'

def diagnose(variant,a,base_rows,years):
 st=stats(a,.0025);base=stats(base_rows,.0025);done=[r for r in a if r['status']=='completed']
 yt={str(y):stats([r for r in a if r['session'].startswith(str(y))],.0025) for y in years}
 active=[z for z in yt.values() if z['completed']>=5]
 evidence=[];performance=[]
 if st['completed']<100:evidence.append('완료 100건 미만')
 if len({r['ticker'] for r in done})<20:evidence.append('20종목 미만')
 if len(active)<3:evidence.append('연 5건 이상인 평가 가능 연도 3개 미만')
 if not st['completed']:performance.append('수익 평가 불가')
 else:
  if st['mean_return']<=0:performance.append('비용 후 평균 수익 비양수')
  if base['mean_return'] is None: evidence.append('기준선 평가 불가')
  elif st['mean_return']<=base['mean_return']:performance.append('동일 시장 기준선 초과 실패')
 if active and sum(z['mean_return']>0 for z in active)/len(active)<.6:performance.append('평가 가능 연도 양수 비율 60% 미만')
 return dict(candidate=variant,name=name(variant),summary=st,baseline=base,delta_mean_return=st['mean_return']-base['mean_return'] if st['mean_return'] is not None and base['mean_return'] is not None else None,ticker_count=len({r['ticker'] for r in done}),years=yt,evaluable_years=len(active),no_trade_years=sum(z['completed']==0 for z in yt.values()),small_years=sum(0<z['completed']<5 for z in yt.values()),evidence_reasons=evidence,performance_reasons=performance,status='자료 부족' if evidence else '성과 기준 미달' if performance else '추가 검증 후보',rank_median=median(z['mean_return'] for z in active) if active else None)

def shortlist(train,years):
 ds=[diagnose(v,train[v],train['SW000'],years) for v in SPEC if v!='SW000']
 good=[x for x in ds if x['status']=='추가 검증 후보']
 good.sort(key=lambda x:(-x['rank_median'],-x['summary']['mean_mae'],len(SPEC[x['candidate']]),x['candidate']))
 return ds,good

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
   diagnostics,qualified=shortlist(train,range(2017,year))
   winner=qualified[0]['candidate'] if qualified else None
   test=[r for r in groups.get(('development',winner,regime,20),[]) if r['session'].startswith(str(year))] if winner else []
   baseline=[r for r in groups.get(('development','SW000',regime,20),[]) if r['session'].startswith(str(year))]
   folds.append(dict(regime=regime,evaluation_year=year,selected=winner,qualified=len(qualified),name=name(winner),training=qualified[0]['summary'] if qualified else None,diagnostics=diagnostics,rejection_counts=dict(Counter(reason for d in diagnostics for reason in d['evidence_reasons']+d['performance_reasons'])),evaluation=stats(test,.0025),baseline=stats(baseline,.0025)))
 current=[]
 for regime in ('up','down','mixed'):
  train={v:[r for r in groups.get(('development',v,regime,20),[]) if '2017-01-01'<=r['session'] and r['reserved_until']<='2026-11-10'] for v in SPEC}
  diagnostics,qualified=shortlist(train,range(2017,2026))
  current.append(dict(regime=regime,selected=qualified[0]['candidate'] if qualified else None,diagnostics=diagnostics,qualified=[d['candidate'] for d in qualified],label='전체 개발 자료 기반 잠정 후보 · 독립 검증 전; 2026년은 연도 안정성에서 제외'))
 return dict(groups=tables,current_shortlist=current,walk_forward=folds,selection_status='research shortlist only; reserved-symbol validation not run; no automatic live deployment',limitations=['Development history already exposed; not pristine out-of-sample','Current-constituent survival bias; fixed universe','Per-ticker overlap removed; capital constraints and cross-ticker correlation remain','20day primary; 10/2 secondary; costs are round-trip deductions, not execution model','Selection policy revised after viewing v2; exploratory reanalysis, not independent validation','108 trials; no claim of statistical significance or guaranteed 60% success'])
