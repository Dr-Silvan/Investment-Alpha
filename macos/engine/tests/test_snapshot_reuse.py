from datetime import date,timedelta
import json,tempfile,unittest
from pathlib import Path
from scan_watchlist import completed_snapshot

class SnapshotTests(unittest.TestCase):
    def snapshot(self):
        end=date(2026,1,2)
        return {'metadata':{'retrieved_utc':'2026-01-02T22:00:00+00:00','calendar_completed_through':'2026-01-02'},
                'bars':[dict(date=(end-timedelta(days=299-i)).isoformat(),open=100,high=102,low=98,close=100,volume=100) for i in range(300)]}
    def test_complete_after_close_snapshot_reused_without_price_fill(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'cache';p.write_text(json.dumps(self.snapshot()))
            bars,metadata=completed_snapshot(p,'2026-01-02')
            self.assertEqual(bars[-1].close,100)
            self.assertTrue(metadata['cached_snapshot_used'])
            self.assertEqual(metadata['retrieved_utc'],'2026-01-02T22:00:00+00:00')
    def test_wrong_session_or_before_close_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'cache';s=self.snapshot();p.write_text(json.dumps(s))
            with self.assertRaises(ValueError): completed_snapshot(p,'2026-01-05')
            s['metadata']['retrieved_utc']='2026-01-02T20:00:00+00:00';p.write_text(json.dumps(s))
            with self.assertRaises(ValueError): completed_snapshot(p,'2026-01-02')
    def test_invalid_price_never_repaired(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'cache';s=self.snapshot();s['bars'][-1]['low']=101;p.write_text(json.dumps(s))
            with self.assertRaises(ValueError): completed_snapshot(p,'2026-01-02')
