"""Stage-matched descriptive outcomes; separate from all operating rules.

Only recorded-event anchored episodes are eligible. One first observed occurrence
per episode/exact stage/horizon; a jump to 3 does not invent observations at 2.
"""
from .core import digest
from .overlay import POLICY

VERSION='stage-performance-v1'

def collect(ticker, rows, bars, cost_bps=10):
    positions={b.date:i for i,b in enumerate(bars)}
    seen=set(); result=[]
    for row in rows:
        for doc in row['strategy_documents']:
            state=doc['stage']; episode=state.get('episode'); stage=state['stage']
            if not episode or not state.get('original_event_id') or state['lifecycle'] not in ('Touched','Active'):
                continue
            key=(episode,stage)
            if key in seen:continue
            seen.add(key)
            i=positions[row['session']]; sid=state['strategy_id']
            for days in (2,10,20,21):
                entry=bars[i+1] if i+1<len(bars) else None
                end=i+1+days; exitbar=bars[end] if end<len(bars) else None
                valid=entry is not None and entry.open>0
                complete=valid and exitbar is not None
                price=entry.open*(1+cost_bps/10000) if valid else None
                window=bars[i+1:end+1] if complete else []
                result.append(dict(id=digest([VERSION,ticker,*key,days]),ticker=ticker,session=row['session'],
                    strategy=sid,stage=stage,episode=episode,original_event_id=state['original_event_id'],
                    policy=POLICY,config_hash=row['config_hash'],layer='',kind='Stage',cohort='Stage',rule=POLICY,
                    days=days,status='complete' if complete else 'pending',features={},
                    returnValue=exitbar.close*(1-cost_bps/10000)/price-1 if complete else None,
                    maxGain=max(b.high for b in window)/price-1 if complete else None,
                    maxLoss=min(b.low for b in window)/price-1 if complete else None,excess=None,
                    provenance='기록 연결 재현',entryDate=entry.date if valid else None,entryPrice=price,
                    exitDate=exitbar.date if complete else None,entryMethod='다음 거래일 시가',reason='',
                    episodeEnd=exitbar.date if complete else '9999-12-31'))
    return result
