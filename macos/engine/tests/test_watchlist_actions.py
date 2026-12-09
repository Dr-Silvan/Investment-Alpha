import unittest,tempfile,json
from pathlib import Path
from unittest.mock import patch
import watchlist_actions as a
import control_store as s
class ActionsTests(unittest.TestCase):
 def test_parse_and_reject(self):
  self.assertEqual(a.symbols('aapl, MSFT\nAAPL;NYSE'),['AAPL','MSFT','NYSE'])
  with self.assertRaises(ValueError):a.symbols('AAPL,$BAD')
 def test_remove_all_preserves_history(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\nMSFT\n');s.active_tickers(root)
   s.record_signals({'results':[{'ticker':'AAPL'}]},[('AAPL|2026-12-04|BUY_CANDIDATE','x')],root=root)
   a.execute('bulk-remove','AAPL,MSFT',root)
   self.assertEqual(s.active_tickers(root),[])
   with s.connection(root) as db:self.assertEqual(db.execute('SELECT count(*) FROM signal_records').fetchone()[0],1)
 def test_partial_registration(self):
  with tempfile.TemporaryDirectory() as tmp,patch.object(a,'session',return_value='2026-12-04'),patch('scan_watchlist.scan_one',side_effect=[{'date':'2026-12-04'},ValueError('no bars')]):
   result=a.execute('bulk-add','AAPL,INVALID',Path(tmp))
   self.assertEqual(s.active_tickers(Path(tmp)),['AAPL']);self.assertIn('INVALID',result['message'])
 def test_manual_no_delivery_and_reanalysis(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\n')
   for name in ['discount','laser']:(root/(name+'_config.json')).write_text('{}')
   report={'results':[{'ticker':'AAPL','date':'2026-12-04'}],'errors':{}}
   with patch.object(a,'session',return_value='2026-12-04'),patch('scan_watchlist.run',return_value=report),patch('scan_watchlist.verify_chart_cache'),patch('notify_signals.messages',return_value=[('AAPL|2026-12-04|BUY_CANDIDATE','signal')]),patch('laser_signals.messages',return_value=[]),patch('harmonic_signals.messages',return_value=[]),patch('notify_signals.deliver') as send:
    a.execute('manual-scan',None,root);send.assert_not_called()
   with s.connection(root) as db:self.assertEqual(db.execute('SELECT origin FROM signal_records').fetchone()[0],'manual_reanalysis')
 def test_failed_performance_registration_preserves_previous(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\n');folder=root/'data/performance';folder.mkdir(parents=True)
   pointer=folder/'registered.json';pointer.write_text('{"path":"previous"}')
   with patch.object(a,'session',return_value='2026-12-04'),patch('scan_watchlist.scan_one'),patch('historical_replay.replay',return_value={'coverage':[{'ticker':'AAPL','status':'excluded','reason':'insufficient history'}]}):
    with self.assertRaises(ValueError):a.execute('performance-register',None,root)
   self.assertEqual(json.loads(pointer.read_text()),{'path':'previous'})
 def test_manual_keeps_live_and_refreshes_own_results(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);report={'results':[{'ticker':'CASY'}]};items=[('CASY|2026-12-04|LASER_BUY_CANDIDATE','body')]
   s.record_signals(report,items,root=root)
   a.save_manual(root,report,items,'2026-12-04');a.save_manual(root,report,items,'2026-12-04')
   with s.connection(root) as db:self.assertEqual(db.execute('SELECT count(*) FROM signal_records').fetchone()[0],2)
   a.save_manual(root,report,[],'2026-12-04')
   with s.connection(root) as db:self.assertEqual(db.execute('SELECT origin FROM signal_records').fetchone()[0],'detected')
