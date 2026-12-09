"""Explicit opt-in local replay. Does not read or write operating signal databases."""
import argparse,json
from pathlib import Path
from dataclasses import asdict
from engine import Bar
from history_reconcile import sessions_between
from .core import Config,digest
from .analyzer import replay
from .store import Store


def main():
    p=argparse.ArgumentParser();p.add_argument('--history',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True);p.add_argument('--enable',action='store_true')
    a=p.parse_args()
    if not a.enable:raise SystemExit('Analysis disabled; explicit --enable required')
    a.output.mkdir(parents=True,exist_ok=True)
    db=Store(a.output/'analysis.sqlite3');latest=[];errors={}
    try:
        for path in sorted(a.history.glob('*.json')):
            if path.stem.endswith('_raw'):continue
            try:
                source=json.loads(path.read_text());bars=[Bar(**b) for b in source['bars']]
                cfg=Config(enabled=True)
                rows=replay(path.stem,bars,sessions_between(bars[0].date,bars[-1].date),source['metadata'],cfg)
                input_hash=digest(source)
                for row in rows:
                    compact={k:v for k,v in row.items() if k not in ('chart','general_swings','clusters')}
                    compact['stage']=dict(row['stage'],transitions=[t for t in row['stage']['transitions'] if t['session']==row['session']])
                    compact['data_confidence']={k:v for k,v in row['data_confidence'].items() if k!='source'}
                    db.save(path.stem,row['session'],cfg.fingerprint,{'source_hash':input_hash,'session':row['session']},compact)
                if rows:latest.append(rows[-1])
            except Exception as e:errors[path.stem]=str(e)
        result={'version':'strategy-overlay-2','research_only':True,'items':latest,'errors':errors}
        temp=a.output/'latest.tmp';temp.write_text(json.dumps(result,ensure_ascii=False,allow_nan=False));temp.replace(a.output/'latest.json')
        print(json.dumps({'symbols':len(latest),'errors':errors},ensure_ascii=False))
    finally:db.close()
if __name__=='__main__':main()
