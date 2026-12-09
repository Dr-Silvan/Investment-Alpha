"""Causal research replay over supplied, contiguous completed daily bars.

No fetching, notifications, orders or writes. Historical outputs are reconstructed,
not representations of what the app actually observed at that time.
"""
from dataclasses import asdict
from engine import calculate
from supplemental import series, divergence
from discount_signals import atr_series
from .core import Config, changes, swings, finite
from signals import evaluate as legacy_evaluate
from discount_signals import evaluate as discount_evaluate
from .adapter import adapt, confluence, adapt_record
from .overlay import observe, trade_plan, assess


def replay(ticker,bars,sessions,metadata,config=Config(),recorded_events=None):
    calculate(bars)
    if [b.date for b in bars]!=list(sessions):
        raise ValueError('missing/unexpected session; refusing to bridge data gap')
    if not bars:return []
    if metadata.get('calendar_completed_through')!=bars[-1].date:
        raise ValueError('completed session not certified')
    values=series(bars);atr200=atr_series(bars,200);states=calculate(bars)
    pivots=swings(bars,config);confirmed=[p for p in pivots if p['status']=='confirmed']
    legacy_signals=legacy_evaluate(bars,states);discounts=discount_evaluate(bars)
    previous={};output=[]
    for i in range(200,len(bars)):
        b=bars[i];prior=bars[i-1];atr=values['ATR'][i-1]
        available=[p for p in confirmed if p['confirmed_session']<b.date]
        secondary=[]
        for name in ('EMA21','SMA200'):
            if finite(values[name][i-1]):
                secondary.append(dict(price=values[name][i-1],source=name,tier='secondary',as_of=prior.date,role='supplemental_reference'))
        for p in available[-12:]:
            secondary.append(dict(price=p['price'],source=p['label'] or p['kind'],tier='secondary',
                as_of=p['confirmed_session'],role='general_swing',swing_id=p['id']))
        sources=adapt(ticker,b.date,legacy_signals[i],states[i],discounts[i])
        # Saved detections are authoritative; reconstruction is an explicit fallback.
        saved={}
        for record in sorted((recorded_events or {}).get(b.date,[]),key=lambda r:r['origin']=='detected'):
            for original in adapt_record(record):
                if original['trigger']:saved[original['strategy_id']]=original
        sources=[saved.pop(s['strategy_id'],s) for s in sources]+list(saved.values())
        facts={}
        for name in ('RSI','CMF','Stochastic','D','MACD','MACD_signal','OBV','OBV_ema'):
            window=list(values[name][:i+1])
            if name in ('OBV','OBV_ema'):
                # Same validity policy as supplemental OBV: hold when volume is missing in the last 21 bars.
                for j in range(max(0,i-5),i+1):
                    if any(bars[k].volume<=0 for k in range(max(0,j-20),j+1)):window[j]=None
            if name=='CMF':
                # Preserve live CMF gap hold and nonpositive-volume validity policy.
                for j in range(max(0,i-5),i+1):
                    if any(bars[k].volume<=0 for k in range(max(0,j-20),j+1)) or any(bars[k].low>bars[k-1].high or bars[k].high<bars[k-1].low for k in range(max(1,j-20),j+1)):
                        window[j]=None
            facts[name]=changes(window)
        divs=recent_divergences(bars,values,i) if i>=len(bars)-60 else []
        documents=[]
        for source in sources:
            sid=source['strategy_id']
            observed=observe(previous.get(sid),source,ticker,i,b.close,atr,config)
            anchor=observed.get('frozen_source',source)
            group=confluence(anchor,secondary+[p for other in sources if other['strategy_id']!=sid for p in other['primary_levels'] if p['validity']=='valid'],atr,b.close,config)
            if not observed.get('episode'):group=dict(status='awaiting_legacy_event',items=[],atr_period=14)
            group['atr_as_of']=prior.date
            observed['analysis_atr_as_of']=prior.date
            trade=trade_plan(source,observed,b.close,config,available)
            observed=assess(observed,source,bars[:i+1],facts,available,trade,config)
            previous[sid]=observed
            if observed['lifecycle']=='Invalidated':trade=trade_plan(source,observed,b.close,config,available)
            documents.append(dict(source_strategy=source,stage=observed,clusters=group,plan=trade,conflicts=(["기존 매수 후보와 보조 분석의 낮은 Stage가 함께 존재합니다. 원본 신호는 유지됩니다."] if source['original_buy_signal'] and observed['stage']<3 else [])))
        # Stable order prefers active source observations, without a composite score.
        documents.sort(key=lambda d:(d['stage']['lifecycle'] not in ('Touched','Active'),
            not d['source_strategy']['original_buy_signal'],d['source_strategy']['strategy_id']))
        selected=documents[0]
        output.append(dict(ticker=ticker,session=b.date,config_version=config.version,config_hash=config.fingerprint,
            origin=selected['source_strategy']['origin'],**selected,strategy_documents=documents,
            indicators=facts,divergences=divs,general_swings=available[-12:],
            coverage={'swing':'reconstructed','discount':'reconstructed','laser':'source_output_required','harmonics':'source_output_required'},
            atr14=values['ATR'][i],atr200=atr200[i],atr_ratio=values['ATR'][i]/atr200[i] if atr200[i] else None,
            data_confidence={'status':'partial','source':metadata,'note':'과거 재구성 · 원본 감지 기록과 미대조'},
            execution_status='not_assessed',is_buy_signal=False,
            chart=[asdict(x) for x in bars[max(0,i-59):i+1]]))
    return output


def attach_latest_outputs(item, bars, *, laser=None, harmonic=None, config=Config()):
    """Add strategies only when their own engine output is available.

    This snapshot cannot establish earlier observation history; UI must expose that.
    """
    states=calculate(bars)
    sources=adapt(item['ticker'],item['session'],legacy_evaluate(bars,states)[-1],
                  states[-1],discount_evaluate(bars)[-1],laser=laser,harmonic=harmonic)
    for source in sources:
        if source['strategy_id'] not in ('laser','harmonics') or any(d['source_strategy']['strategy_id']==source['strategy_id'] for d in item['strategy_documents']):continue
        stage=observe(None,source,item['ticker'],len(bars)-1,bars[-1].close,item['atr14'],config)
        trade=trade_plan(source,stage,bars[-1].close,config,item['general_swings'])
        stage=assess(stage,source,bars,item['indicators'],item['general_swings'],trade,config)
        stage['history_status']='latest_snapshot_only'
        item['strategy_documents'].append(dict(source_strategy=source,stage=stage,
            clusters=confluence(source,[],item['atr14'],bars[-1].close,config) if stage.get('episode') else dict(status='awaiting_legacy_event',items=[]),
            plan=trade,conflicts=[]))
        item['coverage'][source['strategy_id']]='latest_snapshot_only'
    return item


DIVERGENCE_INDICATORS=('RSI','Stochastic','MACD','CMF','OBV')


def recent_divergences(bars,values,i,lookback=90):
    """Divergences confirmed within the last ten sessions up to i (supplemental.divergence rules:
    strict 3/3 pivots, 5..60 bars apart, expires after ten bars, breach invalidates).
    CMF bars whose 21-bar window holds a price gap or zero volume, and OBV bars with zero volume
    in their window, are left out (same hold policy as the live indicators)."""
    start=max(0,i-lookback);window=bars[start:i+1];out=[]
    for name in DIVERGENCE_INDICATORS:
        vals=list(values[name][start:i+1])
        if name in ('CMF','OBV'):
            for j in range(len(vals)):
                g=start+j
                held=any(bars[k].volume<=0 for k in range(max(0,g-20),g+1))
                if name=='CMF' and not held:
                    held=any(bars[k].low>bars[k-1].high or bars[k].high<bars[k-1].low for k in range(max(1,g-20),g+1))
                if held:vals[j]=None
        for d in divergence(window,vals):
            out.append(dict(indicator=name,vote=d['vote'],first=d['first'],second=d['second'],confirmed=d['confirmed']))
    return out
