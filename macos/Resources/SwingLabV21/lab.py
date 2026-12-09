"""Offline resumable experiment. Atomic ticker checkpoints; no network or live imports."""
import argparse,fcntl,hashlib,json,os,subprocess,sys,time,traceback,statistics
from pathlib import Path
from datetime import date,timedelta
from collections import Counter,defaultdict
from dataclasses import asdict
from strategies import SPEC,decisions

PACKAGE=Path(__file__).resolve().parent

def read(p,default=None):
 try:return json.loads(p.read_text())
 except FileNotFoundError:return default

def save(p,obj):
 p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False));tmp.replace(p)

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def fingerprint(package):
 return hashlib.sha256(''.join(sha(p) for p in [package/'lab.py',package/'strategies.py',package/'robustness.py',package/'reporting.py',package/'design.json',package/'data/manifest.json']+sorted((package/'rules').glob('*.py'))).encode()).hexdigest()

def is_running(out):
 out.mkdir(parents=True,exist_ok=True)
 with (out/'worker.lock').open('a') as f:
  try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);return False
  except BlockingIOError:return True

def status(out):
 s=read(out/'state.json',{'status':'idle','progress':0,'completed':0,'total':0})
 if s['status'] in ('running','pausing') and not is_running(out):s['status']='interrupted';s['message']='중단된 작업을 이어서 실행할 수 있습니다.'
 return s

def outcome_status(o,h,sessions,end,asof):
 m=next((r for r in o['results'] if r['days']==h),None)
 if m:return 'completed',m
 if o['status'] in ('unfilled','touch_uncertain'):return o['status'],None
 target=sessions[sessions.index(o['entry']['date'])+h] if o.get('entry') else next((d for d in sessions[:2] if d>end),sessions[1])
 return ('pending_horizon' if target>asof else 'censored_quality_gap'),None

def ticker_job(package,path):
 from engine import Bar,calculate
 from signals import evaluate as swing
 from discount_signals import evaluate as discount
 from historical_replay import laser_series
 from supplemental import series
 from history_reconcile import sessions_between
 from performance_tracking import evaluate
 obj=read(path);records=[];checks=0;feature_records=[]
 for seg in obj['segments']:
  if not seg['evaluation_first']:continue
  bars=[Bar(**{k:v for k,v in b.items() if k!='irregular'}) for b in seg['bars']]
  first=next(i for i,b in enumerate(bars) if b.date==seg['evaluation_first'])
  st=calculate(bars);sw=swing(bars,st);di=[];la=[];ind=series(bars)
  signals=decisions(bars,st,sw,di,la,ind)
  allowed=set(SPEC)
  from strategies import features
  feature_rows=features(bars,ind)
  signals=[[x for x in a if x[0] in allowed] for a in signals]
  money=[0 if b.high==b.low else (2*b.close-b.high-b.low)/(b.high-b.low)*b.volume for b in bars]
  cmfs=[sum(money[max(0,i-19):i+1])/sum(b.volume for b in bars[max(0,i-19):i+1]) if i>=19 and sum(b.volume for b in bars[i-19:i+1]) else None for i in range(len(bars))]
  starts={};anchors=[];previous=set()
  for i in range(len(bars)):
   current={family for variant,family in signals[i] if variant=='B-D'}
   for family in current-previous:starts[family]=i
   anchors.append((dict(starts),current-previous));previous=current
  spy=read(package/'data/series/SPY.json');regimes={}
  for ss in spy['segments']:
   bb=ss['bars'];av=[sum(x['close'] for x in bb[i-199:i+1])/200 if i>=199 else None for i in range(len(bb))]
   for j in range(219,len(bb)):
    regimes[bb[j]['date']]='up' if bb[j]['close']>av[j] and av[j]>av[j-20] else 'down' if bb[j]['close']<av[j] and av[j]<av[j-20] else 'mixed'

  for i in sorted({first,(first+len(bars)-1)//2,len(bars)-1}):
   pre=bars[:i+1];ps=calculate(pre)
   assert [x for x in decisions(pre,ps,swing(pre,ps),[],[],series(pre))[-1] if x[0] in allowed]==signals[i],(obj['ticker'],i,'candidate future leak')
   checks+=1
  dates=list(sessions_between(bars[0].date,'2027-01-15'));ix={d:i for i,d in enumerate(dates)}
  assert [b.date for b in bars]==dates[:len(bars)]
  for i in range(first,len(bars)):
   b=bars[i]
   if sw[i].get('event')=='BUY_CANDIDATE':feature_records.append(dict(session=b.date,segment=seg['segment_id'],**feature_rows[i]))
   cached_outcome=None
   for variant,family in signals[i]:
    horizons=[21] if family=='Laser' else [2,10,20]
    following=dates[ix[b.date]+1:ix[b.date]+26]
    if cached_outcome is None:cached_outcome=evaluate({'close':b.close,'horizons':horizons},[asdict(x) for x in bars[i+1:i+26]],following,'2026-11-10')
    o=cached_outcome
    for h in horizons:
     state,m=outcome_status(o,h,following,seg['last'],'2026-11-10')
     entry=o.get('entry')
     reserve=following[following.index(entry['date'])+h] if entry else following[1]
     anchor=anchors[i][0].get(family)
     records.append(dict(reserved_until=reserve,cmf20=cmfs[i],regime=regimes.get(b.date,'unknown'),setup_start=family in anchors[i][1],setup_session=bars[anchor].date if anchor is not None else None,ticker=obj['ticker'],role=obj['role'],session=b.date,variant=variant,family=family,horizon=h,status=state,entry=o.get('entry'),metrics=m,segment=seg['segment_id'],irregular=bool(m and any(x['irregular'] for x in seg['bars'][i:] if x['date']<=m['end']))))
 return dict(ticker=obj['ticker'],role=obj['role'],prefix_checks=checks,records=records,features=feature_records)

def summarize(rows):
 counts=Counter(r['status'] for r in rows);m=[r['metrics'] for r in rows if r['status']=='completed'];n=len(m)
 gains=[x['return'] for x in m if x['return']>0];losses=[x['return'] for x in m if x['return']<=0]
 return dict(counts=dict(counts),n=n,win_rate=len(gains)/n if n else None,mean_return=statistics.mean(x['return'] for x in m) if n else None,median_return=statistics.median(x['return'] for x in m) if n else None,mean_win=statistics.mean(gains) if gains else None,mean_loss=statistics.mean(losses) if losses else None,mean_mae=statistics.mean(x['max_loss'] for x in m) if n else None,mean_mfe=statistics.mean(x['max_gain'] for x in m) if n else None,irregular_completed=sum(r['status']=='completed' and r['irregular'] for r in rows))

def report(out,protocol):
 from reporting import analyze,name
 records=[];checks=0
 for p in sorted((out/'checkpoints').glob('*.json')):
  item=read(p);records.extend(item['records']);checks+=item['prefix_checks']
 result=analyze(records);result.update(protocol=protocol,prefix_checks=checks)
 save(out/'report.json',result)
 market={'up':'상승','down':'하락','mixed':'혼재'}
 def pct(v):return '—' if v is None else f'{v*100:+.2f}%'
 lines=['# Swing v2.1 선정 진단 보고서','','선정 기준을 v2 결과 확인 후 수정한 탐색적 재분석입니다. 독립 검증이나 운영 채택 결과가 아닙니다.','20거래일 주 평가 · 왕복 비용 0.25% 차감. 무거래 연도는 실패가 아니라 미평가입니다. 연 5건 이상인 연도 3개 이상을 요구합니다.','',f'미래참조 점검 {checks}회 통과.','','## 연도별 재선정 절차의 후속 성과','','| 시장 | 평가 연도 | 과거 자료에서 선정 | 완료 | 성공률 | 평균 수익 | 같은 해 기준선 |','|---|---:|---|---:|---:|---:|---:|']
 for row in result['walk_forward']:
  z=row['evaluation'];lines.append(f"| {market[row['regime']]} | {row['evaluation_year']} | {row['name']} ({row['selected'] or '없음'}) | {z['completed']} | {pct(z['win_rate'])} | {pct(z['mean_return'])} | {pct(row['baseline']['mean_return'])} |")
 lines+=['','## 시장별 현재 잠정 후보와 탈락 진단','전체 개발 자료에서 산출한 후보이며 위 연도별 후속 성과와 구분합니다. 자료 부족과 성과 미달 사유는 동시에 있을 수 있습니다. 100건/20종목 기준은 낮추지 않았습니다.']
 for section in result['current_shortlist']:
  lines+=['',f"### {market[section['regime']]}: {name(section['selected'])}",section['label'],'','| 후보 조건 | 완료 | 종목 | 평가 연도 | 비용 후 수익 | 기준선 대비 | 상태 및 이유 |','|---|---:|---:|---:|---:|---:|---|']
  for d in section['diagnostics']:
   reasons=' / '.join(d['evidence_reasons']+d['performance_reasons']) or '예약 자료 검증 필요'
   lines.append(f"| {d['name']} ({d['candidate']}) | {d['summary']['completed']} | {d['ticker_count']} | {d['evaluable_years']} | {pct(d['summary']['mean_return'])} | {pct(d['delta_mean_return'])} | {d['status']}: {reasons} |")
 lines+=['','## 연도별 탈락 사유 집계 (중복 사유 포함)']
 for f in result['walk_forward']:lines.append(f"- {market[f['regime']]} {f['evaluation_year']}: "+', '.join(f'{k} {v}개' for k,v in f['rejection_counts'].items()))
 lines+=['','## 한계']+['- '+s for s in result['limitations']]
 (out/'REPORT.md').write_text('\n'.join(lines)+'\n')
 save(out/'report-seal.json',{'files':{str(p.relative_to(out)):sha(p) for p in [out/'report.json',out/'REPORT.md',out/'protocol.json']+sorted((out/'checkpoints').glob('*.json'))}})

def worker(package,out,limit=None):
 out.mkdir(parents=True,exist_ok=True)
 with (out/'worker.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  try:
   fp=fingerprint(package);old=read(out/'protocol.json')
   if old and old['fingerprint']!=fp:raise ValueError('실행 코드나 입력 버전이 달라졌습니다. 기존 결과를 보존하고 새 실행 폴더가 필요합니다.')
   protocol={'version':'swing-v2.1','fingerprint':fp,'design':read(package/'design.json'),'candidate_map':SPEC,'limit_for_test':limit,'reserved_returns':False}
   if old and old.get('limit_for_test')!=limit:raise ValueError('실험 범위가 변경됐습니다.')
   save(out/'protocol.json',protocol)
   state=read(out/'state.json',{});active=state.get('active_seconds',0)
   save(out/'state.json',dict(status='running',progress=0,completed=0,total=0,message='동결 자료 무결성 확인 중',active_seconds=active))
   for name,h in read(package/'data/manifest.json')['files'].items():
    if sha(package/'data'/name)!=h:raise ValueError('자료 손상: '+name)
   sys.path.insert(0,str(package/'rules'))
   cov=read(package/'data/coverage.json');jobs=[r for r in cov if r['role'] not in ('reserved_validation','benchmark')]
   if limit:jobs=jobs[:limit]
   total=sum(r['input_bars'] for r in jobs);done=0;finished=0;start=time.monotonic();initial=0
   for r in jobs:
    if (out/'checkpoints'/f"{r['ticker']}.json").exists():initial+=r['input_bars'];finished+=1
   done=initial
   def update(status_,message):
    elapsed=time.monotonic()-start;rate=(done-initial)/elapsed if elapsed else 0
    save(out/'state.json',dict(status=status_,message=message,progress=100*done/total if total else 100,completed=finished,total=len(jobs),active_seconds=active+elapsed,eta_seconds=(total-done)/rate if rate>0 and status_=='running' else None,report=str(out/'REPORT.md')))
   for r in jobs:
    checkpoint=out/'checkpoints'/f"{r['ticker']}.json"
    if checkpoint.exists():continue
    if (out/'pause').exists():update('paused','저장 완료 · 이어서 실행할 수 있습니다.');return
    update('running',r['ticker']+' · Swing 108개 후보 · 다이버전스 검증 중')
    result=ticker_job(package,package/'data/series'/f"{r['ticker']}.json")
    save(checkpoint,result);done+=r['input_bars'];finished+=1;update('running',r['ticker']+' 저장 완료')
   update('running','보고서 작성 중');report(out,protocol);update('completed','보고서 작성 완료')
  except Exception as e:
   s=read(out/'state.json',{});s.update(status='error',message=str(e));save(out/'state.json',s);traceback.print_exc()

def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['start','pause','status','worker']);p.add_argument('--output',required=True);p.add_argument('--limit',type=int);a=p.parse_args();out=Path(a.output)
 if a.action=='status':print(json.dumps(status(out),ensure_ascii=False))
 elif a.action=='pause':out.mkdir(parents=True,exist_ok=True);(out/'pause').touch()
 elif a.action=='worker':worker(PACKAGE,out,a.limit)
 else:
  out.mkdir(parents=True,exist_ok=True)
  if is_running(out):return
  if status(out)['status']=='completed':return
  (out/'pause').unlink(missing_ok=True)
  with (out/'worker.log').open('a') as log:
   args=[sys.executable,'-B',str(PACKAGE/'lab.py'),'worker','--output',str(out)]
   if a.limit:args+=['--limit',str(a.limit)]
   subprocess.Popen(args,stdout=log,stderr=log,stdin=subprocess.DEVNULL,start_new_session=True)
if __name__=='__main__':main()
