"""Recover only exact-date provider gaps from a verified earlier full snapshot.

Never interpolate prices, copy a previous close or mix adjustment regimes.
All overlapping supplied values must agree. Original revisions remain auditable.
"""
from datetime import datetime,timezone
from functools import lru_cache
import hashlib,json,math
from engine import Bar,calculate

PROVIDER='Yahoo public chart (experimental)'
ADJUSTMENT='quote OHLCV as supplied; not normalized to TradingView'
FIELDS=('open','high','low','close','volume')


@lru_cache(maxsize=16)
def sessions_between(first,last):
    import exchange_calendars as xcals
    c=xcals.get_calendar('XNYS',start=first,end=str(int(last[:4])+1)+'-12-31')
    return tuple(d.date().isoformat() for d in c.sessions_in_range(first,last))


def restore(rows,saved,symbol,session,received_at):
    from market_calendar import completed
    m=saved['metadata'];old=[Bar(**b) for b in saved['bars']];calculate(old)
    if m.get('symbol')!=symbol or m.get('provider')!=PROVIDER or m.get('adjustment')!=ADJUSTMENT:
        raise ValueError('Snapshot provider/symbol/adjustment mismatch')
    if not old or m.get('calendar_completed_through')!=old[-1].date:
        raise ValueError('Snapshot completed-session mismatch')
    received=datetime.fromisoformat(m['retrieved_utc']);now=datetime.fromisoformat(received_at)
    if received.tzinfo is None or now.tzinfo is None or received>now or not completed(old[-1].date,now=received):
        raise ValueError('Snapshot was not received after its session closed')
    days=[r['date'] for r in rows]
    if not days or days[-1]!=session or tuple(days)!=sessions_between(days[0],session):
        raise ValueError('Provider dates not contiguous through requested session')
    old_by={b.date:b for b in old};recovered=[];matched=0;result=[]
    for row in rows:
        previous=old_by.get(row['date']);missing=any(row[k] is None for k in FIELDS)
        if previous:
            for key in FIELDS:
                value=row[key]
                if value is not None:
                    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
                        raise ValueError('Invalid provider value')
                    prior=getattr(previous,key)
                    if (value!=prior if key=='volume' else not math.isclose(value,prior,rel_tol=1e-10,abs_tol=1e-6)):
                        raise ValueError('Provider revision differs from snapshot on '+row['date'])
            if not missing:matched+=1
        if missing:
            if previous is None:raise ValueError('No exact-date saved bar for '+row['date'])
            recovered.append(row['date']);result.append(previous)
        else:result.append(Bar(**row))
    if not recovered or len(recovered)>3 or matched<20:
        raise ValueError('Insufficient verified overlap or excessive gaps')
    calculate(result)
    digest=hashlib.sha256(json.dumps(saved,sort_keys=True,allow_nan=False).encode()).hexdigest()
    return result,dict(reconciled_sessions=recovered,overlap_verified_bars=matched,
                       prior_snapshot_sha256=digest,prior_snapshot_received_at=m['retrieved_utc'],
                       reconciliation='exact_date_saved_bar; all_supplied_overlap_values_verified; no_interpolation')
