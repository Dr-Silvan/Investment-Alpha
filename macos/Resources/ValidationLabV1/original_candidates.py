"""Predeclared research candidates, no optimization and no live notifications."""
SPEC={
 'B-D':'기준 Discount: 기존 매수', 'B-S':'기준 Swing: 기존 매수', 'B-L':'기준 Laser: 기존 매수',
 'D1':'Discount 과매도 이후 5거래일 내 RSI14 30 상향 돌파',
 'D2':'Discount 과매도 이후 5거래일 내 종가 > 전일 고가',
 'D3':'기존 Discount 매수 + CMF20 > 0',
 'S1':'기존 Swing 매수 다음날 종가 > 전날 신호 당시 AVWAP (고정선)',
 'S2':'기존 Swing 매수 + 종가 > EMA200 + EMA200 > 20거래일 전',
 'L1':'기존 Laser 매수 + EMA50 > 10거래일 전',
 'L2':'기존 Laser 매수 + 거래량 > 직전 20거래일 평균',
 'L3':'기존 Laser 매수 + OBV > OBV EMA20'}

def decisions(bars,states,sw,di,la,ind):
 from supplemental import ema
 n=len(bars);e200=ema([b.close for b in bars],200);e50=ema([b.close for b in bars],50)
 money=[0 if b.high==b.low else (2*b.close-b.high-b.low)/(b.high-b.low)*b.volume for b in bars]
 out=[[] for _ in bars];pending={};was={}
 for i,b in enumerate(bars):
  current={e['period'] for e in di[i].get('events',[]) if e.get('kind','BUY_CANDIDATE')=='BUY_CANDIDATE'}
  cmf=sum(money[max(0,i-19):i+1])/sum(x.volume for x in bars[max(0,i-19):i+1]) if i>=19 and sum(x.volume for x in bars[i-19:i+1])>0 else None
  for p in (50,200):
   family=f'Discount {p}'
   if p in current:
    out[i].append(('B-D',family))
    if cmf is not None and cmf>0:out[i].append(('D3',family))
    if not was.get(p,False):pending[p]={'start':i,'D1':False,'D2':False}
   was[p]=p in current
   setup=pending.get(p)
   if setup and 0<i-setup['start']<=5:
    r0,r1=ind['RSI'][i-1],ind['RSI'][i]
    for name,yes in [('D1',r0 is not None and r1 is not None and r0<=30<r1),('D2',b.close>bars[i-1].high)]:
     if yes and not setup[name]:out[i].append((name,family));setup[name]=True
   if setup and i-setup['start']>=5:pending.pop(p,None)
  buy=sw[i].get('event')=='BUY_CANDIDATE'
  if buy:
   out[i].append(('B-S','Swing'))
   if i>=200 and b.close>e200[i] and e200[i]>e200[i-20]:out[i].append(('S2','Swing'))
  if i and sw[i-1].get('event')=='BUY_CANDIDATE' and states[i-1].vwap is not None and b.close>states[i-1].vwap:out[i].append(('S1','Swing'))
  if la[i].get('status')=='BUY_CANDIDATE':
   out[i].append(('B-L','Laser'))
   if i>=10 and e50[i]>e50[i-10]:out[i].append(('L1','Laser'))
   if i>=20 and b.volume>sum(x.volume for x in bars[i-20:i])/20:out[i].append(('L2','Laser'))
   if ind['OBV'][i]>ind['OBV_ema'][i]:out[i].append(('L3','Laser'))
 return out
