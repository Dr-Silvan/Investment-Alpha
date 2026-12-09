import argparse,fcntl,hashlib,json,os,subprocess,sys,time,traceback
from pathlib import Path
PACKAGE=Path(__file__).resolve().parent
def read(p,default=None):
 try:return json.loads(p.read_text())
 except FileNotFoundError:return default

def save(p,obj):
 p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(obj,ensure_ascii=False));tmp.replace(p)

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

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

def worker(package,out,limit=None):
 from analysis import fold,report,markdown
 out.mkdir(parents=True,exist_ok=True)
 with (out/'worker.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  try:
   root=Path.home()/'Library/Application Support/PulseDesk/research/stat-model-v1'
   seal=read(root/'report-seal.json')
   if not seal:raise ValueError('먼저 v1 보고서를 완료해주세요')
   for name,h in seal['files'].items():
    if sha(root/name)!=h:raise ValueError('v1 원본 무결성 오류')
   inputs=sorted((root/'checkpoints').glob('*.json'))
   if any(str(p.relative_to(root)) not in seal['files'] for p in inputs):raise ValueError('봉인되지 않은 자료')
   fp=hashlib.sha256(''.join(sha(p) for p in sorted(package.glob('*.py'))+[package/'PROTOCOL.md',root/'report-seal.json']).encode()).hexdigest()
   old=read(out/'protocol.json')
   if old and old['fingerprint']!=fp:raise ValueError('코드/자료 변경: 새 실행 폴더가 필요합니다')
   save(out/'protocol.json',dict(fingerprint=fp,source=str(root),protocol=(package/'PROTOCOL.md').read_text()))
   start=time.monotonic();done=0;total=len(inputs)+6
   def update(state,message):
    elapsed=time.monotonic()-start
    save(out/'state.json',dict(status=state,message=message,progress=100*done/total,completed=done,total=total,eta_seconds=elapsed/max(done,1)*(total-done) if done else None,active_seconds=elapsed))
   dataset=[];update('running','봉인된 기존 모델 입력을 준비합니다')
   for source in inputs:
    if (out/'pause').exists():update('paused','저장 완료 · 재개 가능');return
    target=out/'checkpoints'/source.name
    if not target.exists():
     examples=read(source)
     import math
     for r in examples:
      if not math.isfinite(r['down']):raise ValueError('하락폭 누락')
      r['risk_y']=int(r['down']<=-.05)
     save(target,examples)
    dataset+=read(target);done+=1;update('running',source.stem+' 자료 준비 완료')
   folds=[]
   for year in range(2021,2027):
    if (out/'pause').exists():update('paused','연도별 저장 완료 · 재개 가능');return
    target=out/'folds'/f'{year}.json'
    if not target.exists():
     update('running',f'{year}년 상승·하락 모델 학습 및 검증')
     save(target,fold(dataset,year))
    folds.append(read(target));done+=1;update('running',f'{year}년 저장 완료')
   result=report(folds);save(out/'report.json',result)
   (out/'REPORT.md').write_text(markdown(result))
   save(out/'report-seal.json',{'files':{str(p.relative_to(out)):sha(p) for p in [out/'REPORT.md',out/'report.json',out/'protocol.json']+list((out/'folds').glob('*.json'))+list((out/'checkpoints').glob('*.json'))}})
   update('completed','상승 기회·하락 위험 비교 보고서 완성')
  except Exception as e:
   state=read(out/'state.json',{});state.update(status='error',message=str(e));save(out/'state.json',state);traceback.print_exc()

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
