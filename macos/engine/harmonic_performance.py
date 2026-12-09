"""Fixed-rule performance for standalone Harmonics; no alert delivery."""
import hashlib,json,sqlite3
from pathlib import Path
from dataclasses import asdict
from datetime import date,timedelta
NAMES=('harmonics.py','harmonic_math.py','harmonic_signals.py','performance_tracking.py','performance_view.py','replay_features.py')
def hashes(root):return {n:hashlib.sha256((Path(root)/n).read_bytes()).hexdigest() for n in NAMES}
def project(observed,saved,root):
 from harmonic_signals import VERSION
 if not saved or saved.get('hashes')!=hashes(root):return []
 chosen={}
 for r in saved['records']:
  chosen[(r['ticker'],r['session'],r['days'])]=dict(r,provenance='과거 재현')
 for r in observed:
  if r['strategy']=='Harmonics' and r['cohort']=='실시간 누적' and r['rule'].startswith(VERSION+'/'):
   chosen[(r['ticker'],r['session'],r['days'])]=dict(r,provenance='실제 관측')
 return [dict(r,id='integrated|'+r['id'],cohort='현재 전략의 성과',rule='current/Harmonics') for r in chosen.values()]
def build(source,output):
 from engine import Bar
 from harmonics import timeline
 from harmonic_signals import evaluate as signal,VERSION
 from replay_features import indicator_states,market_states
 from performance_tracking import evaluate
 from performance_view import records
 from history_reconcile import sessions_between
 source=Path(source);output=Path(output)
 if output.exists():raise ValueError('Preserve existing report')
 manifest=json.loads((source/'manifest.json').read_text());asof=manifest['asof'];start=manifest['start']
 spy=json.loads((source/'prices/SPY.json').read_text());markets=market_states([Bar(**b) for b in spy['bars'] if b['date']<=asof])
 db=sqlite3.connect(':memory:');db.execute('CREATE TABLE signals(id TEXT,ticker TEXT,session TEXT,strategy TEXT,kind TEXT,cohort TEXT,rule TEXT,payload TEXT,outcome TEXT)')
 coverage=[];prices={}
 for ticker in manifest['universe']:
  raw=(source/'prices'/f'{ticker}.json').read_bytes();prices[ticker]=hashlib.sha256(raw).hexdigest()
  bars=[Bar(**b) for b in json.loads(raw)['bars'] if b['date']<=asof]
  if tuple(b.date for b in bars)!=sessions_between(bars[0].date,asof):raise ValueError('Missing sessions: '+ticker)
  history=timeline(bars);features=indicator_states(bars)
  cal=list(sessions_between(bars[0].date,(date.fromisoformat(asof)+timedelta(days=65)).isoformat()));offset={d:i for i,d in enumerate(cal)};count=0
  for i,b in enumerate(bars):
   if b.date<start or i<200:continue
   h=signal(dict(status='valid',**history[i]),b.date)
   if h['status']!='BUY_CANDIDATE':continue
   # Verify causal confirmation against an actual truncated history.
   assert timeline(bars[:i+1])[-1]==history[i]
   payload=dict(close=b.close,horizons=[2,10,20],source={'harmonic_signal':h,'supplemental':features[i]},market=markets.get(b.date,{}))
   j=offset[b.date];outcome=evaluate(payload,[asdict(x) for x in bars[i+1:i+25]],cal[j+1:j+25],asof)
   db.execute('INSERT INTO signals VALUES (?,?,?,?,?,?,?,?,?)',(f'harmonic|{ticker}|{b.date}',ticker,b.date,'Harmonics','BUY_CANDIDATE','backtest',VERSION,json.dumps(payload),json.dumps(outcome)));count+=1
  coverage.append({'ticker':ticker,'signals':count});print(ticker,count,flush=True)
 output.parent.mkdir(parents=True,exist_ok=True)
 output.write_text(json.dumps(dict(asof=asof,start=start,universe=manifest['universe'],hashes=hashes(Path(__file__).parent),price_hashes=prices,coverage=coverage,records=records(db)),ensure_ascii=False))
if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--output',required=True);a=p.parse_args();build(a.source,a.output)
