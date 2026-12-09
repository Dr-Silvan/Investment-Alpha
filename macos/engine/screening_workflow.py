"""Durable, user-triggered screening analysis. No notification delivery."""
import json,os,sys,subprocess,fcntl
from pathlib import Path
from datetime import datetime,timezone
import control_store as store

def path(root):return Path(root)/'data/watchlist/screening-workflow.json'
def read(root):
 try:return json.loads(path(root).read_text())
 except (FileNotFoundError,ValueError):return {}
def write(root,state):
 p=path(root);p.parent.mkdir(parents=True,exist_ok=True);tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(state,ensure_ascii=False));tmp.replace(p)
def status(root):
 s=read(root)
 if s.get('status')=='running':
  try:os.kill(s.get('pid',0),0)
  except ProcessLookupError:s['status']='interrupted';s['message']='작업이 중단되었습니다. 이어서 분석을 누르세요.'
 return s

def start(root):
 root=Path(root);lock=path(root).with_suffix('.lock');lock.parent.mkdir(parents=True,exist_ok=True)
 with lock.open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX)
  old=status(root)
  if old.get('status')=='running':return dict(ok=True,message='목록 분석이 이미 진행 중입니다.')
  tickers=store.active_tickers(root)
  if not tickers:raise ValueError('감시 목록이 비어 있습니다.')
  from watchlist_actions import session
  day=session();resume=old.get('tickers')==tickers and old.get('day')==day and old.get('status') in ('interrupted','failed')
  state=old if resume else dict(tickers=tickers,day=day,completed=[],progress=0)
  state.update(status='starting',message='분석 준비 중',pid=None);write(root,state)
  log=path(root).with_suffix('.log')
  with log.open('a') as out:
   p=subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),str(root)],stdout=out,stderr=out,start_new_session=True)
  state.update(pid=p.pid,status='running');write(root,state)
 return dict(ok=True,message='분석을 시작했습니다. 앱을 닫아도 계속 진행되며 IV장에서 상태를 확인할 수 있습니다.')

def work(root):
 lock=path(root).with_suffix('.lock')
 with lock.open('a') as f:
  fcntl.flock(f,fcntl.LOCK_EX);s=read(root)
 from watchlist_actions import execute
 steps=[('manual-scan','최신 차트·현재 신호 분석'),('performance-register','5년 전략 성과 분석'),('calendar','실적 일정 확인')]
 try:
  for i,(action,label) in enumerate(steps):
   if action in s['completed']:continue
   if store.active_tickers(root)!=s['tickers']:raise ValueError('목록이 변경되었습니다. 현재 목록으로 다시 분석해주세요.')
   s.update(message=label,status='running',progress=i/len(steps));write(root,s)
   if action=='calendar':
    from company_intelligence import refresh_calendar
    result=refresh_calendar(root)
   else:result=execute(action,None,root)
   if not result.get('ok'):raise ValueError(result.get('error','처리 실패'))
   s.setdefault('results',{})[action]=result['message'];s['completed'].append(action) if not result.get('partial') else None;s['progress']=(i+1)/len(steps);write(root,s)
  s.update(status='complete' if len(s['completed'])==3 else 'failed',message='목록 분석 완료 · I장의 재분석 및 전략 성과에 반영했습니다.' if len(s['completed'])==3 else '일부 가격 조회 실패 · 정상 종목은 반영했습니다. 이어서 분석으로 실패 단계를 재시도하세요.')
 except Exception as e:s.update(status='failed',message=str(e))
 write(root,s)
if __name__=='__main__':work(Path(sys.argv[1]))
