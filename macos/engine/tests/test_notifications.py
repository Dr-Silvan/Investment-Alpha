import tempfile
import unittest
from pathlib import Path
from notify_signals import load_watchlist, deliver, messages

class NotificationTests(unittest.TestCase):
    def test_edit_list(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'tickers.txt';p.write_text('# names\naapl\nMSFT\nAAPL\n')
            self.assertEqual(load_watchlist(p), {'tickers':['AAPL','MSFT']})
            p.write_text('')
            with self.assertRaises(ValueError): load_watchlist(p)
    def test_dedup_and_new_session(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db';sent=[]
            deliver([('A|2025-01-02|BUY','one')],p,sent.append)
            deliver([('A|2025-01-02|BUY','one'),('A|2025-01-03|BUY','two')],p,sent.append)
            self.assertEqual(sent,['one','two'])
    def test_uncertain_not_retried(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db'
            def fail(text): raise OSError('network')
            with self.assertRaises(RuntimeError): deliver([('key','text')],p,fail)
            sent=[];deliver([('key','text')],p,sent.append)
            self.assertEqual(sent,[])
    def test_only_current_events(self):
        row=dict(ticker='A',date='2025-01-02',event='BUY_CANDIDATE',close=10,vwap=9,reason='test')
        self.assertEqual(len(messages({'results':[row]},'2025-01-02')),1)
        self.assertEqual(messages({'results':[row]},'2025-01-03'),[])
        row['event']='SUSPICION_CONTINUES'
        self.assertEqual(messages({'results':[row]},'2025-01-02'),[])
        row['mechanical_suspicion']=True
        self.assertEqual(len(messages({'results':[row]},'2025-01-02')),1)
    def test_discount_independent_of_avwap_and_merge_layers(self):
        row=dict(ticker='TEST',date='2025-01-02',event='INACTIVE',close=89,vwap=None,reason='HH')
        row['discount']={'events':[dict(period=n,contact='TOP_TOUCH',top=90,bottom=80,as_of='2025-01-01') for n in [50,200]]}
        self.assertEqual(messages({'results':[row]},'2025-01-02'),[])
        items=messages({'results':[row]},'2025-01-02',discount_enabled=True)
        self.assertEqual(len(items),1)
        self.assertIn('50일 Discount',items[0][1]);self.assertIn('200일 Discount',items[0][1])
        row.update(event='BUY_CANDIDATE',vwap=90,reason='회복')
        self.assertEqual(len(messages({'results':[row]},'2025-01-02',discount_enabled=True)),1)
        self.assertIn('AVWAP 회복',messages({'results':[row]},'2025-01-02',discount_enabled=True)[0][1])
    def test_discount_proximity_is_not_labeled_buy(self):
        row=dict(ticker='TEST',date='2025-01-02',event='INACTIVE',close=100,vwap=None,reason='HH')
        row['discount']={'events':[dict(kind='SUSPICION_STARTED',period=50,contact='NEAR_ABOVE',top=90,bottom=80,low=95,low_distance_atr=.5,as_of='2025-01-01')]}
        items=messages({'results':[row]},'2025-01-02',discount_enabled=True)
        self.assertIn('· 의심',items[0][1]);self.assertNotIn('매수 후보',items[0][1])
    def test_existing_delivery_db_migration_keeps_history(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'db'
            with sqlite3.connect(p) as db:
                db.execute('CREATE TABLE deliveries(event_key TEXT PRIMARY KEY,status TEXT NOT NULL)')
                db.execute("INSERT INTO deliveries VALUES ('old','sent')")
            sent=[]
            def send(text):
                sent.append(text)
                return {'date':1792600000}
            deliver([('old','old text'),('new','new text')],p,send)
            self.assertEqual(sent,['new text'])
            with sqlite3.connect(p) as db:
                row=db.execute("SELECT status,sent_utc,telegram_utc FROM deliveries WHERE event_key='new'").fetchone()
                self.assertEqual(row[0],'sent');self.assertIsNotNone(row[1]);self.assertIsNotNone(row[2])
