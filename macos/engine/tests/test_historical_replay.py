import unittest,json,tempfile
from pathlib import Path
from historical_replay import laser_series
from laser_signals import evaluate
from engine import Bar
from history_reconcile import sessions_between
from performance_tracking import view

class ReplayTests(unittest.TestCase):
 def test_batch_matches_prefix_without_future(self):
  dates=sessions_between('2024-01-02','2025-06-30')
  bars=[Bar(d,100+i*.03,102+i*.03,98+i*.03,100+i*.03+(i%13-6)*.1,10000) for i,d in enumerate(dates)]
  batch=laser_series(bars)
  for i in (199,220,260,len(bars)-1):
   expected=evaluate(bars[:i+1])
   for key in ('status','events','conditions','values'):self.assertEqual(batch[i][key],expected[key])
 def test_replay_merge_does_not_change_original_summary(self):
  with tempfile.TemporaryDirectory() as tmp:
   folder=Path(tmp)/'data/performance';(folder/'backtest').mkdir(parents=True)
   original={'records':[{'id':'live'}]}
   (folder/'summary.json').write_text(json.dumps(original))
   (folder/'backtest/summary.json').write_text(json.dumps({'records':[{'id':'backtest'}]}))
   self.assertEqual(len(view(tmp)['records']),2)
   self.assertEqual(json.loads((folder/'summary.json').read_text()),original)
if __name__=='__main__':unittest.main()
