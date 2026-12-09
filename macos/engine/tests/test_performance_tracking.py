import unittest
from performance_tracking import evaluate,layers
class PerformanceTests(unittest.TestCase):
 def setUp(self):
  self.s={'close':100,'horizons':[2]};self.days=['2026-11-10','2026-11-11','2026-11-12','2026-11-13']
 def bars(self,opens,lows):return [dict(date=d,open=o,low=l,high=110,close=105) for d,o,l in zip(self.days,opens,lows)]
 def test_gap_down(self):
  o=evaluate(self.s,self.bars([98]*4,[97]*4),self.days,self.days[-1]);self.assertEqual(o['entry']['price'],98);self.assertAlmostEqual(o['results'][0]['return'],105/98-1)
 def test_gap_up_no_fill(self):
  o=evaluate(self.s,self.bars([103]*4,[101]*4),self.days,self.days[-1]);self.assertEqual(o['status'],'unfilled');self.assertFalse(o['results'])
 def test_second_day_fill(self):
  o=evaluate(self.s,self.bars([103]*4,[101,99,99,99]),self.days,self.days[-1]);self.assertEqual(o['entry']['date'],self.days[1]);self.assertEqual(o['results'][0]['end'],self.days[3])
 def test_missing_not_skipped(self):
  bars=self.bars([103]*4,[101,99,99,99]);bars.pop(0);self.assertEqual(evaluate(self.s,bars,self.days,self.days[-1])['status'],'data_pending')
 def test_exact_touch_uncertain(self):
  self.assertEqual(evaluate(self.s,self.bars([103]*4,[100]*4),self.days,self.days[-1])['status'],'touch_uncertain')
 def test_pending_no_future(self):
  o=evaluate(self.s,self.bars([103]*4,[101,99,99,99]),self.days,self.days[0]);self.assertEqual(o['status'],'waiting');self.assertIsNone(o['entry'])
 def test_layers_independent(self):
  r=layers({'event':'BUY_CANDIDATE','discount':{'events':[{'period':50,'kind':'SUSPICION_STARTED'}]},'laser':{'status':'BUY_CANDIDATE'}});self.assertEqual(len(r),3);self.assertEqual(r[1][2],[2,10,20])
if __name__=='__main__':unittest.main()

class ProjectionTests(unittest.TestCase):
 def test_signal_time_missing_indicator(self):
  from performance_view import features
  p={'source':{'supplemental':{'indicators':[{'name':'CMF','status':'missing','state':'bullish','values':{'current':1}},{'name':'RSI','status':'valid','values':{'current':30}}]}},'market':{'components':{'SPX':{'state':'DOWN','status':'missing'}}}}
  f=features(p);self.assertEqual(f['RSI구간'],'30 이하');self.assertEqual(f['CMF'],'미확인');self.assertEqual(f['시장 추세'],'미확인')
 def test_entry_extrema_and_notional(self):
  s={'close':100,'horizons':[2]};days=['2026-11-10','2026-11-11','2026-11-12']
  bars=[dict(date=d,open=100,low=95 if i else 80,high=105 if i else 130,close=101) for i,d in enumerate(days)]
  r=evaluate(s,bars,days,days[-1])['results'][0]
  self.assertAlmostEqual(r['max_loss'],-.2);self.assertAlmostEqual(r['max_gain'],.3);self.assertAlmostEqual(r['pnl'],10)
  bars[0]['open']=102
  r=evaluate(s,bars,days,days[-1])['results'][0]
  self.assertAlmostEqual(r['max_loss'],-.05);self.assertAlmostEqual(r['max_gain'],.05)
 def test_briefing_retired_without_side_effects(self):
  from daily_briefing import work
  from unittest.mock import patch
  with patch('daily_briefing.key',side_effect=AssertionError('must not read key')):
   self.assertFalse(work(manual=True)['ok'])

class DiscountHorizonsTests(unittest.TestCase):
 def test_all_discount_layers_have_three_horizons(self):
  rows=layers({'discount':{'events':[{'period':50,'kind':'SUSPICION_STARTED'},{'period':200,'kind':'BUY_CANDIDATE'}]}})
  self.assertEqual([r[2] for r in rows],[[2,10,20],[2,10,20]])
 def test_horizons_are_after_entry_not_signal(self):
  days=[f"2026-01-{i+1:02d}" for i in range(25)]
  bars=[dict(date=d,open=101 if i==0 else 100,high=103,low=101 if i==0 else 99,close=102) for i,d in enumerate(days)]
  result=evaluate({'close':100,'horizons':[2,10,20]},bars,days,days[-1])
  self.assertEqual(result['entry']['date'],days[1])
  self.assertEqual([r['end'] for r in result['results']],[days[3],days[11],days[21]])
