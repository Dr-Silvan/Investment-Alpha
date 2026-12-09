"""Daily state reducer: immutable input/output, no database or delivery side effects."""
from copy import deepcopy
from .core import Config, digest, finite


def advance(previous, *, ticker, session, session_index, bar, zone, atr14,
            conditions, config=Config()):
    """zone and ATR must have been available BEFORE this session.

    conditions: stage 2..5 -> pass/fail/unknown, with reason and invalidates.
    A pass is remembered until explicitly invalidated; a missing input suspends
    assessment, never invents a failed condition. session_index is exchange-calendar
    position (not number of returned bars), so missing bars do not extend expiry.
    """
    if previous and session_index<=previous['last_index']:
        raise ValueError('non-increasing session; deduplicate at persistence boundary')
    out=deepcopy(previous) if previous else dict(ticker=ticker,lifecycle='Approaching',stage=0,
        peak_stage=0,episode=None,transitions=[],evidence={},stage_since=session_index)
    out.update(session=session,last_index=session_index,assessment='valid')
    old=(out['lifecycle'],out['stage'])
    active=out['lifecycle'] in ('Touched','Active')
    reason='no_contact'
    if active:
        # Invalidation takes precedence over expiry if today's price is available.
        if bar is not None and bar.close<out['invalidation_price']:
            out.update(lifecycle='Invalidated',stage=0,evidence={});reason='support_broken'
        elif session_index>out['expires_index']:
            out.update(lifecycle='Expired',stage=0,evidence={});reason='watch_expired'
        elif bar is None:
            out['assessment']='unknown';reason='price_missing'
        else:
            out['lifecycle']='Active';reason='watch_active'
    elif bar is not None and zone is not None and finite(atr14) and atr14>0:
        if zone['available_session']>=session:
            raise ValueError('zone not available before session')
        lo,hi=zone['low'],zone['high']
        if not all(finite(v) for v in (lo,hi)) or not 0<lo<=hi: raise ValueError('zone')
        invalid=lo-config.stop_buffer_atr*atr14
        contact=bar.high>=lo and bar.low<=hi+config.contact_atr*atr14
        # No revival of a closed episode on the same immutable zone id.
        if contact and bar.close>=invalid and zone['id']!=out.get('zone_id'):
            out.update(lifecycle='Touched',stage=1,peak_stage=1,stage_since=session_index,
                episode=digest([ticker,session,zone['id'],config.fingerprint]),zone_id=zone['id'],
                frozen_zone=deepcopy(zone),contact_session=session,contact_index=session_index,
                expires_index=session_index+config.watch_sessions,invalidation_price=invalid,
                contact_atr14=atr14,evidence={},transitions=[])
            reason='contact_confirmed'
    else:
        out['assessment']='unknown';reason='location_data_missing'
    if out['lifecycle'] in ('Touched','Active') and bar is not None:
        # Known invalidation outranks an unrelated missing earlier indicator.
        for stage in range(2,6):
            c=conditions.get(str(stage),{})
            if c.get('invalidates') and c.get('status')!='unknown' and out['stage']>=stage:
                out['evidence']={k:v for k,v in out['evidence'].items() if int(k)<stage}
                out['stage']=stage-1
                reason=c['reason']
                break
        for stage in range(2,6):
            c=conditions.get(str(stage),{'status':'unknown','reason':'not_evaluated'})
            if c['status'] not in ('pass','fail','unknown'): raise ValueError('condition status')
            if c['status']=='unknown':
                out['assessment']='unknown'
                break
            if c.get('invalidates'):
                out['evidence']={k:v for k,v in out['evidence'].items() if int(k)<stage}
                out['stage']=min(out['stage'],stage-1)
                reason=c['reason'];break
            if c['status']=='pass' and out['stage']>=stage-1:
                out['evidence'].setdefault(str(stage),{'session':session,'reason':c['reason']})
                out['stage']=max(out['stage'],stage)
            elif str(stage) not in out['evidence']:
                break
        out['peak_stage']=max(out['peak_stage'],out['stage'])
    if old!=(out['lifecycle'],out['stage']):
        out['transitions'].append(dict(session=session,from_state=list(old),
            to_state=[out['lifecycle'],out['stage']],reason=reason))
        if old[1]!=out['stage']:out['stage_since']=session_index
    out['stage_dwell_sessions']=session_index-out['stage_since']+1
    out['current_conditions']=deepcopy(conditions)
    out['is_buy_signal']=False
    return out
