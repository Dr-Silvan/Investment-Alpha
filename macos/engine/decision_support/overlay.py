"""Research overlay hypotheses. Never gates, edits or emits legacy signals."""
from copy import deepcopy
from .core import digest, plan, finite

POLICY='strategy-overlay-research-v2'
ACTIVE=('Touched','Active')


def reference(source):
    return next((p for p in source['primary_levels'] if p['validity']=='valid' and p['role'] in ('detection_boundary','strategy_reference','trend_condition','pattern_zone')),None)


def observe(previous, source, ticker, index, close, atr14, config):
    session=source['session'];out=deepcopy(previous)
    if out and index<=out['last_index']:raise ValueError('non-increasing observation')
    if out and out['lifecycle'] in ACTIVE:
        out['lifecycle']='Active' if index<=out['expires_index'] else 'Expired'
        if out['lifecycle']=='Expired':
            out['transitions'].append(dict(session=session,from_state=['Active',out['stage']],to_state=['Expired',0],reason='overlay_watch_expired'))
            out['stage']=0;out['stage_since']=index
    # A fresh Swing suspicion is a new legacy observation. Discount emits daily
    # touches, so only a changed original boundary or a closed episode starts anew.
    prior_anchor=reference(out['frozen_source']) if out and out.get('frozen_source') else None
    now_anchor=reference(source)
    fresh_cause=(source['strategy_id']=='swing' and source['status']=='SUSPICION_STARTED') or (
        source['strategy_id'].startswith('discount') and prior_anchor and now_anchor and prior_anchor['price']!=now_anchor['price'])
    provenance_change=bool(source.get('original_event_id') and out and not out.get('original_event_id'))
    if source['trigger'] and (not out or out['lifecycle'] in ('Expired','Invalidated','Unobserved') or fresh_cause or provenance_change):
        out=dict(ticker=ticker,strategy_id=source['strategy_id'],
            episode=digest([source['event_id'],config.fingerprint]),
            source_event_id=source['event_id'],original_event_id=source['original_event_id'],
            source_origin=source['origin'],frozen_source=deepcopy(source),
            detection_price=close,contact_atr14=atr14,source_atr=source['source_atr'],
            source_atr_period=source['source_atr_period'],contact_session=session,
            contact_index=index,expires_index=index+config.watch_sessions,
            lifecycle='Touched',stage=1,peak_stage=1,stage_since=index,evidence={},
            transitions=[dict(session=session,from_state=['Unobserved',0],to_state=['Touched',1],reason='legacy_detection')])
    if out is None:
        out=dict(ticker=ticker,strategy_id=source['strategy_id'],lifecycle='Unobserved',
                 stage=0,peak_stage=0,stage_since=index,episode=None,transitions=[],evidence={})
    out.update(last_index=index,session=session,assessment='unknown',
        stage_dwell_sessions=index-out['stage_since']+1,is_buy_signal=False,
        stage_policy_status='research_unvalidated',policy_version=POLICY,
        invalidation_price=out.get('invalidation_price'),
        current_conditions={str(n):dict(status='unknown',reason='자료 부족') for n in range(2,6)})
    if source['trigger'] and out.get('episode'):
        out.setdefault('related_event_ids',[])
        if source['event_id'] not in out['related_event_ids']:out['related_event_ids'].append(source['event_id'])
    return out


def trade_plan(source, observation, close, config, swings=()):
    """Anchor risk to the event's original level; secondary structure may tighten it.

    Targets must be sourced prices above entry; never solve backwards for RR.
    """
    frozen=observation.get('frozen_source');stop=target=None;bases=[];targets=[]
    if frozen and observation['lifecycle'] in ACTIVE:
        levels=[p for p in frozen['primary_levels'] if p['validity']=='valid']
        anchor=reference(frozen);atr=observation['contact_atr14']
        if anchor and finite(atr) and atr>0:
            boundary=next((p for p in levels if p['role']=='zone_boundary'),anchor)
            stop=boundary['price']-config.stop_buffer_atr*atr
            bases=[dict(source=boundary['source'],price=boundary['price'],as_of=boundary['as_of'],tier='primary')]
            # Only an HL formed since this observation can tighten the structural floor.
            lows=[p for p in swings if p['kind']=='low' and p.get('label')=='HL' and not p['intrabar_order_unknown'] and p['pivot_session']>=observation['contact_session'] and p['price']<close]
            if lows and lows[-1]['price']>boundary['price']:
                stop=lows[-1]['price']-config.stop_buffer_atr*atr
                bases.append(dict(source='confirmed HL',price=lows[-1]['price'],as_of=lows[-1]['confirmed_session'],tier='secondary'))
            targets=[dict(source=p['source'],price=p['price'],as_of=p['as_of'],tier='primary') for p in levels if p['role']=='premium_boundary' and p['price']>close]
            if source['strategy_id']=='swing' and anchor['price']>close:
                targets.append(dict(source=anchor['source'],price=anchor['price'],as_of=anchor['as_of'],tier='primary'))
            targets += [dict(source='confirmed '+(p['label'] or 'high'),price=p['price'],as_of=p['confirmed_session'],tier='secondary') for p in swings if p['kind']=='high' and not p['intrabar_order_unknown'] and p['price']>close]
            # Nearest observed overhead obstacle is conservative; preserve all candidates.
            targets.sort(key=lambda p:(p['price'],p['tier']!='primary'))
            if targets:target=targets[0]['price']
    result=plan(close,stop,target,config.required_rr)
    result.update(provenance='overlay_reference_candidates',source_event_id=observation.get('source_event_id'),
        stop_basis=bases,target_candidates=targets,target_basis=targets[0] if targets else None,
        buffer_atr14=observation.get('contact_atr14'),buffer_multiple=config.stop_buffer_atr,
        note='미검증·연구용 · 기존 핵심 가격대 및 확정 가격 구조에서 산출한 참고 후보',
        missing_reason=None if stop is not None and target is not None else '가격 근거 또는 ATR 부족',
        structural_invalidation_confirmed=False)
    return result


def assess(observation, source, bars, facts, swings, trade, config):
    """Close-of-day assessment; all results become usable after this close."""
    out=deepcopy(observation);b=bars[-1];sid=source['strategy_id'];conditions={}
    def condition(n,ok,reason,unknown=False,invalidates=False):
        conditions[str(n)]=dict(status='unknown' if unknown else 'pass' if ok else 'fail',reason=reason,invalidates=invalidates)
    def val(name):return facts.get(name,{}).get('current')
    def delta(name):return facts.get(name,{}).get('windows',{}).get('3',{}).get('delta')
    rsi,k,d=val('RSI'),val('Stochastic'),val('D');cmf=delta('CMF')
    stable=len(bars)>=4 and min(p.low for p in bars[-3:])>=bars[-4].low
    frozen=out.get('frozen_source');anchor=reference(frozen) if frozen else None
    current=reference(source)
    if sid.startswith('discount'):
        condition(2,stable and finite(cmf) and cmf>0,'최근 3봉 저점 유지 및 CMF21 개선',unknown=not finite(cmf),invalidates=not stable)
        momentum=(finite(rsi) and rsi>30 and finite(delta('RSI')) and delta('RSI')>0) or (finite(k) and finite(d) and k>d and k>20)
        condition(3,momentum,'Discount 접촉 후 RSI 회복 또는 Stochastic 상승 회복',unknown=not all(finite(v) for v in (rsi,k,d)),invalidates=all(finite(v) for v in (rsi,k,d)) and rsi<30 and k<d)
    elif sid=='swing':
        raw=source['raw'];recovered=bool(raw.get('recovery_attempt_date') or raw.get('recovery_captured') or raw.get('branch'))
        condition(2,recovered,'기존 Swing 엔진의 AVWAP 회복 시도 이력 확인',invalidates=source['status'] in ('OBSERVATION_ENDED','DISTANCE_BLOCKED','INACTIVE'))
        reclaimed=current is not None and b.close>current['price']
        condition(3,source['original_buy_signal'] or reclaimed,'기존 Swing 매수 후보 또는 현재 AVWAP 위 종가 회복',unknown=current is None,invalidates=current is not None and b.close<current['price'] and not source['original_buy_signal'])
    elif sid=='laser':
        c=source['raw'].get('conditions',{})
        condition(2,c.get('price_above_ema50',False),'기존 Laser EMA50 위 가격 유지',unknown=not c,invalidates=bool(c) and not c.get('price_above_ema50'))
        condition(3,all(c.get(k,False) for k in ('rsi_above30','stoch_both_above20','macd_above_signal')),'기존 Laser의 RSI·Stochastic·MACD 회복 유지',unknown=not c,invalidates=bool(c) and not c.get('macd_above_signal'))
    else:
        condition(2,stable,'기존 확정 패턴 감지 이후 저점 안정',invalidates=not stable)
        condition(3,finite(delta('RSI')) and delta('RSI')>0,'확정 패턴 이후 RSI 개선',unknown=not finite(delta('RSI')),invalidates=finite(delta('RSI')) and delta('RSI')<0)
    lows=[p for p in swings if p['kind']=='low' and not p['intrabar_order_unknown']]
    low=lows[-1] if lows else None
    high=next((p for p in reversed(swings) if p['kind']=='high' and not p['intrabar_order_unknown'] and low and p['pivot_session']<low['pivot_session']),None)
    structure=bool(out.get('contact_session') and low and high and low['label']=='HL' and low['pivot_session']>=out['contact_session'] and b.close>high['price'])
    condition(4,structure,'관찰 시작 후 확정 HL 형성 및 직전 확정 고점 돌파',unknown=low is None or high is None,invalidates=bool(low and b.close<low['price']))
    condition(5,trade.get('entry_quality')=='rr_satisfied','구조적 가격 후보의 요구 손익비 충족',unknown=trade['status']=='unknown',invalidates=trade['status']=='invalid' or trade.get('entry_quality')=='rr_insufficient')
    out['current_conditions']=conditions
    if out['lifecycle'] not in ACTIVE:return out
    old=[out['lifecycle'],out['stage']]
    if out.get('invalidation_price') is None and anchor and finite(out['contact_atr14']):
        boundary=next((p for p in frozen['primary_levels'] if p['role']=='zone_boundary' and p['validity']=='valid'),anchor)
        out['invalidation_price']=boundary['price']-config.stop_buffer_atr*out['contact_atr14']
        out['invalidation_basis']=deepcopy(boundary)
    invalid=out.get('invalidation_price')
    if finite(invalid) and b.close<invalid:
        out.update(lifecycle='Invalidated',stage=0,evidence={},assessment='valid')
        reason='원본 핵심 가격대의 연구용 무효 기준 아래 종가 마감'
    else:
        reason='연구 조건 평가';out['assessment']='valid'
        # Known regressions remain actionable even if an earlier indicator is missing.
        for n in range(2,6):
            c=conditions[str(n)]
            if c['invalidates'] and c['status']!='unknown' and out['stage']>=n:
                out['stage']=n-1;out['evidence']={k:v for k,v in out['evidence'].items() if int(k)<n};reason=c['reason'];break
        for n in range(2,6):
            c=conditions[str(n)]
            if c['status']=='unknown':out['assessment']='unknown';break
            if c['invalidates']:break
            if c['status']=='pass' and out['stage']>=n-1:
                out['stage']=max(n,out['stage']);out['evidence'].setdefault(str(n),dict(session=b.date,reason=c['reason']))
            elif str(n) not in out['evidence']:break
    out['peak_stage']=max(out['peak_stage'],out['stage'])
    if old!=[out['lifecycle'],out['stage']]:
        out['transitions'].append(dict(session=b.date,from_state=old,to_state=[out['lifecycle'],out['stage']],reason=reason))
        out['stage_since']=out['last_index']
    out['stage_dwell_sessions']=out['last_index']-out['stage_since']+1
    return out
