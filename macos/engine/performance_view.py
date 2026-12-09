"""Read model: immutable signal-time features; no retrospective indicator calculation."""
import json, math
from datetime import datetime,timedelta
from history_reconcile import sessions_between

def features(payload):
    source=payload.get('source',{})
    indicators=source.get('supplemental',{}).get('indicators',[])
    states={}; rsi=None
    labels={'bullish':'상승','bearish':'하락','neutral':'중립','conflict':'혼재'}
    for i in indicators:
        if i.get('status')=='valid':
            states[i['name']]=labels.get(i.get('state'),'미확인')
            if i['name']=='RSI':rsi=i.get('values',{}).get('current')
    if rsi is None:rsi=source.get('laser',{}).get('values',{}).get('rsi')
    if rsi is None:
        rsi=next((e['rsi'] for e in source.get('discount',{}).get('events',[]) if e.get('rsi') is not None),None)
    states['RSI구간']=('30 이하' if rsi<=30 else '70 이상' if rsi>=70 else '30 초과·70 미만') if isinstance(rsi,(int,float)) and math.isfinite(rsi) else '미확인'
    m=payload.get('market',{}).get('components',{});spx=m.get('SPX',{})
    states['시장 추세']={'UP':'상승','DOWN':'하락','MIXED':'혼재'}.get(spx.get('state'),'미확인') if spx.get('status') in ('valid','provisional') else '미확인'
    for name in ('Stochastic','MACD','CMF','OBV','Harmonics'):states.setdefault(name,'미확인')
    return states

def records(db):
    output=[]
    bounds=db.execute('SELECT min(session),max(session) FROM signals').fetchone()
    if not bounds[0]:return output
    calendar=list(sessions_between(bounds[0],(datetime.fromisoformat(bounds[1])+timedelta(days=80)).date().isoformat()))
    offsets={day:i for i,day in enumerate(calendar)}
    for identity,ticker,session,strategy,kind,cohort,rule,payload,outcome in db.execute('SELECT * FROM signals ORDER BY session,id'):
        p=json.loads(payload);o=json.loads(outcome)
        family='Discount' if strategy.startswith('Discount') else 'Swing' if strategy.startswith('Swing') else 'Harmonics' if strategy=='Harmonics' else 'Laser'
        entry=o.get('entry') or {}
        for days in p['horizons']:
            result=next((r for r in o.get('results',[]) if r['days']==days),{})
            state='late' if o.get('late_detection') else 'complete' if result else o.get('status','data_pending')
            dates=calendar[offsets[session]:offsets[session]+55]
            entry_index=dates.index(entry['date']) if entry.get('date') in dates else 2
            episode_end=dates[min(entry_index+days,len(dates)-1)] if entry else dates[min(2,len(dates)-1)]
            output.append(dict(id=identity+'|'+str(days),ticker=ticker,session=session,strategy=family,
                layer=strategy.split(' ')[-1] if family=='Discount' else '',kind='매수' if kind=='BUY_CANDIDATE' else '의심',
                cohort={'live':'실시간 누적','backtest':'5년 백테스트'}.get(cohort,'기존 기록 분석'),rule=rule,days=days,status=state,
                features=features(p),returnValue=result.get('return') if state=='complete' else None,
                maxGain=result.get('max_gain') if state=='complete' else None,maxLoss=result.get('max_loss') if state=='complete' else None,
                excess=result.get('excess_return') if state=='complete' else None,
                entryDate=entry.get('date'),entryPrice=entry.get('price'),exitDate=result.get('end'),
                entryMethod=entry.get('method',''),reason=o.get('reason',''),episodeEnd=episode_end))
    return output
