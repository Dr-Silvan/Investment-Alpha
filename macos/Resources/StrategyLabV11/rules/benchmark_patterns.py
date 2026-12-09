"""Descriptive agreement with synthetic labels, never a profitability/backtest score.
Synthetic supplied VWAP lines are used as given, not recalculated by Pine engine.
"""
import argparse,json
from pathlib import Path
from datetime import date,timedelta
from dataclasses import asdict
from engine import Bar,State
from signals import evaluate,Rules

def replay(case):
    bars=[];states=[]
    for i,b in enumerate(case['bars']):
        d=(date(2025,1,1)+timedelta(days=i)).isoformat()
        bars.append(Bar(d,b['o'],b['h'],b['l'],b['c'],1000))
        states.append(State(d,b['c'],1000,b['v'],1,False,'2024-12-01',95,'HL',105,95,1,0,b['v']*1000,1000,94))
    return evaluate(bars,states,Rules(atr_exit_enabled=False))

def benchmark(manifest,labels,review):
    outcomes=[];decisions=[]
    for case in manifest['cases']:
        label=labels['results'][str(case['id'])];old_buy=label[2]
        # Keep old 80-case labels and later explicit explanations separate.
        prediction=replay(case)
        earliest=next((i-3 for i,e in enumerate(prediction) if i>3 and e['event']=='BUY_CANDIDATE'),0)
        outcomes.append(dict(id=case['id'],label=old_buy,predicted=earliest,exact=earliest==old_buy))
        for day,choice in enumerate(label[1],1):
            event=prediction[day+3]['event'];isbuy=event=='BUY_CANDIDATE';truth=choice=='buy'
            decisions.append(dict(id=case['id'],day=day,label=choice,prediction=event,match=isbuy==truth))
    check=[]
    byid={x['id']:x for x in manifest['cases']}
    for x in review:
        r=replay(byid[x['sourceId']]);day=x['target'];e=r[day+3]
        first=next((i-3 for i,t in enumerate(r) if i>3 and t['event']=='BUY_CANDIDATE'),0)
        check.append(dict(**x,predicted=first,target_event=e['event'],exact=first==day))
    return dict(status='DESCRIPTIVE_DEVELOPMENT_SET_ONLY',rules=asdict(Rules(atr_exit_enabled=False)),
                cases=len(outcomes),case_exact=sum(x['exact'] for x in outcomes),
                observed_decisions=len(decisions),decision_matches=sum(x['match'] for x in decisions),
                false_buy=sum(x['label']=='wait' and x['prediction']=='BUY_CANDIDATE' for x in decisions),
                missed_buy=sum(x['label']=='buy' and x['prediction']!='BUY_CANDIDATE' for x in decisions),
                review=check,cases_detail=outcomes,decisions_detail=decisions,
                limitations=['10 base paths, not 80 independent market patterns',
                             '80 original labels retained; later 6 explanations separately checked',
                             'Review examples informed rule construction; not held-out validation',
                             'Synthetic short paths: ATR exit disabled explicitly; lifecycle assessed separately on market history',
                             'Below-VWAP branches are development hypotheses, not validated strategy'])
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('manifest',type=Path);p.add_argument('labels',type=Path);p.add_argument('--output',type=Path,default=Path('data/pattern_benchmark_v4_shape_only.json'));a=p.parse_args()
    review=[dict(id=i+1,sourceId=s,target=d,judgment='buy') for i,(s,d) in enumerate([(47,3),(52,1),(49,2),(62,3),(76,1),(16,2)])]
    result=benchmark(json.loads(a.manifest.read_text()),json.loads(a.labels.read_text()),review)
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print({k:result[k] for k in ['cases','case_exact','observed_decisions','decision_matches','false_buy','missed_buy']})
    print('Review',result['review'])
