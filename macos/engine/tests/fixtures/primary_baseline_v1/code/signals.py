"""Research v4: ATR lifecycle plus causal recovery memory; no orders or notifications.
Every numeric cutoff is exploratory, not a calibrated production rule.
"""
from dataclasses import dataclass
import math
from engine import Bar,State

@dataclass(frozen=True)
class Rules:
    max_above_vwap: float = .01
    min_close_position: float = .5
    memory_bars: int = 5
    memory_min_close_position: float = .6
    min_body_above_fraction: float = .5
    max_below_vwap: float = .01
    min_body_ratio: float = .1
    atr_exit_enabled: bool = True
    atr_period: int = 14
    exit_up_atr: float = 2.0
    exit_down_atr: float = 2.0
    version: str = 'atr-lifecycle-draft-v4'

def evaluate(bars:list[Bar],states:list[State],rules:Rules=Rules()):
    if len(bars)!=len(states):raise ValueError('Bars/states must align')
    if isinstance(rules.memory_bars,bool) or not isinstance(rules.memory_bars,int) or rules.memory_bars<1:
        raise ValueError('Invalid memory duration')
    if any(not math.isfinite(x) or not 0<=x<=1 for x in [rules.min_close_position,rules.memory_min_close_position,rules.min_body_above_fraction,rules.min_body_ratio]):raise ValueError('Invalid ratio limits')
    if any(not math.isfinite(x) or not 0<x<1 for x in [rules.max_above_vwap,rules.max_below_vwap]):raise ValueError('Invalid distance limits')
    if isinstance(rules.atr_period,bool) or not isinstance(rules.atr_period,int) or rules.atr_period<1:raise ValueError('Invalid ATR period')
    if any(not math.isfinite(x) or x<=0 for x in [rules.exit_up_atr,rules.exit_down_atr]):raise ValueError('Invalid ATR exit limits')
    if rules.atr_exit_enabled:
        from distance_diagnostics import indicators
        atr_values=[x['atr14'] for x in indicators(bars,atr_length=rules.atr_period)]
    else:atr_values=[None]*len(bars)
    output=[];anchor=None;watch=False;triggered=False;previous_below=None;distance_blocked=False
    watch_since=watch_index=recovery_index=pullback_index=None
    for index,(b,s) in enumerate(zip(bars,states)):
        if b.date!=s.date or b.close!=s.close:raise ValueError('Bars/states must align by date and price')
        if not all(math.isfinite(x) for x in [b.open,b.high,b.low,b.close,b.volume]) or b.volume<0 or b.low<=0 or not b.low<=min(b.open,b.close)<=max(b.open,b.close)<=b.high:raise ValueError('Invalid OHLCV')
        key=(s.anchor_date,s.anchor_price,s.anchor_label)
        eligible=s.direction==1 and s.anchor_label in {'HL','LL'} and s.vwap is not None and math.isfinite(s.vwap) and s.vwap>0 and b.volume>0
        if not eligible:
            anchor=None;watch=False;triggered=False;previous_below=None
            watch_since=watch_index=recovery_index=pullback_index=None;distance_blocked=False
            output.append(dict(date=b.date,event='INACTIVE',reason='유효한 상승 HL/LL 선 또는 거래량 없음',rule=rules.version));continue
        if key!=anchor:
            anchor=key;watch=False;triggered=False;previous_below=None
            watch_since=watch_index=recovery_index=pullback_index=None;distance_blocked=False
        atr=atr_values[index]
        below=b.close<s.vwap
        mechanical=below and previous_below is not True
        if rules.atr_exit_enabled and (atr is None or atr<=0):
            watch=False;triggered=False;watch_since=watch_index=recovery_index=pullback_index=None
            output.append(dict(date=b.date,event='WAIT_ATR',reason='ATR 준비 또는 유효 변동 폭 확인 필요',rule=rules.version,branch=None,mechanical_suspicion=mechanical))
            previous_below=below;continue
        atr_distance=(b.close-s.vwap)/atr if atr is not None and atr>0 else None
        outside=rules.atr_exit_enabled and (atr_distance>rules.exit_up_atr or atr_distance < -rules.exit_down_atr)
        if outside:
            had_setup=watch or recovery_index is not None or triggered
            ended_observation=watch_since
            watch=False;triggered=False;watch_since=watch_index=recovery_index=pullback_index=None
            first_block=not distance_blocked;distance_blocked=True
            event='OBSERVATION_ENDED' if first_block and had_setup else 'DISTANCE_BLOCKED'
            output.append(dict(date=b.date,event=event,reason='VWAP에서 ATR 거리 경계 이탈: 기존 관찰·회복 기억 초기화',
                rule=rules.version,branch=None,atr=atr,atr_distance=atr_distance,mechanical_suspicion=mechanical,
                exit_side='above' if atr_distance>0 else 'below',ended_observation=ended_observation,
                observation_started=None,recovery_attempt_date=None,pullback_date=None))
            previous_below=below;continue
        reentered=distance_blocked;distance_blocked=False
        expired=recovery_index is not None and index-recovery_index>rules.memory_bars
        if expired:recovery_index=pullback_index=None
        below=b.close<s.vwap;distance=b.close/s.vwap-1
        span=b.high-b.low;body=abs(b.close-b.open)
        closepos=(b.close-b.low)/span if span>0 else None
        bodyratio=body/span if span>0 else 0
        bodytop=max(b.open,b.close);bodybottom=min(b.open,b.close)
        bodyabove=max(0,bodytop-max(bodybottom,s.vwap))/body if body>0 else 0
        prior_recovery=recovery_index;prior_pullback=pullback_index
        had_watch=watch;branch=None;event='NONE';reason='새 신호 없음'
        if below and (previous_below is not True or reentered):
            watch=True;triggered=False;watch_since=b.date;watch_index=index
            event='SUSPICION_STARTED';reason='ATR 근접 영역 재진입으로 새 관찰' if reentered else '상승 HL/LL VWAP 아래 종가 형성'
        elif watch and below:
            event='SUSPICION_CONTINUES';reason='선 아래 관찰 유지'
        elif watch:
            if b.close<=s.vwap:event='SUSPICION_CONTINUES';reason='종가가 선과 같아 회복 미확정'
            elif distance>rules.max_above_vwap:event='REVIEW_EXTENDED';reason='임시 추격 제한 초과'
            elif b.low>=s.vwap:event='REVIEW_NO_RETEST';reason='당일 저가가 VWAP 아래를 시험하지 않음'
            elif closepos<rules.min_close_position:event='REVIEW_WEAK_CLOSE';reason='회복 종가가 당일 범위 하단'
            elif not triggered:
                event='BUY_CANDIDATE';branch='CLOSE_RECLAIM';reason='저가가 선 아래, 종가가 선 위로 회복'
        elif triggered:reason='동일 흐름에서 이미 매수 후보 발생'
        # Below-line branches require an observation that predates this bar.
        # A newly observed decline cannot use recovery created on the same bar.
        if below and had_watch and not triggered and index>0:
            prev=bars[index-1]
            dailyup=b.close>prev.close
            near=-distance<=rules.max_below_vwap
            memory_case=(prior_recovery is not None and prior_pullback is not None
                         and prior_recovery<prior_pullback<index and dailyup
                         and bodyabove>=rules.min_body_above_fraction and near)
            body_case=(bodytop<s.vwap<b.high and closepos is not None
                       and closepos>=rules.min_close_position and bodyratio>=rules.min_body_ratio
                       and (b.open+b.close)>(prev.open+prev.close) and dailyup and near)
            if memory_case:
                event='BUY_CANDIDATE';branch='RECOVERY_PULLBACK_REBOUND';reason='이전 회복 시도와 재하락 이후 전일 종가 대비 반등; 몸통 일부는 선 위'
            elif body_case:
                event='BUY_CANDIDATE';branch='BELOW_LINE_TEST';reason='몸통은 선 아래지만 고가가 선 위를 시험; 몸통 위치 상승 및 비도지 조건'
        if event=='BUY_CANDIDATE':watch=False;triggered=True
        # Update memory AFTER deciding this bar to prevent same-bar self-approval.
        if recovery_index is not None and below and index>recovery_index:
            if pullback_index is None:pullback_index=index
        capture=(b.low<s.vwap<b.close and closepos is not None and closepos>=rules.memory_min_close_position)
        if capture:recovery_index=index;pullback_index=None
        output.append(dict(date=b.date,event=event,reason=reason,branch=branch,close=b.close,
            vwap=s.vwap,distance_pct=distance*100,anchor_date=s.anchor_date,anchor_label=s.anchor_label,
            rule=rules.version,atr=atr,atr_distance=atr_distance,mechanical_suspicion=mechanical,
            near_zone_reentry=reentered,atr_exit_enabled=rules.atr_exit_enabled,observation_started=watch_since,
            bars_since_observation=None if watch_index is None else index-watch_index,
            prior_recovery_date=bars[prior_recovery].date if prior_recovery is not None else None,
            prior_pullback_date=bars[prior_pullback].date if prior_pullback is not None else None,
            recovery_attempt_date=bars[recovery_index].date if recovery_index is not None else None,
            pullback_date=bars[pullback_index].date if pullback_index is not None else None,
            memory_expired=expired,recovery_captured=capture,close_position=closepos,
            body_above_fraction=bodyabove,body_ratio=bodyratio,
            provisional_extension_pct=rules.max_above_vwap*100,
            provisional_min_close_position=rules.min_close_position,
            unresolved_below_vwap_branch=bool(watch and below)))
        previous_below=below
    return output

if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    from engine import calculate
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();bars=[Bar(**b) for b in json.loads(a.bars.read_text())]
    a.output.write_text(json.dumps({'status':'RESEARCH_RULES_SUSPENDED','signals':evaluate(bars,calculate(bars))},ensure_ascii=False,indent=2))
    print('Research result saved; no orders/notifications.')
