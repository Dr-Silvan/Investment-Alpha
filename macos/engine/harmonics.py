# This Source Code Form is subject to MPL-2.0: https://mozilla.org/MPL/2.0/
# Derived from reees/TA/85 and Obj_XABCD_Harmonic/10. See reference manifest.
"""Causal pattern evidence. No simulated orders or copied Pine success rates.

Observation profile: completed D pivots only contribute directional evidence;
XABC candidates are visible but do not vote. Entry/stop backtesting is not run.
"""
from copy import deepcopy
from functools import lru_cache
from harmonic_math import NAMES, valid_types, score, symmetry

VERSION='harmonics-daily-observation-v1'
PARAMETERS=dict(pivot_lengths=[3,20],trailing_bars=1,ratio_error_pct=15,
                asymmetry_pct=250,score_minimum=.90,weights=[4,2,3],
                candidate_votes=False,target_backtest=False,complete_expiry_pattern_lengths=.5)


def pivots(values,left,right,high=False):
    """Rightmost equal extreme; output resides on confirmation bar."""
    out=[None]*len(values)
    for confirm in range(left+right,len(values)):
        j=confirm-right;x=values[j]
        before=values[j-left:j];after=values[j+1:confirm+1]
        if ((x>=max(before) and x>max(after)) if high else (x<=min(before) and x<min(after))):
            out[confirm]=x
    return out


def find_xabc(high,low,pl,ph,conf,n,length):
    """TA85 bullish search, also used under exact sign inversion for bearish."""
    c=start=None;highest=float('-inf')
    for i in range(length+1):
        if n-i<0:break
        highest=max(highest,high[n-i])
        value=conf[n-i]
        if value is not None:
            if value>=highest:c=(n-1-i,value);start=1+i
            break
    if c is None:return None
    hs=float('-inf');ls=float('inf')
    for i in range(start,length+1):
        if n-i>=0:hs=max(hs,high[n-i]);ls=min(ls,low[n-i])
    found=[]
    for i in range(start,min(length*25,n)+1):
        k=n-i-length
        if k>=0:hs=max(hs,high[k]);ls=min(ls,low[k])
        pvlo,pvhi=pl[n-i],ph[n-i]
        if len(found)==0:
            if hs>c[1]:break
            if pvhi is not None:
                if pvhi>c[1]:break
            elif pvlo is not None:
                if pvlo>c[1] or ls<pvlo:break
                found.append((k,pvlo));hs=float('-inf');ls=float('inf')
        elif len(found)==1:
            if ls<found[0][1]:break
            if pvlo is not None:
                if pvlo<found[0][1]:break
            elif pvhi is not None:
                if pvhi<found[0][1] or hs>pvhi:break
                found.append((k,pvhi));hs=float('-inf');ls=float('inf')
        else:
            if hs>found[1][1]:break
            if pvhi is not None:
                if pvhi>found[1][1]:break
            elif pvlo is not None:
                if pvlo>found[1][1] or ls<pvlo:break
                return [(k,pvlo),found[1],found[0],c]
    return None


def _key(bull,tp,points):
    return ('bull' if bull else 'bear')+'|'+str(tp)+'|'+'|'.join(str(p[0]) for p in points[:4])


def _record(bull,tp,points,n,dates,stage):
    numbers=score(tp,points)
    if numbers is None:return None
    return dict(pattern_id=_key(bull,tp,points),type=NAMES[tp-1],type_id=tp,
                direction='bullish' if bull else 'bearish',stage=stage,
                points=[dict(label='XABCD'[j],index=k,date=dates[k],price=y) for j,(k,y) in enumerate(points)],
                detected_session=dates[n],detected_index=n,pivot_session=dates[points[-1][0]],
                **numbers)


@lru_cache(maxsize=32)
def _timeline(rows):
    """Rows are immutable bar tuples; cache stores no files and no clock."""
    dates=[r[0] for r in rows];high=[r[2] for r in rows];low=[r[3] for r in rows]
    prepared={}
    for bull in (True,False):
        h=high if bull else [-x for x in low];l=low if bull else [-x for x in high]
        for length in range(3,21):
            prepared[bull,length]=(h,l,pivots(l,length,length),pivots(h,length,length,True),pivots(h,length,1,True))
    inc={};complete={};history=[];seen_candidates=set();last_confirmed={}
    for n in range(len(rows)):
        events=[]
        # Expiry/invalidation is explicit; no historic snapshot is rewritten.
        for key,r in list(inc.items()):
            c=r['points'][3];x=r['points'][0]
            expiry=c['index']+int((c['index']-x['index'])/3*3.5)
            invalid=(high[n]>c['price'] or low[n]<r['prz_low']) if r['direction']=='bullish' else (low[n]<c['price'] or high[n]>r['prz_high'])
            if n>expiry or invalid:del inc[key]
        for key,r in list(complete.items()):
            d=r['points'][4];x=r['points'][0]
            breach=low[n]<d['price'] if r['direction']=='bullish' else high[n]>d['price']
            if n>d['index']+int((d['index']-x['index'])*.5) or breach:
                del complete[key]
                if breach:
                    candidate=deepcopy(r);candidate['points']=candidate['points'][:4];candidate['stage']='candidate'
                    inc[key]=candidate
        for bull in (True,False):
            for length in range(3,21):
                h,l,pl,ph,conf=prepared[bull,length]
                found=find_xabc(h,l,pl,ph,conf,n,length)
                if found is None:continue
                pts=found if bull else [(k,-y) for k,y in found]
                for tp in valid_types(pts):
                    key=_key(bull,tp,pts)
                    # Same XAB with changed C replaces only the candidate.
                    for old,r in list(inc.items()):
                        if r['direction']==('bullish' if bull else 'bearish') and [p['index'] for p in r['points'][:3]]==[p[0] for p in pts[:3]] and r['points'][3]['index']!=pts[3][0]:del inc[old]
                    if key in inc or key in complete:continue
                    r=_record(bull,tp,pts,n,dates,'candidate')
                    if r is None:continue
                    # C-entry is not simulated: record all candidates for context.
                    inc[key]=r
                    if r['score']>=.9 and key not in seen_candidates:events.append(dict(code='HARMONIC_CANDIDATE',direction=r['direction'],pattern_id=key,session=dates[n]))
                    seen_candidates.add(key)
        d=n-1
        if d>=3:
            # main.checkForValidD uses strict violation, allowing equal neighbors.
            low_ok=all(low[j]>=low[d] for j in range(d-3,n+1) if j!=d)
            high_ok=all(high[j]<=high[d] for j in range(d-3,n+1) if j!=d)
            for key,r in list(inc.items())+list(complete.items()):
                bull=r['direction']=='bullish';c=r['points'][3];x=r['points'][0]
                if not (low_ok if bull else high_ok) or d<=c['index']:continue
                if d>c['index']+int((c['index']-x['index'])/3*3.5):continue
                y=low[d] if bull else high[d]
                between=range(c['index']+1,n)
                if bull and (y>min(low[j] for j in between) or c['price']<max(high[j] for j in between)):continue
                if not bull and (y<max(high[j] for j in between) or c['price']>min(low[j] for j in between)):continue
                pts=[(p['index'],p['price']) for p in r['points'][:4]]+[(d,y)]
                if r['type_id'] not in valid_types(pts):continue
                new=_record(bull,r['type_id'],pts,n,dates,'confirmed')
                if new is None or new['score']<.9:continue
                old=last_confirmed.get(key)
                if old:
                    old_d=old['points'][4]
                    deeper=y<old_d['price'] if bull else y>old_d['price']
                    if not deeper or new['score']<old['score']:continue
                new['revision']=old.get('revision',1)+1 if old else 1
                complete[key]=new;last_confirmed[key]=new;inc.pop(key,None)
                events.append(dict(code='HARMONIC_UPDATED' if old else 'HARMONIC_CONFIRMED',
                                   direction=new['direction'],pattern_id=key,revision=new['revision'],session=dates[n]))
        current=[r for r in complete.values() if r['score']>=.9]
        directions={r['direction'] for r in current}
        state='conflict' if len(directions)>1 else next(iter(directions)) if directions else 'neutral'
        history.append(dict(state=state,events=events,patterns=deepcopy(current),
                            candidates=deepcopy([r for r in inc.values() if r['score']>=.9])))
    return tuple(history)


def timeline(bars):
    from engine import calculate
    calculate(bars)
    rows=tuple((b.date,b.open,b.high,b.low,b.close,b.volume) for b in bars)
    return deepcopy(_timeline(rows))


def analyze(bars):
    if len(bars)<40:
        return dict(status='missing',state=None,events=[],patterns=[],candidates=[],reason_codes=['HARMONIC_WARMUP_40'])
    latest=timeline(bars)[-1]
    return dict(status='valid',**latest,reason_codes=['HARMONIC_OBSERVATION_PROFILE'],
                version=VERSION,parameters=deepcopy(PARAMETERS),
                policy='observation_profile_not_original_entry_backtest',pine_runtime_parity=False)


def narrative(result):
    """Readable conditional scenarios. PRZ contact is not a primary buy signal."""
    if result.get('status')!='valid':return '하모닉스를 판단할 일봉 자료가 아직 충분하지 않습니다.'
    rows=result.get('patterns',[])+result.get('candidates',[])
    if not rows:return '현재 추적할 만한 하모닉스 패턴이 없습니다.'
    names=list(dict.fromkeys(('상승 ' if p['direction']=='bullish' else '하락 ')+p['type'] for p in rows))
    lines=['현재 '+', '.join(names)+' 패턴을 추적하고 있습니다.']
    for name in names:
        group=[p for p in rows if ('상승 ' if p['direction']=='bullish' else '하락 ')+p['type']==name]
        p=max(group,key=lambda x:x['score']);zone=f'${p["prz_low"]:,.2f}–${p["prz_high"]:,.2f}'
        if p['stage']=='confirmed':
            lines.append(f'{name}는 D점까지 확인됐습니다. 잠재 반전 구간은 {zone}이며, '+('상승 반전' if p['direction']=='bullish' else '하락 반전')+' 관찰 근거입니다.')
        else:
            lines.append(f'{name}는 X→A→B→C까지 형성됐으며, 다음 D점의 후보 가격대는 {zone}입니다.'
                         +(f' 같은 유형 {len(group)}개 중 점수가 가장 높은 경로입니다.' if len(group)>1 else ''))
    lines.append('이 가격대는 D점 완성을 관찰할 구간입니다. 도달만으로 매수가 확정되지는 않습니다. 새 상승 패턴이 후속 봉으로 처음 확정되고 하락 패턴과 충돌하지 않을 때 별도 매수 후보 알림을 보냅니다.')
    return '\n'.join(lines)


def describe(result,detail=False):
    if result['status']!='valid':return 'Harmonics 일봉 준비 대기'
    labels={'bullish':'상승','bearish':'하락','conflict':'상승·하락 상충','neutral':'확정 방향 없음'}
    text=f"Harmonics {labels[result['state']]} · 확정 {len(result['patterns'])}개 / 후보 {len(result['candidates'])}개"
    if detail:
        for p in result['patterns']+result['candidates']:
            stage='확정' if p['stage']=='confirmed' else '미완성 후보 · 방향 집계 제외'
            direction='상승' if p['direction']=='bullish' else '하락'
            text+=f"\n{direction} {p['type']} · {stage} · 점수 {p['score']*100:.1f}점"
            text+=f"\n감지 {p['detected_session']} / 극점 {p['pivot_session']} · PRZ ${p['prz_low']:.2f}–${p['prz_high']:.2f}"
            text+='\n'+' · '.join(f"{v['label']} {v['date']} ${v['price']:.2f}" for v in p['points'])
    text+='\n확정 방향은 원본의 진입 시간창(패턴 길이의 0.5배) 안에서만 집계합니다.'
    text+='\n관측용 재현 · 점수는 승률이 아니며 원본 체결·백테스트는 실행하지 않습니다.'
    return text
