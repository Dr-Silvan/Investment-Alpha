"""Causal daily evidence; no orders and no changes to primary signals.

Policy v1 is an explicit derived interpretation, not a certified book/Pine port.
See docs/supplemental-v1.md for rule provenance and unavailable features.
"""
import math
from engine import calculate

VERSION = 'evidence-daily-v1.2-stochastic-episodes'
NAMES = ('RSI', 'Stochastic', 'MACD', 'CMF', 'OBV', 'Harmonics')
ICONS = {'buy':'🟢', 'wait':'🟡', 'sell':'🔴', 'missing':'⚪'}


def ema(values, n):
    out=[]; value=None
    for x in values:
        if x is None:
            out.append(None); continue
        value=x if value is None else value+2/(n+1)*(x-value)
        out.append(value)
    return out


def sma(values, n):
    return [sum(values[i-n+1:i+1])/n if i>=n-1 and all(x is not None for x in values[i-n+1:i+1]) else None for i in range(len(values))]


def rma(values, n):
    out=[]; seed=[]; value=None
    for x in values:
        if x is None:
            out.append(None);continue
        if value is None:
            seed.append(x)
            if len(seed)==n:value=sum(seed)/n
        else:value=(value*(n-1)+x)/n
        out.append(value)
    return out


def series(bars):
    calculate(bars)  # same strict OHLCV/date validation as the primary engine
    c=[b.close for b in bars];v=[b.volume for b in bars]
    changes=[None]+[c[i]-c[i-1] for i in range(1,len(c))]
    up=rma([None if x is None else max(x,0) for x in changes],14)
    down=rma([None if x is None else max(-x,0) for x in changes],14)
    rsi=[None if a is None or b is None or a+b==0 else 100*a/(a+b) for a,b in zip(up,down)]
    raw=[];mf=[];tr=[];plus=[None];minus=[None];obv=[];total=0
    for i,b in enumerate(bars):
        window=bars[max(0,i-24):i+1];hi=max(x.high for x in window);lo=min(x.low for x in window)
        raw.append(100*(b.close-lo)/(hi-lo) if i>=24 and hi>lo else None)
        mf.append(0 if b.high==b.low else (2*b.close-b.high-b.low)/(b.high-b.low)*b.volume)
        tr.append(b.high-b.low if i==0 else max(b.high-b.low,abs(b.high-c[i-1]),abs(b.low-c[i-1])))
        if i:
            u=b.high-bars[i-1].high;d=bars[i-1].low-b.low
            plus.append(u if u>0 and u>d else 0);minus.append(d if d>0 and d>u else 0)
            total+=(1 if c[i]>c[i-1] else -1 if c[i]<c[i-1] else 0)*b.volume
        obv.append(total)
    k=sma(raw,5);d=sma(k,5)
    fast=ema(c,12);slow=ema(c,26);macd=[a-b for a,b in zip(fast,slow)];sig=ema(macd,9)
    cmf=[sum(mf[i-20:i+1])/sum(v[i-20:i+1]) if i>=20 and sum(v[i-20:i+1])>0 else None for i in range(len(bars))]
    atr=rma(tr,14);p=rma(plus,14);m=rma(minus,14)
    dx=[None if a is None or b is None else 100*abs(a-b)/(a+b) if a+b else 0 for a,b in zip(p,m)]
    return dict(RSI=rsi,Stochastic=k,D=d,MACD=macd,MACD_signal=sig,CMF=cmf,OBV=obv,OBV_ema=ema(obv,20),ATR=atr,ADX=rma(dx,14),EMA21=ema(c,21),SMA200=sma(c,200))


def divergence(bars, values):
    """Strict 3/3 price pivots; signal time is pivot+3, never the pivot date.

    Consecutive same-kind pivots 5..60 bars apart. Expires after ten bars
    (confirmation day plus nine). Any later breach of second pivot invalidates.
    Bull and bear coexistence is resolved by the voting layer as conflict/wait.
    """
    n=len(bars);found=[]
    for side in ('buy','sell'):
        prices=[b.low if side=='buy' else b.high for b in bars];pivots=[]
        for j in range(3,n-3):
            neighbors=prices[j-3:j]+prices[j+1:j+4]
            if (prices[j]<min(neighbors) if side=='buy' else prices[j]>max(neighbors)):
                pivots.append(j)
        for a,b in zip(pivots,pivots[1:]):
            confirm=b+3
            if not (5<=b-a<=60 and n-1-confirm<10) or values[a] is None or values[b] is None:continue
            bull=prices[b]<prices[a] and values[b]>values[a]
            bear=prices[b]>prices[a] and values[b]<values[a]
            breached=any(x<prices[b] if side=='buy' else x>prices[b] for x in prices[b+1:])
            if (bull if side=='buy' else bear) and not breached:
                found.append(dict(vote=side,first=bars[a].date,second=bars[b].date,confirmed=bars[confirm].date,
                                  first_price=prices[a],second_price=prices[b],first_value=values[a],second_value=values[b]))
    return found


def eligible(row):
    return (row.get('event') in ('BUY_CANDIDATE','SUSPICION_STARTED','SUSPICION_CONTINUES')
            or row.get('mechanical_suspicion',False) or bool(row.get('discount',{}).get('events'))
            or any(x.get('status')=='SUSPICION_CONTINUES' for x in row.get('discount',{}).get('layers',[])))


def missing(reason, session=''):
    return dict(version=VERSION,session=session,indicators=[dict(name=n,vote='missing',reason=reason,values={},divergences=[]) for n in NAMES],
                counts=dict(buy=0,wait=0,sell=0,missing=6),context={},policy='derived',status='unavailable')


def analyze(bars):
    if len(bars)<200:return missing('200개 일봉 준비 대기',bars[-1].date if bars else '')
    s=series(bars);items=[]
    from stochastic_rules import stochastic_events
    stoch_codes={e["code"] for e in stochastic_events(s["Stochastic"],s["D"])[-1]}
    for name in NAMES:
        if name=='Harmonics':
            from harmonics import analyze as harmonic_analyze, describe as harmonic_describe
            harmonic = harmonic_analyze(bars)
            vote = {'bullish':'buy','bearish':'sell','neutral':'wait','conflict':'wait',None:'missing'}[harmonic['state']]
            items.append(dict(name=name,vote=vote,reason=harmonic_describe(harmonic,detail=True),
                              values={'confirmed_patterns':len(harmonic['patterns']),
                                      'candidate_patterns':len(harmonic['candidates'])},
                              divergences=[],harmonics=harmonic));continue
        x=s[name][-1];prev=s[name][-2];bull=[];bear=[]
        div=divergence(bars,s[name]);vals={'current':x,'previous':prev}
        reason=None
        if x is None or prev is None:reason='유효한 지표 값 부족'
        elif name=='Stochastic' and (s['D'][-1] is None or s['D'][-2] is None):reason='D 평활 값 준비 대기'
        elif name in ('CMF','OBV') and any(b.volume<=0 for b in bars[-21:]):reason='최근 21일 거래량 누락 또는 0'
        elif name=='CMF' and any(bars[i].low>bars[i-1].high or bars[i].high<bars[i-1].low for i in range(len(bars)-21,len(bars))):
            reason='최근 21일 가격 갭 존재: CMF 해석 보류'
        if reason:
            items.append(dict(name=name,vote='missing',reason=reason,values=vals,divergences=div));continue
        if name=='RSI':
            if prev<=30<x:bull.append('RSI가 30을 상향 회복')
            if prev>=70>x:bear.append('RSI가 70을 하향 이탈')
        elif name=='Stochastic':
            # One of the book alternatives: both lines recover/leave 20/80.
            d=s['D'][-1];pd=s['D'][-2];vals.update(D=d,previous_D=pd)
            if d is not None and pd is not None:
                if 'RECOVER20' in stoch_codes:bull.append('K·D 공동 과매도 이후 처음으로 모두 20 위로 회복')
                if 'LEAVE80' in stoch_codes:bear.append('K·D 공동 과매수 이후 처음으로 모두 80 아래로 이탈')
        elif name=='MACD':
            line=s['MACD_signal'][-1];vals['signal']=line
            if x>line:bull.append('MACD가 신호선 위')
            if x<line:bear.append('MACD가 신호선 아래')
        elif name=='CMF':
            if x>0:bull.append('CMF21 양수: 매수 압력 근거')
            if x<0:bear.append('CMF21 음수: 매도 압력 근거')
        elif name=='OBV':
            line=s['OBV_ema'][-1];old=s['OBV_ema'][-2];vals['ema20']=line
            if x>line and line>old:bull.append('OBV가 상승 중인 EMA20 위')
            if x<line and line<old:bear.append('OBV가 하락 중인 EMA20 아래')
        for ev in div:
            (bull if ev['vote']=='buy' else bear).append(f"{ev['confirmed']} 확정 {'상승' if ev['vote']=='buy' else '하락'} 다이버전스")
        vote='wait' if bool(bull)==bool(bear) else 'buy' if bull else 'sell'
        why=' / '.join(bull+bear) or '현재 방향 조건 미충족'
        if bull and bear:why='상충하여 관망: '+why
        items.append(dict(name=name,vote=vote,reason=why,values=vals,divergences=div))
    import hashlib, json
    from dataclasses import asdict
    input_hash=hashlib.sha256(json.dumps([asdict(b) for b in bars],sort_keys=True,allow_nan=False).encode()).hexdigest()
    return dict(version=VERSION,session=bars[-1].date,input_sha256=input_hash,indicators=items,
                counts={k:sum(i['vote']==k for i in items) for k in ICONS},
                context={k:s[k][-1] for k in ('ATR','ADX','EMA21','SMA200')},policy='derived',status='partial')


def summary(evidence, detail=False):
    c=evidence['counts']
    result=f"보조 근거 · 🟢 매수 {c['buy']} / 🟡 관망 {c['wait']} / 🔴 매각 {c['sell']} / ⚪ 미판정 {c['missing']}"
    if detail:
        for i in evidence['indicators']:
            if i['name']=='Harmonics' and i.get('harmonics'):
                from harmonics import narrative
                result+='\n'+ICONS[i['vote']]+' Harmonics: '+narrative(i['harmonics'])
                continue
            value=i['values'].get('current');display='' if value is None else f' ({value:.2f})'
            result+=f"\n{ICONS[i['vote']]} {i['name']}{display}: {i['reason']}"
    return result+'\n지표별 1표 · 합계는 매매 명령이나 승률이 아닙니다.'
