import json,itertools
from pathlib import Path
DESIGN=json.loads(Path(__file__).with_name('design.json').read_text())
COMBOS=[()]+[(k,) for k in DESIGN['conditions']]
for a,b in DESIGN['pair_cross_products']:COMBOS+=list(itertools.product(a,b))
COMBOS+=list(map(tuple,DESIGN['triples']))+list(map(tuple,DESIGN['explicit_pairs']))
SPEC={f'SW{i:03}':list(c) for i,c in enumerate(COMBOS)}

def divergences(bars,values):
 out=[];last={'low':None,'high':None};pairs={'low':None,'high':None}
 for t,b in enumerate(bars):
  p=t-2
  if p>=2:
   for side in last:
    v=getattr(bars[p],side);neighbors=[getattr(bars[j],side) for j in range(p-2,p+3) if j!=p]
    if (all(v<x for x in neighbors) if side=='low' else all(v>x for x in neighbors)):
     old=last[side];last[side]=p;pairs[side]=None
     if old is not None and 5<=p-old<=60 and values[old] is not None and values[p] is not None:
      delta=v-getattr(bars[old],side);dv=values[p]-values[old]
      kind=('regular_bullish' if delta<0 and dv>0 else 'hidden_bullish' if delta>0 and dv<0 else None) if side=='low' else ('regular_bearish' if delta>0 and dv<0 else 'hidden_bearish' if delta<0 and dv>0 else None)
      pairs[side]=dict(pivot_dates=[bars[old].date,bars[p].date],confirmation_date=b.date,price_values=[getattr(bars[old],side),v],indicator_values=[values[old],values[p]],divergence_type=kind,confirmed=t,pivot=p,invalidated_at=None)
  snapshot={}
  for side,item in pairs.items():
   if item:
    boundary=item['price_values'][1]
    if item['invalidated_at'] is None and (b.low<boundary if side=='low' else b.high>boundary):item['invalidated_at']=b.date
    z=dict(item);z['age_sessions']=t-z['confirmed'];z['validity']=z['age_sessions']<10 and z['invalidated_at'] is None;snapshot[side]=z
  out.append(snapshot)
 return out

def features(bars,ind):
 from supplemental import ema,sma
 c=[b.close for b in bars];v=[b.volume for b in bars];n=len(bars)
 e20,e50,a200=ema(c,20),ema(c,50),sma(c,200)
 raw=[None if i<13 or max(b.high for b in bars[i-13:i+1])==min(b.low for b in bars[i-13:i+1]) else 100*(bars[i].close-min(b.low for b in bars[i-13:i+1]))/(max(b.high for b in bars[i-13:i+1])-min(b.low for b in bars[i-13:i+1])) for i in range(n)]
 k=sma(raw,3);d=sma(k,3)
 mf=[0 if b.high==b.low else (2*b.close-b.high-b.low)/(b.high-b.low)*b.volume for b in bars]
 cmf=[sum(mf[i-19:i+1])/sum(v[i-19:i+1]) if i>=19 and all(x>0 for x in v[i-19:i+1]) else None for i in range(n)]
 hist=[a-b for a,b in zip(ind['MACD'],ind['MACD_signal'])]
 ds={prefix:divergences(bars,values) for prefix,values in [('DR',ind['RSI']),('DF',cmf),('DO',ind['OBV']),('DM',hist),('DS',k)]}
 out=[]
 for i,b in enumerate(bars):
  f={x:None for x in DESIGN['conditions']}
  if i>=220:
   span=b.high-b.low;pos=(b.close-b.low)/span if span else 0;body=abs(b.close-b.open)/span if span else 0;wick=(min(b.open,b.close)-b.low)/span if span else 0
   f.update(C1=span>0 and pos>=.7,C2=span>0 and b.close>b.open and body>=.5 and pos>=.7,C3=span>0 and wick>=.4 and pos>=.65)
   r=ind['RSI'];o=ind['OBV'];oe=ind['OBV_ema'];m=ind['MACD'];sig=ind['MACD_signal']
   if all(r[j] is not None for j in [i,i-1,i-3]):f.update(R1=40<=r[i]<70 and r[i]>r[i-3],R2=r[i-1]<=30<r[i],R3=30<r[i]<50 and r[i]>r[i-3])
   if all(x>0 for x in v[i-20:i+1]):
    avg=sum(v[i-20:i])/20;f.update(V1=v[i]>=1.2*avg,V2=v[i]>=1.5*avg,V3=sum(v[j] for j in range(i-4,i+1) if c[j]>c[j-1])>sum(v[j] for j in range(i-4,i+1) if c[j]<c[j-1]))
   if cmf[i] is not None and cmf[i-3] is not None:f.update(F1=cmf[i]>0,F2=cmf[i]>cmf[i-3],F3=cmf[i]>0 and cmf[i]>cmf[i-3])
   f.update(O1=o[i]>oe[i],O2=oe[i]>oe[i-5],O3=o[i]>max(o[i-10:i]),M1=m[i]>sig[i],M2=hist[i]>hist[i-1]>hist[i-2],M3=m[i-1]<=sig[i-1] and m[i]>sig[i],A1=c[i]>e50[i] and e50[i]>e50[i-10],A2=c[i]>a200[i] and a200[i]>a200[i-20],A3=c[i]>e20[i] and e20[i]>e20[i-5])
   if all(x is not None for x in [k[i],d[i],k[i-1],d[i-1],k[i-3]]):f.update(S1=k[i]>d[i] and k[i]<80,S2=k[i-1]<=d[i-1] and k[i]>d[i] and min(k[i-1],d[i-1])<20,S3=k[i]>d[i] and 20<k[i]<80 and k[i]>k[i-3])
  for prefix,data in ds.items():
   lo=data[i].get('low');hi=data[i].get('high')
   for suffix,kind in [('B','regular_bullish'),('H','hidden_bullish')]:f[prefix+suffix]=(lo['divergence_type']==kind if lo and lo['validity'] else None)
   f[prefix+'N']=hi['divergence_type'] is None if hi and hi['validity'] else None
  out.append(dict(conditions=f,divergence={p:a[i] for p,a in ds.items()}))
 return out

def decisions(bars,states,sw,di,la,ind):
 fs=features(bars,ind)
 return [[(name,'Swing') for name,conds in SPEC.items() if all(fs[i]['conditions'][k] is True for k in conds)] if sw[i].get('event')=='BUY_CANDIDATE' else [] for i in range(len(bars))]
