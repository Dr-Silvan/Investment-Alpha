"""Read-only translation of legacy outputs. Never calculates primary prices.

Adapter IDs are namespaces, not replacements for legacy rule identifiers.
Reconstructed events deliberately have no original stored event ID.
"""
from copy import deepcopy
from .core import digest, finite

TRIGGERS = {'SUSPICION_STARTED', 'BUY_CANDIDATE'}


def level(price, source, strategy, session, role, **extra):
    return dict(price=price, source=source, strategy_id=strategy, as_of=session,
                role=role, tier='primary', validity='valid' if finite(price) and price>0 else 'unknown',
                **extra)


def adapt(ticker, session, swing, state, discount, *, laser=None, harmonic=None,
          original_event_id=None, origin='historical_reconstruction'):
    """Inputs must all be outputs for this session, including their as-of metadata."""
    if swing['date'] != session or state.date != session or discount['date'] != session:
        raise ValueError('legacy output session mismatch')
    out=[]
    def add(strategy, name, status, reason, raw, levels, atr=None, atr_period=None, atr_as_of=None):
        event_id=digest([ticker, session, strategy, raw])
        out.append(dict(strategy_id=strategy, name=name, session=session, status=status,
            reason=reason, event_id=event_id, original_event_id=original_event_id,
            origin=origin, trigger=status in TRIGGERS, raw=deepcopy(raw),
            primary_levels=deepcopy(levels), source_atr=atr, source_atr_period=atr_period,
            source_atr_as_of=atr_as_of,rule_version=raw.get('version',raw.get('rule')),
            data_source='saved_signal_record' if original_event_id else 'legacy_engine_replay',
            original_buy_signal=status=='BUY_CANDIDATE'))
    add('swing', 'Swing · Dynamic AVWAP', swing['event'], swing['reason'], swing,
        [level(state.vwap,'AVWAP','swing',session,'strategy_reference',
               anchor_date=state.anchor_date, anchor_label=state.anchor_label)],
        swing.get('atr'),14,session)
    # notify_signals also records mechanical suspicion independently of event.
    out[-1]['trigger']=out[-1]['trigger'] or bool(swing.get('mechanical_suspicion'))
    for layer in discount['layers']:
        sid=f"discount_{layer['period']}"
        raw=next((e for e in discount['events'] if e['period']==layer['period']),layer)
        reason=raw.get('contact') or layer.get('price_condition') or layer['status']
        levels=[level(layer.get(key),name,sid,layer['as_of'],role) for key,name,role in (
            ('top',f"Discount{layer['period']}",'detection_boundary'),
            ('bottom',f"Discount{layer['period']} bottom",'zone_boundary'),
            ('premium_bottom',f"Premium{layer['period']}",'premium_boundary'))]
        add(sid, f"Discount {layer['period']}",layer['status'],reason,raw,levels,
            layer['atr'],200,layer['as_of'])
    for sid, data in [('laser',laser),('harmonics',harmonic)]:
        if data is None:continue
        if data.get('session') != session:raise ValueError('legacy output session mismatch')
        levels=[]
        if sid=='laser':
            levels=[level(data.get('values',{}).get('ema50'),'EMA50',sid,session,'trend_condition')]
        else:
            for p in data.get('patterns',[]):
                for key in ('prz_low','prz_high'):
                    levels.append(level(p.get(key),key,sid,session,'pattern_zone',pattern_id=p['pattern_id']))
        add(sid,'Laser' if sid=='laser' else 'Harmonics',data['status'],
            data.get('reason') or ' · '.join(data.get('events',[])) or data['status'],data,levels)
    return out


def confluence(source, secondary, atr14, close, config):
    """One group around each detection primary; no mean replaces its price.

    Equal prices are one piece of geometric evidence even with several sources.
    Additional primary boundaries remain attributed to their originating strategy.
    """
    if not finite(atr14) or atr14<=0:return dict(status='unknown',items=[],atr_period=14)
    primaries=[p for p in source['primary_levels'] if p['validity']=='valid']
    anchors=[p for p in primaries if p['role'] in ('strategy_reference','detection_boundary','trend_condition','pattern_zone')]
    items=[]
    for anchor in anchors:
        pool=[anchor]+[p for p in primaries+secondary if p!=anchor and finite(p.get('price')) and abs(p['price']-anchor['price'])<=atr14*config.cluster_atr]
        grouped={}
        for p in pool:grouped.setdefault(p['price'],[]).append(deepcopy(p))
        levels=[dict(price=p,sources=s,price_difference=p-anchor['price'],distance_atr=abs(p-anchor['price'])/atr14) for p,s in sorted(grouped.items())]
        lo=min(grouped);hi=max(grouped)
        items.append(dict(low=lo,high=hi,primary_price=anchor['price'],primary=deepcopy(anchor),
            source_event_id=source['event_id'],strategy_id=source['strategy_id'],
            distance_atr=abs(close-anchor['price'])/atr14,width_atr=(hi-lo)/atr14,
            width=hi-lo,unique_price_count=len(grouped),levels=levels,
            role='strategy_anchored_reference',reaction_status='not_confirmed'))
    return dict(status='valid',atr_period=14,items=items)


def adapt_record(record):
    """Use immutable saved scan values, even when a later cache revision differs."""
    from types import SimpleNamespace
    row=deepcopy(record['details'])
    session=record['session']
    if row.get('date')!=session:return []
    if not all(k in row for k in ('event','reason','vwap','discount')):return []
    state=SimpleNamespace(date=session,vwap=row['vwap'],anchor_date=row.get('anchor_date'),anchor_label=row.get('anchor_label'))
    swing=dict(row,branch=row.get('avwap_branch'))
    # Newer records may retain the complete original causal signal payload.
    last=next((x for x in reversed(row.get('last_events',[])) if x.get('date')==session),None)
    if last:swing.update(last)
    return adapt(record['ticker'],session,swing,state,row['discount'],
        laser=row.get('laser'),harmonic=row.get('harmonic_signal'),
        original_event_id=record['event_key'],origin='recorded_'+record['origin'])


def read_records(path, ticker):
    """No schema creation, migrations or writes to the live notification database."""
    import sqlite3,json
    from pathlib import Path
    if not Path(path).exists():return {}
    db=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
    try:
        rows=db.execute('SELECT event_key,ticker,session,origin,details_json FROM signal_records WHERE ticker=? ORDER BY session,event_key',(ticker,)).fetchall()
    finally:db.close()
    result={}
    for key,symbol,session,origin,payload in rows:
        record=dict(event_key=key,ticker=symbol,session=session,origin=origin,details=json.loads(payload))
        result.setdefault(session,[]).append(record)
    return result
