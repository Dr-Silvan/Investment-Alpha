"""Read-only chart projection. Never scans, sends, or modifies operating data.
AVWAP © Zeiierman; Premium/Discount and delta concept © BigBeluga.
Derived causal display, CC BY-NC-SA 4.0. Not a reproduction of last-bar Pine objects.
"""
import argparse,json,re,sys
from pathlib import Path
from datetime import date

def chart(root,symbol,through=None,count=30):
    if not re.fullmatch(r'[A-Z0-9.^=-]{1,20}',symbol):raise ValueError('유효한 종목 티커가 아닙니다.')
    if count not in (30,60,90):raise ValueError('표시 기간을 확인해 주세요.')
    if through:date.fromisoformat(through)
    sys.path.insert(0,str(root))
    from engine import Bar,calculate
    from discount_signals import atr_series,DiscountRules
    rules=DiscountRules();rules.validate()
    saved=json.loads((root/'data/watchlist/history'/f'{symbol}.json').read_text())
    cutoff=saved['metadata'].get('calendar_completed_through')
    if not cutoff:raise ValueError('장 마감이 확인된 저장 자료가 없습니다.')
    end=min(through,cutoff) if through else cutoff
    bars=[Bar(**b) for b in saved['bars'] if b['date']<=end]
    if through and (not bars or bars[-1].date!=through):raise ValueError('해당 거래일의 저장 자료가 없습니다.')
    if len(bars)<201:raise ValueError('200일 지표를 계산할 과거 자료가 부족합니다.')
    states=calculate(bars);atrs=atr_series(bars,200)
    result=[]
    for i in range(max(200,len(bars)-count),len(bars)):
        b=bars[i];s=states[i];atr=atrs[i-1];zones=[]
        for n in (50,200):
            window=bars[i-n:i];lo=min(x.low for x in window);hi=max(x.high for x in window)
            zones.append(dict(period=n,discountTop=lo,discountBottom=lo-.8*atr,premiumBottom=hi,premiumTop=hi+.8*atr,
                              proximityTop=lo+min(rules.suspicion_atr*atr,rules.suspicion_range_fraction*(hi-lo))))
        result.append(dict(date=b.date,open=b.open,high=b.high,low=b.low,close=b.close,volume=b.volume,
                           vwap=s.vwap,direction=s.direction,changed=s.changed,zones=zones))
    deltas=[]
    for n in (50,200):
        window=bars[-n:];positive=sum(b.volume for b in window if b.close>b.open);negative=sum(b.volume for b in window if b.close<b.open)
        value=max(-100,min(100,100*(1-negative/positive))) if positive else None
        deltas.append(dict(period=n,value=value,positive=positive,negative=negative))
    return dict(ok=True,symbol=symbol,session=bars[-1].date,start=bars[0].date,calculationBars=len(bars),
                retrieved=saved['metadata'].get('retrieved_utc',''),bars=result,deltas=deltas,
                note='Zone은 각 거래일의 전일까지 계산 · AVWAP는 당일 마감값 · 추정 델타는 양봉/음봉 거래량 비율')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('symbol');p.add_argument('--through');p.add_argument('--count',type=int,default=30);a=p.parse_args()
    try:r=chart(a.root,a.symbol,a.through,a.count)
    except FileNotFoundError:r=dict(ok=False,error='저장된 가격 자료가 없습니다. 다음 자동 검사 후 다시 열어 주세요.')
    except Exception as e:r=dict(ok=False,error=str(e))
    print(json.dumps(r,ensure_ascii=False,allow_nan=False))
