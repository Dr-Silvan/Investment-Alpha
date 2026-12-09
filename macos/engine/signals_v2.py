"""Research signal draft. No notifications/orders. Numeric limits are provisional.
Only the same-anchor close recovery branch is implemented as a buy candidate.
Below-VWAP reversal exceptions remain review-only.
Usage: research only. Not used by the app, scheduled scan or alerts; only audit_history.py (manual CLI) imports it.
"""
from dataclasses import dataclass, asdict
from engine import Bar, State

@dataclass(frozen=True)
class Rules:
    # Exploration value, NOT a calibrated or user-approved production threshold.
    max_above_vwap: float = .01
    min_close_position: float = .5
    version: str = 'recovery-draft-v2'


def evaluate(bars: list[Bar], states: list[State], rules: Rules = Rules()):
    if len(bars) != len(states):
        raise ValueError('Bars/states must align')
    if not 0 <= rules.min_close_position <= 1:
        raise ValueError('Invalid provisional close position limit')
    if not 0 < rules.max_above_vwap < 1:
        raise ValueError('Invalid provisional extension limit')
    output=[]; anchor=None;watch=False;triggered=False;previous_below=None;watch_since=None;watch_index=None
    for index,(b,s) in enumerate(zip(bars,states)):
        if b.date != s.date or b.close != s.close:
            raise ValueError('Bars/states must align by date and price')
        key=(s.anchor_date,s.anchor_price,s.anchor_label)
        eligible=s.direction==1 and s.anchor_label in {'HL','LL'} and s.vwap is not None and s.vwap>0 and b.volume>0
        if not eligible:
            anchor=None;watch=False;triggered=False;previous_below=None;watch_since=None;watch_index=None
            output.append(dict(date=b.date,event='INACTIVE',reason='상승 HL/LL 선 또는 유효 거래량 없음',rule=rules.version))
            continue
        if key != anchor:
            anchor=key;watch=False;triggered=False;previous_below=None;watch_since=None;watch_index=None
        below=b.close<s.vwap
        distance=b.close/s.vwap-1
        event='NONE';reason='새 신호 없음'
        # New anchor starts its own observation; does not reuse an old line's signal.
        if below and previous_below is not True:
            watch=True;triggered=False;watch_since=b.date;watch_index=index
            event='SUSPICION_STARTED';reason='상승 HL/LL VWAP 아래 종가 형성'
        elif watch and below:
            event='SUSPICION_CONTINUES';reason='VWAP 아래에서 관찰 유지'
        elif watch:
            if b.close<=s.vwap:
                event='SUSPICION_CONTINUES';reason='VWAP와 같은 종가: 상방 회복 미확정'
            elif distance>rules.max_above_vwap:
                event='REVIEW_EXTENDED';reason='VWAP 회복했으나 임시 추격 제한 초과'
            elif b.low>=s.vwap:
                event='REVIEW_NO_RETEST';reason='종가는 VWAP 위이나 당일 저가가 기준선 아래에 닿지 않음'
            elif (b.close-b.low)/(b.high-b.low) < rules.min_close_position:
                event='REVIEW_WEAK_CLOSE';reason='저가 이후 회복했으나 종가가 당일 범위 하단에 위치'
            elif not triggered:
                event='BUY_CANDIDATE';reason='관찰 후 저가가 VWAP 아래에 위치하고 종가가 위로 회복; 봉 색·시가 위치 무관'
                watch=False;triggered=True
        elif triggered:
            event='NONE';reason='같은 회복 구간에서 이미 매수 후보 발생'
        output.append(dict(date=b.date,event=event,reason=reason,close=b.close,
                           vwap=s.vwap,distance_pct=distance*100,anchor_date=s.anchor_date,
                           anchor_label=s.anchor_label,rule=rules.version,
                           observation_started=watch_since,
                           bars_since_observation=None if watch_index is None else index-watch_index,
                           provisional_extension_pct=rules.max_above_vwap*100,
                           close_position=(b.close-b.low)/(b.high-b.low) if b.high>b.low else None,
                           provisional_min_close_position=rules.min_close_position,
                           unresolved_below_vwap_branch=bool(watch and below)))
        previous_below=below
    return output

if __name__=='__main__':
    import argparse,json
    from pathlib import Path
    from engine import calculate
    p=argparse.ArgumentParser(description='Research only: inspect historical candidate signals')
    p.add_argument('bars',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--max-above-vwap',type=float,default=.01)
    a=p.parse_args();bars=[Bar(**b) for b in json.loads(a.bars.read_text())]
    result=evaluate(bars,calculate(bars),Rules(max_above_vwap=a.max_above_vwap))
    a.output.write_text(json.dumps({'status':'RESEARCH_DRAFT_NOT_LIVE','signals':result},ensure_ascii=False,indent=2))
    print('Research result saved. No order or notification sent.')
