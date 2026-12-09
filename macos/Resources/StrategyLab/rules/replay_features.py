"""Causal historical filter states. Uses live definitions; never optimizes thresholds."""
from dataclasses import asdict
from supplemental import series
from supplemental_v2 import direction, VERSION as EVIDENCE_VERSION
from harmonics import timeline
from market_model import describe_component
from history_reconcile import sessions_between

VERSION='replay-filters-v1'

def indicator_states(bars):
    s=series(bars);harmonic=timeline(bars);result=[]
    # Volume-dependent indicators restart after every zero-volume observation.
    starts=[0]+[i+1 for i,b in enumerate(bars) if b.volume<=0]
    volume={}
    for a,z in zip(starts,starts[1:]+[len(bars)]):
        segment=bars[a:z];vs=series(segment) if segment else {}
        for j in range(len(segment)):volume[a+j]=(j,vs,segment)
    for i,b in enumerate(bars):
        items=[]
        for name in ('RSI','Stochastic','MACD','CMF','OBV','Harmonics'):
            item=dict(name=name,status='missing',state=None,values={})
            if i<199:items.append(item);continue
            if name=='Harmonics':
                item.update(status='valid',state=harmonic[i]['state']);items.append(item);continue
            j,src,data=(i,s,bars) if name not in ('CMF','OBV') else volume[i]
            if name in ('CMF','OBV') and (j<20 or b.volume<=0):items.append(item);continue
            x,previous=src[name][j],src[name][j-1]
            item['values']={'current':x,'previous':previous}
            if x is None or previous is None:items.append(item);continue
            if name=='CMF' and any(data[k].low>data[k-1].high or data[k].high<data[k-1].low for k in range(max(1,j+1-21),j+1)):
                items.append(item);continue
            if name=='RSI':state=direction(x-50)
            elif name=='Stochastic':
                d=src['D'][j]
                if d is None or src['D'][j-1] is None:items.append(item);continue
                state=direction(x-d)
            elif name=='MACD':state=direction(x-src['MACD_signal'][j])
            elif name=='CMF':state=direction(x)
            else:
                line,old=src['OBV_ema'][j],src['OBV_ema'][j-1]
                state='bullish' if x>line and line>old else 'bearish' if x<line and line<old else 'neutral'
            item.update(status='valid',state=state);items.append(item)
        result.append(dict(indicators=items,rules_version=EVIDENCE_VERSION,filter_version=VERSION,session=b.date))
    return result

def market_states(bars):
    rows=[asdict(b) for b in bars];result={}
    if not bars:return result
    calendar=sessions_between(bars[0].date,bars[-1].date)
    positions={d:i for i,d in enumerate(calendar)}
    # Match production's 325-session window and first-value EMA seed exactly.
    for i,b in enumerate(bars):
        if i<324:continue
        window=rows[i-324:i+1]
        a=positions.get(window[0]['date']);z=positions.get(b.date)
        if a is None or z is None or tuple(x['date'] for x in window)!=calendar[a:z+1]:continue
        price=describe_component('SPX',dict(status='provisional',rows=window,provider='SPY historical price proxy',universe='SPY'))
        result[b.date]=dict(session=b.date,components={'SPX':price},origin='historical_proxy_reconstruction',filter_version=VERSION)
    return result
