import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import watchlist_actions as a
class RegistrationResume(unittest.TestCase):
 def test_completed_outputs_reused(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   def replay(history,tickers,out,day):
    out.mkdir();m={'coverage':[{'ticker':'ABC','status':'ok'}]};(out/'manifest.json').write_text(json.dumps(m));return m
   def enrich(base,history,out):out.mkdir()
   with patch.object(a.store,'active_tickers',return_value=['ABC']),patch.object(a,'session',return_value='2026-12-04'),patch('scan_watchlist.scan_one') as scan,patch('historical_replay.replay',side_effect=replay) as replay_mock,patch('enrich_replay.enrich',side_effect=enrich),patch('harmonic_performance.build'):
    self.assertTrue(a.execute('performance-register',None,root)['ok'])
    self.assertTrue(a.execute('performance-register',None,root)['ok'])
    self.assertEqual(scan.call_count,2);self.assertEqual(replay_mock.call_count,1)
if __name__=='__main__':unittest.main()
