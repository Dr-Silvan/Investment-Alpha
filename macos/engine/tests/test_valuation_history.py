import unittest,tempfile,json,sqlite3
from pathlib import Path
from datetime import datetime,timezone,timedelta
from valuation_history import History
from cloud_archive import archive,restore_if_missing

class HistoryTests(unittest.TestCase):
 def test_retry_resume_and_preserve(self):
  with tempfile.TemporaryDirectory() as d:
   h=History(Path(d));now=datetime(2026,11,5,12,tzinfo=timezone.utc)
   def put(at,raw):h.add('2026-11-04',dict(symbol='TGT',retrieved_at=at.isoformat(),raw=raw))
   put(now,{'errors':['timeout']})
   self.assertFalse(h.due('2026-11-04','TGT',now))
   self.assertTrue(h.due('2026-11-04','TGT',now+timedelta(hours=1)))
   good={'info':{'currentPrice':10},'earnings_estimate':{'0y':{}},'eps_trend':{'0y':{}},'earnings_periods':[{}]}
   put(now+timedelta(hours=1),good)
   restarted=History(Path(d))
   self.assertFalse(restarted.due('2026-11-04','TGT',now+timedelta(hours=3)))
   self.assertTrue(restarted.due('2026-11-05','TGT',now+timedelta(days=1)))
   with sqlite3.connect(h.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0],2)
 def test_legacy_import_idempotent_and_cloud_restore(self):
  with tempfile.TemporaryDirectory() as d:
   folder=Path(d);report={'latest_closed_session':'2026-11-04','rows':[{'symbol':'TGT','retrieved_at':'2026-11-05T12:00:00+00:00','raw':{}}]}
   p=folder/'2026-11-05.json';p.write_text(json.dumps(report));before=p.read_bytes()
   h=History(folder);h.import_legacy(folder);h.import_legacy(folder)
   with sqlite3.connect(h.path) as db:self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0],1)
   cloud=folder/'cloud';archive(h.path,'valuation',cloud)
   restored=folder/'restored.sqlite3';self.assertTrue(restore_if_missing(restored,'valuation',cloud))
   with sqlite3.connect(restored) as db:self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0],1)
   self.assertEqual(p.read_bytes(),before)
