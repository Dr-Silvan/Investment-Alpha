from original_candidates import decisions as original
from swing_candidates import features
SPEC={'B-D':'Discount 기준선','B-S':'Swing 기준선','D2':'Discount 5거래일 내 전일 고가 회복','SW008':'Swing 거래량 1.5배','SW074':'Swing MACD 히스토그램 개선 + CMF20 양수'}
def decisions(bars,states,sw,di,la,ind):
 base=original(bars,states,sw,di,[{} for _ in bars],ind);fs=features(bars,ind)
 out=[]
 for i,a in enumerate(base):
  selected=[x for x in a if x[0] in ('B-D','B-S','D2')]
  if sw[i].get('event')=='BUY_CANDIDATE':
   c=fs[i]['conditions']
   if c['V2'] is True:selected.append(('SW008','Swing'))
   if c['M2'] is True and c['F1'] is True:selected.append(('SW074','Swing'))
  out.append(selected)
 return out
