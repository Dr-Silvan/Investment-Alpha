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
 from model import fit,predict,split,summary
 from robustness import nonoverlap
 from statistics import mean
 out.mkdir(parents=True,exist_ok=True)
 with (out/'worker.lock').open('a') as lock:
  try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  except BlockingIOError:return
  try:
   root=Path.home()/'Library/Application Support/PulseDesk/research/opportunity-v1';data=package.parent/'SwingLabV21/data'
   seal=read(root/'report-seal.json')
   for name,h in seal['files'].items():
    if sha(root/name)!=h:raise ValueError('원본 보고서 무결성 오류')
   for name,h in read(data/'manifest.json')['files'].items():
    if sha(data/name)!=h:raise ValueError('자료 무결성 오류')
   fp=hashlib.sha256(''.join(sha(p) for p in sorted(package.glob('*.py'))+sorted((package.parent/'SwingLabV21/rules').glob('*.py'))+[package/'PROTOCOL.md',root/'report-seal.json',data/'manifest.json']).encode()).hexdigest()
   old=read(out/'protocol.json')
   if old and old['fingerprint']!=fp:raise ValueError('자료/코드 변경: 새 실행 폴더가 필요합니다')
   save(out/'protocol.json',{'fingerprint':fp,'protocol':(package/'PROTOCOL.md').read_text(),'source':str(root)})
   start=time.monotonic();done=0;total=134
   def update(status_,message):
    elapsed=time.monotonic()-start
    save(out/'state.json',dict(status=status_,message=message,progress=100*done/total,completed=done,total=total,eta_seconds=elapsed/max(done,1)*(total-done) if done else None,active_seconds=elapsed))
   update('running','기존 신호를 학습 자료로 준비합니다')
   jobs=[x for x in read(data/'coverage.json') if x['role']=='development'];total=len(jobs)+6
   sys.path.insert(0,str(package.parent/'SwingLabV21/rules'));from discount_signals import rsi_series
   from engine import Bar
   dataset=[]
   for job in jobs:
    target=out/'checkpoints'/(job['ticker']+'.json')
    if not target.exists():
     if (out/'pause').exists():update('paused','자료 준비 저장 완료');return
     source=read(root/'checkpoints'/(job['ticker']+'.json'));obj=read(data/'series'/(job['ticker']+'.json'))
     segments={s['segment_id']:s['bars'] for s in obj['segments']};rsis={k:rsi_series([Bar(**{a:v for a,v in b.items() if a!='irregular'}) for b in bs]) for k,bs in segments.items()}
     indices={k:{b['date']:i for i,b in enumerate(bs)} for k,bs in segments.items()};examples=[]
     selected=nonoverlap([r for r in source['records'] if r['variant'] in ('B-D','B-S','B-L') and r['horizon']==(21 if r['family']=='Laser' else 20)])
     for r in selected:
      if r['status']!='completed':continue
      t=r['opportunity']['targets']['0.05']['state']
      if t not in ('hit','not_hit'):continue
      bs=segments[r['segment']];i=indices[r['segment']][r['session']];rsi=rsis[r['segment']][i]
      if i<20 or rsi is None or r['regime']=='unknown':continue
      price=bs[i]['close'];vol=mean(b['volume'] for b in bs[i-20:i])
      if vol<=0:continue
      x=[int(r['family']=='Discount 50'),int(r['family']=='Discount 200'),int(r['family']=='Laser'),int(r['regime']=='up'),int(r['regime']=='down'),price/bs[i-5]['close']-1,price/bs[i-20]['close']-1,mean((b['high']-b['low'])/b['close'] for b in bs[i-13:i+1]),bs[i]['volume']/vol,rsi/100]
      examples.append(dict(ticker=r['ticker'],session=r['session'],end=r['metrics']['end'],group=r['family']+'|'+r['regime'],x=x,y=int(t=='hit'),net=r['metrics']['return']-.0025,down=r['opportunity']['max_down']))
     save(target,examples)
    dataset+=read(target);done+=1;update('running',job['ticker']+' 준비 완료')
   folds=[]
   for year in range(2021,2027):
    target=out/'folds'/f'{year}.json'
    if not target.exists():
     if (out/'pause').exists():update('paused','완료 연도 저장 · 재개 가능');return
     train,test=split(dataset,year);update('running',f'{year}년 시간순 검증')
     if len(train)<200 or min(sum(r['y']==v for r in train) for v in (0,1))<20:save(target,{'year':year,'status':'insufficient','train':len(train),'predictions':[]})
     else:
      model=fit(train);base=mean(r['y'] for r in train);groups={}
      for key in {r['group'] for r in train}:
       a=[r for r in train if r['group']==key];groups[key]=mean(r['y'] for r in a) if len(a)>=20 else base
      def threshold(values):return sorted(values)[int(.7*(len(values)-1))]
      cutoff=threshold([predict(model,r['x']) for r in train]);bc=threshold([groups[r['group']] for r in train]);pred=[]
      for r in test:
       z=dict(r,p=predict(model,r['x']),base=groups.get(r['group'],base));z['selected']=z['p']>=cutoff;z['baseline_selected']=z['base']>=bc;pred.append(z)
      save(target,dict(year=year,status='complete',train=len(train),train_last_outcome=max(r['end'] for r in train),cutoff=cutoff,baseline_cutoff=bc,model=model,predictions=pred))
    folds.append(read(target));done+=1;update('running',f'{year}년 저장 완료')
   predictions=[r for f in folds for r in f['predictions']]
   result={'folds':folds,'all':summary(predictions),'model_selected':summary([r for r in predictions if r['selected']]),'baseline_selected':summary([r for r in predictions if r['baseline_selected']]),'calibration':[]}
   for lo in (0,.2,.4,.6,.8):
    a=[r for r in predictions if lo<=r['p']<(lo+.2 if lo<.8 else 1.01)];result['calibration'].append({'range':[lo,lo+.2],'n':len(a),'predicted':mean(r['p'] for r in a) if a else None,'observed':mean(r['y'] for r in a) if a else None})
   save(out/'report.json',result)
   lines=['# 단순 통계 모델 v1','로지스틱 회귀 · 개발 자료 시간순 재검증 · 운영 미반영','+5% 도달 예측이며 실제 매매 승률이 아닙니다. 예약65는 사용하지 않았습니다. 개발자료는 이미 노출되어 독립 확증이 아닙니다.','학습70백분위 임계값은 연도 시작 전에 고정합니다. 선별 건수가 다르므로 전체 및 기준선 선별과 함께 비교합니다.','|연도|학습|평가|전체 순수익|선별 건수|선별 순수익|','|---|---:|---:|---:|---:|---:|']
   def pct(x):return '—' if x is None else f'{100*x:.2f}%'
   for f in folds:
    a=summary(f['predictions']);b=summary([r for r in f['predictions'] if r['selected']]);lines.append(f"|{f['year']}|{f['train']}|{a['n']}|{pct(a.get('mean_net_return'))}|{b['n']}|{pct(b.get('mean_net_return'))}|")
   lines+=['','JSON에는 확률오차(Brier: 낮을수록 좋음), 보정 구간, 계수/표준화, 연도별 개별예측과 신호량을 저장합니다. 기존 신호를 대체하거나 자동 채택하지 않습니다.']
   (out/'REPORT.md').write_text('\n'.join(lines));save(out/'report-seal.json',{'files':{str(p.relative_to(out)):sha(p) for p in [out/'REPORT.md',out/'report.json',out/'protocol.json']+list((out/'folds').glob('*.json'))+list((out/'checkpoints').glob('*.json'))}});update('completed','통계 모델 보고서 완성')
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
