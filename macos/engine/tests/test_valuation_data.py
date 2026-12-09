import unittest
from valuation_data import classify
class ValuationTests(unittest.TestCase):
 def test_missing_not_green(self):
  self.assertEqual(classify({})['status'],'평가 보류')
 def test_negative_earnings_not_cheap(self):
  row=classify({'info':{'forwardEps':-2,'currentPrice':20}})
  self.assertEqual(row['status'],'평가 보류');self.assertIsNone(row['valuation_signal'])
 def test_available_still_requires_basis(self):
  row=classify({'info':{'forwardEps':4,'currentPrice':20,'trailingEps':3},'eps_trend':{'0y':{}}})
  self.assertEqual(row['status'],'보완 필요');self.assertIsNone(row['valuation_signal'])
 def test_daily_snapshot_is_not_replaced(self):
  from pathlib import Path
  from datetime import datetime,timezone
  from unittest.mock import patch
  import tempfile,json,subprocess
  import valuation_data as v
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)/'engine';root.mkdir()
   raw={'info':{'currentPrice':10,'forwardEps':1}}
   with patch.object(v,'universe',return_value=({'EME':['watchlist','holding']},'ok')),patch.object(v.subprocess,'run',return_value=subprocess.CompletedProcess([],0,json.dumps(raw).encode(),b'')) as fetch:
    now=datetime(2026,11,5,12,tzinfo=timezone.utc)
    result=v.run(root,now);v.run(root,now)
    self.assertEqual(fetch.call_count,1)
    self.assertEqual(result['rows'][0]['sources'],['watchlist','holding'])
    self.assertEqual(result['latest_closed_session'],'2026-11-04')
