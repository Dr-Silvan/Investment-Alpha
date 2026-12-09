import unittest
from harmonic_signals import evaluate,messages
from notification_policy import digest
class TestHarmonicSignals(unittest.TestCase):
 def result(self,code='HARMONIC_CONFIRMED',state='bullish'):
  p=dict(pattern_id='x',direction='bullish',stage='confirmed',score=.95,type='Gartley',pivot_session='2026-11-12',prz_low=90,prz_high=92)
  return dict(status='valid',state=state,patterns=[p],events=[dict(code=code,direction='bullish',pattern_id='x',session='2026-11-13')])
 def test_first_only(self):
  self.assertEqual(evaluate(self.result(),'2026-11-13')['status'],'BUY_CANDIDATE')
  for code in ('HARMONIC_UPDATED','HARMONIC_CANDIDATE'):
   self.assertEqual(evaluate(self.result(code),'2026-11-13')['status'],'NONE')
 def test_conflict_stale_missing(self):
  self.assertEqual(evaluate(self.result(state='conflict'),'2026-11-13')['status'],'NONE')
  self.assertEqual(evaluate(self.result(),'2026-11-14')['status'],'NONE')
  self.assertEqual(evaluate(None,'2026-11-13')['status'],'DATA_BLOCKED')
 def test_message_and_digest(self):
  row=dict(ticker='TEST',date='2026-11-13',close=95,harmonic_signal=evaluate(self.result(),'2026-11-13'))
  items=messages({'results':[row]},row['date'])
  self.assertEqual(len(items),1);self.assertIn('HARMONIC_BUY_CANDIDATE',items[0][0])
  self.assertIn('매수 후보 1종목',digest(items,row['date']))
  row['behind_peer_latest']=True;self.assertEqual(messages({'results':[row]},row['date']),[])
 def test_no_backfill(self):
  self.assertEqual(messages({'results':[]},'2026-11-12'),[])
if __name__=='__main__':unittest.main()
