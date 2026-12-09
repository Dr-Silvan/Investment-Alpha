"""Offline resumable experiment. Atomic ticker checkpoints; no network or live imports."""
import argparse,fcntl,hashlib,json,os,subprocess,sys,time,traceback,statistics
from pathlib import Path
from datetime import date,timedelta
from collections import Counter,defaultdict
from dataclasses import asdict
from opportunity import measure,analyze
SPEC={}

PACKAGE=Path(__file__).resolve().parent

def read(p,default=None):
 try:return json.loads(p.read_text())
 except FileNotFoundError:return default

def save(p,obj):
 p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False));tmp.replace(p)

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def inputs(package):
 root=Path.home()/'Library/Application Support/PulseDesk/research'
 return [root/'experiment-v1',root/'swing-v2.1']
def data_root(package):return package.parent/'SwingLabV21/data'
def fingerprint(package):
 files=sorted((package.parent/'SwingLabV21/rules').glob('*.py'))+[package/'lab.py',package/'opportunity.py',package/'robustness.py',data_root(package)/'manifest.json']
 for source in inputs(package):
  seal=read(source/'report-seal.json')
  if not seal:raise ValueError('기존 완료 보고서가 필요합니다: '+str(source))
  for name,h in seal['files'].items():
   if sha(source/name)!=h:raise ValueError('기존 보고서 무결성 불일치: '+name)
  files.append(source/'report-seal.json')
 return hashlib.sha256(''.join(sha(p) for p in files).encode()).hexdigest()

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
 from functools import lru_cache
 sys.path.insert(0,str(package.parent/'SwingLabV21/rules'))
 from history_reconcile import sessions_between
 obj=read(path);records=[]
 segments={x['segment_id']:x['bars'] for x in obj['segments']}
 seen=set()
 calendar=list(sessions_between(obj['segments'][0]['bars'][0]['date'],'2027-01-15'));calendar_index={d:i for i,d in enumerate(calendar)}
 regimes={}
 for seg in read(data_root(package)/'series/SPY.json')['segments']:
  bs=seg['bars'];ma=[sum(x['close'] for x in bs[i-199:i+1])/200 if i>=199 else None for i in range(len(bs))]
  for i in range(219,len(bs)):
   regimes[bs[i]['date']]='up' if bs[i]['close']>ma[i] and ma[i]>ma[i-20] else 'down' if bs[i]['close']<ma[i] and ma[i]<ma[i-20] else 'mixed'
 for source in inputs(package):
  item=read(source/'checkpoints'/path.name)
  if item is None:raise ValueError('완료 기록 누락: '+str(source/path.name))
  for original in item['records']:
   # SW000 duplicates B-S; keep the original baseline once.
   if original['variant']=='SW000':continue
   row=dict(original)
   row.setdefault('regime',regimes.get(row['session'],'unknown'))
   end_index=calendar_index[row['entry']['date']]+row['horizon'] if row.get('entry') else calendar_index[row['session']]+2
   row.setdefault('reserved_until',calendar[end_index])
   key=(row['variant'],row['family'],row['horizon'],row['session'])
   if key in seen:raise ValueError('Duplicate input observation')
   seen.add(key)
   row['opportunity']=measure(row,segments[row['segment']]);records.append(row)
 return dict(ticker=obj['ticker'],role=obj['role'],records=records)

def report(out,protocol):
 records=[]
 for p in sorted((out/'checkpoints').glob('*.json')):records.extend(read(p)['records'])
 result={'protocol':protocol,'groups':analyze(records)};save(out/'report.json',result)
 def pct(v):return '—' if v is None else f'{v*100:.2f}%'
 lines=['# 상승 기회 분석 v1','','기존 매수 후보와 체결 기록을 재사용. 운영 전략 변경 없음. 목표 도달률은 매매 승률이 아닙니다.',
 '체결일 0일, Discount/Swing 2·10·20거래일, Laser21. 전체 기간은 동결 자료 기준. 중복 보유는 시장 분류 전에 제외합니다.',
 '고정 기간 수익은 왕복 0.25%p 차감. 상승 목표 +3/+5/+10%는 비용 전 가격 도달 기준이며 매도 체결을 가정하지 않습니다.',
 '장중 지정가 진입일 고가는 진입 전일 수 있어 확정/가능 범위를 분리합니다. 도달 당일 저점의 선후관계는 하락폭 범위로 표시합니다.',
 '기간 미완료·품질 공백은 도달률 분모에서 제외하되 JSON에 상태별 보존. 미도달 성과는 확정 미도달 사례만 사용합니다.',
 '개발/기존 관심 종목 분리. 예약 검증 제외. 현재 구성종목 생존편향과 개발자료 재사용이 남아 있습니다.',
 '종목 수는 독립 시장 사건 수가 아닙니다. report.json에 연도별·종목별 상세와 불확실 건수가 있습니다.','','|집합 · 전략 · 기간 · 시장|완료|순수익|최대 상승 평균(확정)|최대 하락 평균|목표|도달률 범위|도달일 중앙값|도달 전 하락 중앙값 범위|미도달 순수익|','|---|---:|---:|---:|---:|---:|---|---:|---|---:|']
 for g in result['groups']:
  z=g['summary']
  for target,t in z['targets'].items():
   lines.append('|'+ ' · '.join(map(str,g['key']))+f"|{z['completed']}|{pct(z['net_mean_return'])}|{pct(z['mean_max_up_confirmed'])}|{pct(z['mean_max_down'])}|{pct(float(target))}|{pct(t['hit_rate_lower'])} ~ {pct(t['hit_rate_upper'])}|{t['median_days_confirmed']}|{pct(t['median_drawdown_before_lower'])} ~ {pct(t['median_drawdown_before_upper'])}|{pct(t['not_hit_net_mean_return'])}|")
 (out/'REPORT.md').write_text('\n'.join(lines))
 save(out/'report-seal.json',{'files':{str(p.relative_to(out)):sha(p) for p in [out/'REPORT.md',out/'report.json',out/'protocol.json']+sorted((out/'checkpoints').glob('*.json'))}})

def worker(package,out,limit=None):
 out.mkdir(parents=True,exist_ok=True)
 with (out/'worker.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  try:
   fp=fingerprint(package);old=read(out/'protocol.json')
   if old and old['fingerprint']!=fp:raise ValueError('실행 코드나 입력 버전이 달라졌습니다. 기존 결과를 보존하고 새 실행 폴더가 필요합니다.')
   protocol={'version':'opportunity-v1','fingerprint':fp,'targets':[.03,.05,.10],'sources':[str(p) for p in inputs(package)],'limit_for_test':limit,'reserved_returns':False}
   if old and old.get('limit_for_test')!=limit:raise ValueError('실험 범위가 변경됐습니다.')
   save(out/'protocol.json',protocol)
   state=read(out/'state.json',{});active=state.get('active_seconds',0)
   save(out/'state.json',dict(status='running',progress=0,completed=0,total=0,message='동결 자료 무결성 확인 중',active_seconds=active))
   for name,h in read(data_root(package)/'manifest.json')['files'].items():
    if sha(data_root(package)/name)!=h:raise ValueError('자료 손상: '+name)
   # No operational engine imports
   cov=read(data_root(package)/'coverage.json');jobs=[r for r in cov if r['role'] not in ('reserved_validation','benchmark')]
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
    update('running',r['ticker']+' · 상승 기회와 도달 전 하락 분석 중')
    result=ticker_job(package,data_root(package)/'series'/f"{r['ticker']}.json")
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
