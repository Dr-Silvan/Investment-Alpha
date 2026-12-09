"""Forward-only shadow record. Never adds, removes or sends an operating signal."""
import json
from pathlib import Path
from datetime import datetime,timezone
VERSION='discount200-recovery-shadow-v1'
def recovery(bars,discount):
 pending=None;previous=False;result=None
 for i,b in enumerate(bars):
  current=any(e.get('period')==200 and e.get('kind','BUY_CANDIDATE')=='BUY_CANDIDATE' for e in discount[i].get('events',[]))
  if current and not previous:pending={'index':i,'session':b.date,'used':False}
  previous=current;result=None
  if pending and 0<i-pending['index']<=5 and not pending['used'] and b.close>bars[i-1].high:
   result={'setup_session':pending['session'],'confirmation_session':b.date,'close':b.close,'prior_high':bars[i-1].high,'elapsed_sessions':i-pending['index']};pending['used']=True
  if pending and i-pending['index']>=5:pending=None
 return result

def regime(bars,session):
 if len(bars)<220 or bars[-1].date!=session:return 'unknown'
 from history_reconcile import sessions_between
 if [b.date for b in bars[-220:]]!=list(sessions_between(bars[-220].date,session)):return 'unknown'
 ma=sum(b.close for b in bars[-200:])/200;old=sum(b.close for b in bars[-220:-20])/200
 return 'up' if bars[-1].close>ma and ma>old else 'down' if bars[-1].close<ma and ma<old else 'mixed'

def record(report,out,refresh):
 from engine import Bar
 from fetch_history import fetch
 from dataclasses import asdict
 from discount_signals import evaluate
 session=report['newest_peer_date'];root=Path(out)/'priority_observations';root.mkdir(parents=True,exist_ok=True)
 result={'version':VERSION,'session':session,'recorded_utc':datetime.now(timezone.utc).isoformat(),'mode':'shadow_only','market':'unknown','observations':[],'errors':{}}
 try:
  cache=root/'SPY.json'
  if refresh:
   _,spy,metadata=fetch('SPY',through_session=session)
   tmp=cache.with_suffix('.tmp');tmp.write_text(json.dumps({'bars':[asdict(b) for b in spy],'metadata':metadata}));tmp.replace(cache)
  else:spy=[Bar(**b) for b in json.loads(cache.read_text())['bars']]
  result['market']=regime(spy,session)
 except Exception as e:result['errors']['market']=type(e).__name__+': '+str(e)
 for row in report['results']:
  try:
   saved=json.loads((Path(out)/'history'/(row['ticker']+'.json')).read_text());bars=[Bar(**b) for b in saved['bars']]
   if bars[-1].date!=session or row['date']!=session:raise ValueError('session mismatch')
   from history_reconcile import sessions_between
   if [b.date for b in bars]!=list(sessions_between(bars[0].date,session)):raise ValueError('history gap')
   event=recovery(bars,evaluate(bars))
   status='priority_review' if event and result['market'] in ('down','mixed') else 'market_unconfirmed' if event and result['market']=='unknown' else 'outside_market' if event else 'no_recovery'
   item={'ticker':row['ticker'],'status':status,'evidence':event};result['observations'].append(item);row['priority_observation']=item
  except Exception as e:result['errors'][row['ticker']]=type(e).__name__+': '+str(e)
 target=root/(session+'.json')
 # Preserve each observation revision; latest is an atomic pointer, never erase history.
 revision=root/(session+'-'+datetime.now(timezone.utc).strftime('%H%M%S%f')+'.json');revision.write_text(json.dumps(result,ensure_ascii=False,indent=2))
 tmp=target.with_suffix('.tmp');tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2));tmp.replace(target)
 return result
