"""Descriptive opportunities, never an executable take-profit strategy."""
from collections import defaultdict, Counter
from statistics import mean, median
TARGETS=(.03,.05,.10)
def measure(row,bars):
 entry=row.get('entry')
 if not entry:return {'status':row['status'],'targets':{}}
 index=next((i for i,b in enumerate(bars) if b['date']==entry['date']),None)
 if index is None:raise ValueError('Entry missing from frozen segment')
 h=row['horizon'];window=bars[index:index+h+1];price=entry['price']
 complete=row['status']=='completed'
 if complete and (len(window)!=h+1 or window[-1]['date']!=row['metrics']['end']):raise ValueError('Horizon mismatch')
 # For intraday limit fills, entry-day high may precede entry; low is reachable after fill.
 intraday=entry['method']!='open_at_or_below_limit'
 highs=[b['high'] for b in window[1:]] if intraday else [b['high'] for b in window]
 highs.append(price)
 result={'status':row['status'],'entry_day_high_uncertain':intraday,'max_up_confirmed':max(highs)/price-1,'max_up_possible':max(price,max(b['high'] for b in window))/price-1,'max_down':min(price,min(b['low'] for b in window))/price-1,'targets':{}}
 for t in TARGETS:
  target=price*(1+t);hit=next((i for i,b in enumerate(window) if b['high']>=target and not (i==0 and intraday)),None)
  possible_entry=intraday and window[0]['high']>=target
  if hit is not None:
   # Opening gap proves target reached before that day's low. Otherwise order unknown.
   prior=[price]+[b['low'] for b in window[:hit]]
   known=min(prior)/price-1
   conservative=known if window[hit]['open']>=target else min(prior+[window[hit]['low']])/price-1
   result['targets'][str(t)]={'state':'hit','days':hit,'earliest_possible_day':0 if possible_entry else hit,'drawdown_before_upper':known,'drawdown_before_lower':conservative,'order_uncertain':possible_entry or conservative!=known}
  else:result['targets'][str(t)]={'state':'uncertain_entry' if possible_entry else 'not_hit' if complete else 'pending'}
 return result

def aggregate(rows):
 done=[r for r in rows if r['status']=='completed'];op=[r['opportunity'] for r in done]
 def avg(xs):return mean(xs) if xs else None
 out={'observations':len(rows),'statuses':dict(Counter(r['status'] for r in rows)),'completed':len(done),'tickers':len({r['ticker'] for r in done}),'net_mean_return':avg([r['metrics']['return']-.0025 for r in done]),'net_win_rate':avg([r['metrics']['return']>.0025 for r in done]),'mean_max_up_confirmed':avg([x['max_up_confirmed'] for x in op]),'mean_max_up_possible':avg([x['max_up_possible'] for x in op]),'mean_max_down':avg([x['max_down'] for x in op]),'targets':{}}
 for t in TARGETS:
  key=str(t);hits=[x['targets'][key] for x in op if x['targets'][key]['state']=='hit'];unc=sum(x['targets'][key]['state']=='uncertain_entry' for x in op);miss=[r for r in done if r['opportunity']['targets'][key]['state']=='not_hit']
  out['targets'][key]={'hits':len(hits),'uncertain':unc,'not_hit':len(miss),'hit_rate_lower':len(hits)/len(done) if done else None,'hit_rate_upper':(len(hits)+unc)/len(done) if done else None,'median_days_confirmed':median(x['days'] for x in hits) if hits else None,'order_uncertain_hits':sum(x['order_uncertain'] for x in hits),'median_drawdown_before_lower':median(x['drawdown_before_lower'] for x in hits) if hits else None,'median_drawdown_before_upper':median(x['drawdown_before_upper'] for x in hits) if hits else None,'not_hit_net_mean_return':avg([r['metrics']['return']-.0025 for r in miss]),'not_hit_mean_max_down':avg([r['opportunity']['max_down'] for r in miss])}
 return out

def analyze(rows):
 from robustness import nonoverlap
 kept=nonoverlap(rows);groups=defaultdict(list)
 for r in kept:
  for regime in (r['regime'],'all'):groups[(r['role'],r['variant'],r['family'],r['horizon'],regime)].append(r)
 return [{'key':key,'summary':aggregate(a),'years':{y:aggregate([r for r in a if r['session'][:4]==y]) for y in sorted({r['session'][:4] for r in a})},'tickers':{t:aggregate([r for r in a if r['ticker']==t]) for t in sorted({r['ticker'] for r in a})}} for key,a in sorted(groups.items())]
