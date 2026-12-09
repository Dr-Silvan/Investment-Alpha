"""Causal Discount entry rules derived from BigBeluga's price-zone concept.

NOT a literal port of the drawing script. See docs/discount-rules.md.
Reference: BigBeluga, Premium & Discount Delta Volume (CC BY-NC-SA 4.0).
No AVWAP state or volume-delta filter is applied.
"""
from dataclasses import dataclass
import math
from engine import calculate

VERSION = 'discount-causal-v5-rsi'

@dataclass(frozen=True)
class DiscountRules:
    periods: tuple = (50, 200)
    atr_period: int = 200
    width_atr: float = 0.8
    suspicion_atr: float = 1.0
    suspicion_range_fraction: float = 0.10
    rsi_period: int = 14
    rsi_oversold: float = 30.0

    def validate(self):
        if not self.periods or len(set(self.periods)) != len(self.periods):
            raise ValueError('Periods must be distinct')
        if any(not isinstance(n, int) or n < 2 for n in self.periods):
            raise ValueError('Invalid lookbacks')
        if not isinstance(self.rsi_period,int) or self.rsi_period<2:
            raise ValueError('Invalid RSI length')
        if not math.isfinite(self.rsi_oversold) or not 0<self.rsi_oversold<100:
            raise ValueError('Invalid RSI threshold')
        if self.atr_period < 2:
            raise ValueError('Invalid ATR length')
        if any(not math.isfinite(v) or v <= 0 for v in (self.width_atr,self.suspicion_atr)):
            raise ValueError('Invalid ATR multipliers')
        if not math.isfinite(self.suspicion_range_fraction) or not 0 < self.suspicion_range_fraction <= 1:
            raise ValueError('Invalid suspicion range fraction')


def atr_series(bars, length):
    values=[]; seed=[]; atr=None
    for i,b in enumerate(bars):
        tr=b.high-b.low if i==0 else max(b.high-b.low,abs(b.high-bars[i-1].close),abs(b.low-bars[i-1].close))
        if atr is None:
            seed.append(tr)
            if len(seed)==length:atr=sum(seed)/length
        else:atr=(atr*(length-1)+tr)/length
        values.append(atr)
    return values


def rsi_series(bars,length=14):
    # Same Wilder RMA and flat-series policy as supplemental.series; close only.
    from supplemental import rma
    changes=[None]+[bars[i].close-bars[i-1].close for i in range(1,len(bars))] if bars else []
    up=rma([None if x is None else max(x,0) for x in changes],length)
    down=rma([None if x is None else max(-x,0) for x in changes],length)
    return [None if a is None or b is None or a+b==0 else 100*a/(a+b) for a,b in zip(up,down)]

def evaluate(bars, rules=DiscountRules()):
    """Previous-session boundaries; touch/below plus close RSI <=30 buys, no latch.

    Proximity suspicion alerts on band entry; daily buys always take priority.
    Same-session delivery retry deduplication belongs to notify_signals, not here.
    """
    rules.validate()
    calculate(bars)
    atrs=atr_series(bars,rules.atr_period)
    rsis=rsi_series(bars,rules.rsi_period)
    near={n:False for n in rules.periods}
    result=[]
    for i,b in enumerate(bars):
        day=dict(date=b.date,version=VERSION,events=[],layers=[])
        for n in rules.periods:
            atr=atrs[i-1] if i else None
            row=dict(period=n,as_of=bars[i-1].date if i else None,
                     top=None,bottom=None,atr=atr,event=None,rsi=rsis[i],
                     rsi_period=rules.rsi_period,rsi_oversold=rules.rsi_oversold)
            if i<n or atr is None or atr<=0:
                row['status']='WARMUP'
            else:
                top=min(x.low for x in bars[i-n:i]);bottom=top-rules.width_atr*atr
                premium_bottom=max(x.high for x in bars[i-n:i])
                span=premium_bottom-top
                proximity_width=min(rules.suspicion_atr*atr,rules.suspicion_range_fraction*span)
                proximity_top=top+proximity_width
                distance=(b.low-top)/atr
                row.update(top=top,bottom=bottom,low_distance_atr=distance,
                           proximity_top=proximity_top,premium_bottom=premium_bottom,
                           proximity_width=proximity_width,range_position=(b.low-top)/span if span>0 else None,
                           price_condition='BELOW_OR_TOUCH' if b.low<=top else 'NEAR' if b.low<=proximity_top else 'FAR')
                if b.low<=top:
                    contact='TOP_TOUCH' if b.high>=top else 'GAP_BELOW_TOP' if b.high>=bottom else 'GAP_BELOW_BOX'
                    oversold=rsis[i] is not None and math.isfinite(rsis[i]) and 0<=rsis[i]<=rules.rsi_oversold
                    kind='BUY_CANDIDATE' if oversold else 'SUSPICION_STARTED'
                    day['events'].append(dict(kind=kind,rule=f'DISCOUNT_{n}',period=n,
                        date=b.date,as_of=bars[i-1].date,version=VERSION,contact=contact,
                        top=top,bottom=bottom,atr=atr,open=b.open,high=b.high,low=b.low,close=b.close,
                        rsi=rsis[i],rsi_period=rules.rsi_period,rsi_oversold=rules.rsi_oversold,
                        oversold=oversold,suspicion_reason=None if oversold else "RSI_UNAVAILABLE" if rsis[i] is None else "RSI_NOT_OVERSOLD"))
                    row.update(status=kind,event=contact,oversold=oversold)
                    near[n]=False
                elif b.low<=proximity_top:
                    row['status']='SUSPICION_CONTINUES' if near[n] else 'SUSPICION_STARTED'
                    if not near[n]:
                        day['events'].append(dict(kind='SUSPICION_STARTED',rule=f'DISCOUNT_{n}_NEAR',
                            period=n,date=b.date,as_of=bars[i-1].date,version=VERSION,
                            contact='NEAR_ABOVE',top=top,bottom=bottom,atr=atr,
                            low=b.low,close=b.close,low_distance_atr=distance,
                            proximity_top=proximity_top,proximity_width=proximity_width,
                            premium_bottom=premium_bottom,range_fraction=rules.suspicion_range_fraction,
                            atr_limit=rules.suspicion_atr))
                    near[n]=True
                else:
                    row['status']='ARMED'
                    near[n]=False
            day['layers'].append(row)
        result.append(day)
    return result
