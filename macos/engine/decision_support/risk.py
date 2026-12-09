"""Research-only long-position risk projection. Amounts in account currency."""
from .core import finite
import math


def portfolio(positions,net_assets):
    if not finite(net_assets) or net_assets<=0:raise ValueError('positive net assets required')
    seen=set();known=0.;unknown_value=0.;rows=[];unpriced=0
    for p in positions:
        key=p['position_id']
        if key in seen:raise ValueError('duplicate economic position')
        seen.add(key)
        qty=p.get('quantity');price=p.get('current_price');fx=p.get('fx_to_account');stop=p.get('stop');cost=p.get('average_price')
        if not all(finite(x) and x>0 for x in (qty,price,fx)):
            unpriced+=1;rows.append({'id':key,'status':'unpriced'});continue
        value=qty*price*fx
        if not finite(stop) or stop<=0 or stop>=price or p.get('price_stale') or p.get('fx_stale'):
            unknown_value+=value
            rows.append({'id':key,'status':'stop_breached' if finite(stop) and stop>=price else 'risk_unknown','value':value})
            continue
        risk=(price-stop)*qty*fx;known+=risk
        rows.append({'id':key,'status':'calculated','risk':risk,'value':value,
            'pnl_at_stop':(stop-cost)*qty*fx if finite(cost) and cost>0 else None})
    return dict(heat=known/net_assets,known_risk=known,unknown_value=unknown_value,
        unknown_fraction=unknown_value/net_assets,unpriced_positions=unpriced,positions=rows,
        completeness='partial' if unknown_value or unpriced else 'complete',
        note='손절가 체결 가정. 갭·슬리피지로 손실이 커질 수 있습니다.')


def size(entry,stop,net_assets,risk_fraction,cash,position_room,heat_room,fx=1.):
    if not all(finite(x) for x in (entry,stop,net_assets,risk_fraction,cash,position_room,heat_room,fx)):
        return {'status':'unknown','quantity':None}
    if not 0<stop<entry or net_assets<=0 or fx<=0 or not 0<=risk_fraction<=1 or min(cash,position_room,heat_room)<0:
        return {'status':'invalid','quantity':None}
    unit=(entry-stop)*fx
    qty=math.floor(min(net_assets*risk_fraction/unit,cash/(entry*fx),position_room/(entry*fx),heat_room/unit))
    return {'status':'calculated','quantity':qty,'planned_risk':qty*unit,'notional':qty*entry*fx,'is_order':False}
