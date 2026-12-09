import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
import screening_workflow as w
class WorkflowTests(unittest.TestCase):
 def test_order_and_resume(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);w.write(root,dict(status='running',tickers=['ABC'],day='2026-12-04',completed=['manual-scan'],progress=1/3))
   calls=[]
   def execute(action,value,root):calls.append(action);return dict(ok=True,message='done')
   with patch('control_store.active_tickers',return_value=['ABC']),patch('watchlist_actions.execute',side_effect=execute),patch('company_intelligence.refresh_calendar',return_value=dict(ok=True,message='calendar')):w.work(root)
   self.assertEqual(calls,['performance-register']);self.assertEqual(w.read(root)['status'],'complete')
 def test_partial_retry_keeps_good_stages(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);w.write(root,dict(status='running',tickers=['ABC'],completed=[],progress=0))
   with patch('control_store.active_tickers',return_value=['ABC']),patch('watchlist_actions.execute',side_effect=lambda a,v,r:dict(ok=True,message='done',partial=a=='manual-scan')),patch('company_intelligence.refresh_calendar',return_value=dict(ok=True,message='calendar')):w.work(root)
   s=w.read(root);self.assertEqual(s['status'],'failed');self.assertNotIn('manual-scan',s['completed']);self.assertIn('performance-register',s['completed'])
 def test_changed_list_stops(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);w.write(root,dict(status='running',tickers=['ABC'],completed=[],progress=0))
   with patch('control_store.active_tickers',return_value=['XYZ']),patch('watchlist_actions.execute') as execute:w.work(root);execute.assert_not_called()
   self.assertEqual(w.read(root)['status'],'failed')
 def test_dead_process(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);w.write(root,dict(status='running',pid=123))
   with patch('os.kill',side_effect=ProcessLookupError):self.assertEqual(w.status(root)['status'],'interrupted')
if __name__=='__main__':unittest.main()
