"""Measure distance only; no lifecycle cancellation or alert delivery.
ATR uses Wilder RMA(14); BB uses population stdev of close and SMA(20).
"""
from collections import deque
from statistics import mean,pstdev
import json
from pathlib import Path
from engine import Bar,calculate

def indicators(bars,atr_length=14,bb_length=20):
    if atr_length<1 or bb_length<2:raise ValueError('Invalid lengths')
    result=[];seed=[];atr=None;closes=deque(maxlen=bb_length);previous=None
    for b in bars:
        tr=b.high-b.low if previous is None else max(b.high-b.low,abs(b.high-previous),abs(b.low-previous))
        if atr is None:
            seed.append(tr)
            if len(seed)==atr_length:atr=mean(seed)
        else:atr=(atr*(atr_length-1)+tr)/atr_length
        closes.append(b.close)
        basis=mean(closes) if len(closes)==bb_length else None
        sd=pstdev(closes) if basis is not None else None
        result.append(dict(date=b.date,atr14=atr,bb_basis=basis,bb_upper=basis+2*sd if basis is not None else None,
            bb_lower=basis-2*sd if basis is not None else None))
        previous=b.close
    return result

if __name__=='__main__':
    audit=json.loads(Path('data/history_audit/audit.json').read_text());cache={};rows=[]
    for c in audit['candidates']:
        t=c['ticker']
        if t not in cache:
            b=[Bar(**x) for x in json.loads(Path(f'data/watchlist/history/{t}.json').read_text())['bars']]
            cache[t]=(b,calculate(b),indicators(b))
        b,s,m=cache[t];bydate={x.date:i for i,x in enumerate(b)}
        begin=bydate[c['observation_started']];end=bydate[c['date']];start_atr=m[begin]['atr14']
        path=[]
        for j in range(begin,end+1):
            atr=m[j]['atr14'];v=s[j].vwap
            if atr is None or atr<=0 or v is None:continue
            path.append(dict(date=b[j].date,atr_units=(b[j].close-v)/atr,
                frozen_atr_units=(b[j].close-v)/start_atr if start_atr else None))
        if not path:continue
        row=dict(ticker=t,date=c['date'],age=c['observation_age'],
            candidate_atr_units=path[-1]['atr_units'],max_up_atr=max(x['atr_units'] for x in path),
            max_down_atr=-min(x['atr_units'] for x in path),
            max_abs_frozen_atr=max(abs(x['frozen_atr_units']) for x in path if x['frozen_atr_units'] is not None),
            first_2atr_breach=next((x['date'] for x in path if abs(x['atr_units'])>2),None),
            atr14=m[end]['atr14'],bb_lower=m[end]['bb_lower'],bb_upper=m[end]['bb_upper'])
        rows.append(row)
    Path('data/history_audit/distance_diagnostics.json').write_text(json.dumps({'status':'MEASUREMENTS_ONLY_NO_RULE_CHANGE',
        'threshold_2atr':'illustration only, not user-approved or fitted','rows':rows},indent=2))
    for x in rows:
        if x['age']>20:print(x)
    print('measured',len(rows),'candidate observations; hypothetical 2ATR breach during observation',sum(x['first_2atr_breach'] is not None for x in rows))
