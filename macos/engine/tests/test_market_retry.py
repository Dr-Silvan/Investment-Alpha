import unittest,tempfile,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from market_retry import run,ready
class RetryTests(unittest.TestCase):
 def test_ready_ignores_unconnected_breadth(self):
  s={'session':'2026-11-09','components':{'SPX':{'status':'provisional'},'VIX':{'status':'valid'},'PCR':{'status':'valid'},'Breadth':{'status':'missing'}}}
  self.assertTrue(ready(s,'2026-11-09'));self.assertFalse(ready(s,'2026-11-10'))
  s['components']['PCR']['status']='stale';self.assertFalse(ready(s,'2026-11-09'))
 def test_retry_after_scan_with_cooldown_and_limit(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);now=datetime(2026,11,10,2,tzinfo=timezone.utc)
   folder=root/'data/supplemental/market_v2';folder.mkdir(parents=True)
   (folder/'latest.json').write_text(json.dumps({'session':'2026-11-09','asof':(now-timedelta(hours=2)).isoformat()}))
   with patch('market_retry.latest_session',return_value='2026-11-09'),patch('market_retry.collect',return_value={'status':'partial'}) as collect:
    self.assertEqual(run(root,now),'refreshed');self.assertEqual(run(root,now+timedelta(minutes=10)),'cooldown')
    for i in range(1,6):self.assertEqual(run(root,now+timedelta(hours=i)),'refreshed')
    self.assertEqual(run(root,now+timedelta(hours=6)),'daily_limit');self.assertEqual(collect.call_count,6)
