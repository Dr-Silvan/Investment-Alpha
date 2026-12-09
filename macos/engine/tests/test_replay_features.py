import unittest
from engine import Bar
from history_reconcile import sessions_between
from replay_features import indicator_states,market_states
from supplemental_v2 import analyze
from market_model import describe_component
from dataclasses import asdict
class FeatureTests(unittest.TestCase):
 def bars(self):
  return [Bar(d,100+i*.01,102+i*.01,98+i*.01,100+i*.01+(i%9-4)*.1,0 if i==215 else 10000) for i,d in enumerate(sessions_between('2024-01-02','2025-06-30'))]
 def test_prefix_and_zero_volume_match_live(self):
  bars=self.bars();allstates=indicator_states(bars)
  for i in (199,214,215,216,235,236,len(bars)-1):
   expected=analyze(bars[:i+1])['indicators']
   for a,b in zip(expected,allstates[i]['indicators']):
    for k in ('name','status','state'):self.assertEqual(a.get(k),b.get(k),(i,k,a,b))
 def test_market_same_window_no_future_and_missing_not_filled(self):
  bars=self.bars();states=market_states(bars);i=340
  expected=describe_component('SPX',{'status':'provisional','rows':[asdict(b) for b in bars[i-324:i+1]]})
  self.assertEqual(states[bars[i].date]['components']['SPX']['values'],expected['values'])
  self.assertEqual(states[bars[i].date],market_states(bars[:i+1])[bars[i].date])
  missing=bars[:330]+bars[331:]
  self.assertNotIn(bars[-1].date,market_states(missing))
if __name__=='__main__':unittest.main()
