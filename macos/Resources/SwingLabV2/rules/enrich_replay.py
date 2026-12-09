"""Create a new immutable filter-enriched research run from an existing replay."""
from pathlib import Path
import sqlite3,json,shutil,hashlib,argparse
from engine import Bar
from replay_features import indicator_states,market_states,VERSION
from supplemental_v2 import analyze
from performance_view import records
from performance_tracking import evaluate
from history_reconcile import sessions_between
from datetime import date,timedelta
from dataclasses import asdict

def enrich(source,history,output):
    source,history,output=map(Path,(source,history,output))
    if output.exists():raise ValueError('Output exists; preserve previous run')
    manifest=json.loads((source/'manifest.json').read_text());asof=manifest['asof']
    if not manifest['complete']:raise ValueError('Incomplete base replay')
    shutil.copytree(source,output)
    (output/'summary.json').unlink(missing_ok=True)
    manifest['complete']=False
    (output/'manifest.json').write_text(json.dumps(manifest))
    spy_raw=(history/'SPY.json').read_bytes();spy=[Bar(**b) for b in json.loads(spy_raw)['bars'] if b['date']<=asof]
    markets=market_states(spy);bench={b.date:b for b in spy}
    (output/'prices/SPY.json').write_bytes(spy_raw)
    evidence_hashes={}
    for name in ('replay_features.py','enrich_replay.py','supplemental_v2.py','market_model.py','harmonics.py','performance_view.py'):
        raw=(Path(__file__).parent/name).read_bytes();(output/'rules'/name).write_bytes(raw);evidence_hashes[name]=hashlib.sha256(raw).hexdigest()
    checks=0
    with sqlite3.connect(output/'replay.sqlite3') as db:
        for ticker in manifest['universe']:
            bars=[Bar(**b) for b in json.loads((output/'prices'/f'{ticker}.json').read_text())['bars'] if b['date']<=asof]
            features=indicator_states(bars);by={b.date:i for i,b in enumerate(bars)}
            calendar=list(sessions_between(bars[0].date,(date.fromisoformat(asof)+timedelta(days=50)).isoformat()))
            offsets={d:i for i,d in enumerate(calendar)}
            first=next(i for i,b in enumerate(bars) if b.date>=manifest['start'])
            for i in sorted(set((first,(first+len(bars)-1)//2,len(bars)-1))):
                actual=analyze(bars[:i+1],asof=bars[i].date)
                for expected,got in zip(actual['indicators'],features[i]['indicators']):
                    for k in ('name','status','state'):assert expected.get(k)==got.get(k),(ticker,bars[i].date,k,expected,got)
                    if expected['name']=='RSI':assert expected['values'].get('current')==got['values'].get('current')
                checks+=1
            for identity,session,payload,outcome,strategy in db.execute('SELECT id,session,payload,outcome,strategy FROM signals WHERE ticker=?',(ticker,)).fetchall():
                p=json.loads(payload);o=json.loads(outcome)
                if strategy.startswith('Discount'):
                    p['horizons']=[2,10,20]
                    i=by[session];j=offsets[session]
                    o=evaluate(p,[asdict(b) for b in bars[i+1:i+25]],calendar[j+1:j+25],asof)
                p['source']['supplemental']=features[by[session]];p['market']=markets.get(session,{})
                p['filter_version']=VERSION
                entry=o.get('entry') or {}
                if entry.get('method')=='open_at_or_below_limit' and entry['date'] in bench:
                    for r in o.get('results',[]):
                        if r['end'] in bench:
                            r['market_return']=bench[r['end']].close/bench[entry['date']].open-1
                            r['excess_return']=r['return']-r['market_return']
                db.execute('UPDATE signals SET payload=?,outcome=? WHERE id=?',(json.dumps(p),json.dumps(o),identity))
            db.commit();print(ticker,'filters verified',flush=True)
        projected=records(db)
    manifest['complete']=True;manifest['filter_version']=VERSION;manifest['filter_code_hashes']=evidence_hashes;manifest['filter_prefix_checks']=checks
    manifest['market_proxy']=dict(symbol='SPY',sha256=hashlib.sha256(spy_raw).hexdigest(),sessions=len(markets),availability='retrospective_not_proven_point_in_time')
    manifest['limitations']=[x for x in manifest['limitations'] if x!='Market and uncomputed supplemental filters remain unknown']+['Market direction is SPY proxy, not full market regime; historical VIX/PCR/breadth not reconstructed']
    (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
    (output/'summary.json').write_text(json.dumps({'asof':asof,'records':projected},ensure_ascii=False))
    return manifest
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',required=True);p.add_argument('--history',required=True);p.add_argument('--output',required=True);a=p.parse_args();enrich(a.source,a.history,a.output)
