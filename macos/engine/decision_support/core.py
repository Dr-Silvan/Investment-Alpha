"""Deterministic, offline primitives; thresholds are research hypotheses."""
from dataclasses import dataclass, asdict
import hashlib
import json
import math


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


@dataclass(frozen=True)
class Config:
    version: str = 'strategy-overlay-2'
    swing_left: int = 3
    swing_right: int = 3
    cluster_atr: float = .5
    contact_atr: float = 1.
    watch_sessions: int = 10
    stop_buffer_atr: float = .5
    required_rr: float = 2.
    enabled: bool = False

    def __post_init__(self):
        for name in ('swing_left', 'swing_right', 'watch_sessions'):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(name)
        for name in ('cluster_atr', 'contact_atr', 'stop_buffer_atr', 'required_rr'):
            value = getattr(self, name)
            if not finite(value) or value < 0 or (name == 'required_rr' and value == 0):
                raise ValueError(name)

    @property
    def fingerprint(self):
        return digest(asdict(self))


def changes(values):
    """Differences in indicator units, not percentage returns. No gap bridging."""
    current = values[-1] if values else None
    result = {'current': current if finite(current) else None, 'windows': {}}
    for n in (3, 5):
        w = values[-n-1:]
        valid = len(w) == n+1 and all(finite(v) for v in w)
        result['windows'][str(n)] = ({'status': 'valid', 'delta': w[-1]-w[0],
            'slope_per_session': (w[-1]-w[0])/n,
            'above_window_low': w[-1]-min(w), 'below_window_high': max(w)-w[-1],
            'direction': 'improving' if w[-1]>w[0] else 'declining' if w[-1]<w[0] else 'flat'}
            if valid else {'status': 'unknown', 'reason': 'missing_or_insufficient_history'})
    return result


def swings(bars, config=Config()):
    """Strict extrema: ties are not pivots. Append-only confirmations.

    Independent high/low streams; simultaneous confirmations carry ambiguity.
    Consumers must not infer an intrabar high/low ordering.
    """
    result=[]; previous={}; left=config.swing_left; right=config.swing_right
    for i in range(left, len(bars)):
        for side, attr in (('high', 'high'), ('low', 'low')):
            price=getattr(bars[i], attr)
            neighbours=[getattr(bars[j],attr) for j in range(i-left,min(len(bars),i+right+1)) if j!=i]
            extreme=all(price>x for x in neighbours) if side=='high' else all(price<x for x in neighbours)
            if not extreme: continue
            confirmed=i+right<len(bars)
            old=previous.get(side)
            label=None if old is None else ('HH' if price>old else 'LH' if price<old else 'EH') if side=='high' else (None if old is None else 'HL' if price>old else 'LL' if price<old else 'EL')
            row=dict(id=digest([bars[i].date,side,config.fingerprint]),kind=side,price=price,
                     pivot_session=bars[i].date,confirmed_session=bars[i+right].date if confirmed else None,
                     confirmation_lag=right if confirmed else None,label=label,
                     status='confirmed' if confirmed else 'provisional',namespace='general_swing')
            result.append(row)
            if confirmed: previous[side]=price
    counts={}
    for r in result: counts[r['pivot_session']]=counts.get(r['pivot_session'],0)+1
    for r in result: r['intrabar_order_unknown']=counts[r['pivot_session']]>1
    return result


def clusters(levels, atr14, close, config=Config()):
    if not finite(atr14) or atr14<=0:
        return {'status':'unknown','reason':'ATR14_unavailable','items':[]}
    if not finite(close) or close<=0: raise ValueError('close')
    grouped={}
    for level in levels:
        p=level['price']
        if not finite(p) or p<=0: raise ValueError('level price')
        grouped.setdefault(p,[]).append(dict(level))
    groups=[]
    for price,sources in sorted(grouped.items()):
        if not groups or price-groups[-1][0]['price']>config.cluster_atr*atr14:
            groups.append([])
        groups[-1].append({'price':price,'sources':sources})
    items=[]
    for group in groups:
        lo=group[0]['price'];hi=group[-1]['price'];center=sum(x['price'] for x in group)/len(group)
        items.append(dict(low=lo,high=hi,center=center,width_atr=(hi-lo)/atr14,
            distance_atr=(lo-close)/atr14 if close<lo else (close-hi)/atr14 if close>hi else 0,
            role='support_candidate' if close>hi else 'resistance_candidate' if close<lo else 'inside_zone',
            unique_price_count=len(group),levels=group))
    return {'status':'valid','atr_period':14,'items':items}


def plan(entry, stop, target, required_rr=2.):
    result={'status':'unknown','entry':entry,'stop':stop,'target':target,'required_rr':required_rr,
            'execution_status':'not_assessed','is_buy_signal':False,'cost_basis':'gross_excludes_costs'}
    if not all(finite(x) for x in (entry,stop,target,required_rr)): return result
    if not 0<stop<target or entry<=0 or required_rr<=0:
        return dict(result,status='invalid')
    maximum=(target+required_rr*stop)/(1+required_rr)
    result['max_entry']=maximum
    if not stop<entry<target: return dict(result,status='invalid',entry_quality='outside_plan_bounds')
    rr=(target-entry)/(entry-stop)
    return dict(result,status='valid',rr=rr,risk_fraction=(entry-stop)/entry,
                reward_fraction=(target-entry)/entry,
                entry_quality='rr_satisfied' if entry<=maximum else 'rr_insufficient')
