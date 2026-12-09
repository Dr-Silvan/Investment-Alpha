import json,tempfile,unittest,sqlite3
from pathlib import Path
import control_store as s
from notify_signals import deliver,DeliveryPaused

class StoreTests(unittest.TestCase):
    def test_remove_restore_preserves_records_and_history(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);(root/'종목목록.txt').write_text('AAPL\nMSFT\n')
            self.assertEqual(set(s.active_tickers(root)),{'AAPL','MSFT'})
            row={'ticker':'AAPL','date':'2026-01-02','close':100}
            s.record_signals({'results':[row]},[('AAPL|2026-01-02|BUY_CANDIDATE','body')],root=root)
            s.set_stock('AAPL',False,root)
            self.assertEqual(s.active_tickers(root),['MSFT'])
            with self.assertRaises(ValueError):s.set_stock('AAPL',True,root)
            s.set_stock('AAPL',True,root,validated=True)
            with s.connection(root) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM signal_records').fetchone()[0],1)
                actions=[r[0] for r in db.execute("SELECT action FROM stock_history WHERE symbol='AAPL' ORDER BY id")]
                self.assertEqual(actions,['imported','removed','restored'])
    def test_notifications_persist_and_guard_prevents_reservation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);s.set_notifications(False,root)
            self.assertFalse(s.notifications_enabled(root))
            sent=[];p=root/'data/notifications/delivery.sqlite3'
            with self.assertRaises(DeliveryPaused):deliver([('new','text')],p,sent.append,allowed=lambda:s.notifications_enabled(root))
            self.assertFalse(sent)
            with sqlite3.connect(p) as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM deliveries').fetchone()[0],0)
            s.set_notifications(True,root);deliver([('new','text')],p,sent.append,allowed=lambda:s.notifications_enabled(root))
            self.assertEqual(sent,['text'])
    def test_empty_list_and_external_file_edit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'종목목록.txt';p.write_text('AAPL\n')
            s.active_tickers(root);s.set_stock('AAPL',False,root)
            self.assertEqual(s.active_tickers(root),[])
            p.write_text('msft\n');self.assertEqual(s.active_tickers(root),['MSFT'])
    def test_reconstruction_cannot_replace_detected_event(self):
        with tempfile.TemporaryDirectory() as d:
            r={'results':[{'ticker':'AAPL'}]};items=[('AAPL|2026-01-02|BUY_CANDIDATE','real')]
            s.record_signals(r,items,root=Path(d))
            s.record_signals(r,[(items[0][0],'later calculation')],origin='reconstructed',root=Path(d))
            with s.connection(Path(d)) as db:self.assertEqual(db.execute('SELECT body FROM signal_records').fetchone()[0],'real')
