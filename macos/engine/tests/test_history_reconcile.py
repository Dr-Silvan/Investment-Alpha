from copy import deepcopy
from datetime import datetime,timezone
import unittest
from engine import Bar
from history_reconcile import restore,PROVIDER,ADJUSTMENT,sessions_between


class HistoryRecoveryTests(unittest.TestCase):
    def data(self):
        days=sessions_between('2026-08-03','2026-10-22')
        rows=[dict(date=d,open=100+i,high=102+i,low=99+i,close=101+i,volume=1000+i) for i,d in enumerate(days)]
        saved=dict(metadata=dict(symbol='TGT',provider=PROVIDER,adjustment=ADJUSTMENT,
                calendar_completed_through=days[-2],retrieved_utc='2026-10-21T21:00:00+00:00'),bars=deepcopy(rows[:-1]))
        for k in ('open','high','low','close','volume'):rows[-2][k]=None
        return rows,saved

    def run_restore(self,rows,saved):return restore(rows,saved,'TGT','2026-10-22','2026-10-23T03:00:00+00:00')

    def test_exact_day_recovered_new_day_and_source_unchanged(self):
        rows,saved=self.data();before=deepcopy((rows,saved));bars,meta=self.run_restore(rows,saved)
        self.assertEqual(bars[-2],Bar(**saved['bars'][-1]))
        self.assertEqual(bars[-1],Bar(**rows[-1]))
        self.assertEqual(meta['reconciled_sessions'],['2026-10-21'])
        self.assertEqual((rows,saved),before)

    def test_revision_split_identity_and_adjustment_mismatch_refused(self):
        for change in ('price','volume','symbol','adjustment'):
            rows,saved=self.data()
            if change=='price':rows[-3]['close']*=.5
            elif change=='volume':rows[-3]['volume']+=1
            elif change=='symbol':saved['metadata']['symbol']='AMZN'
            else:saved['metadata']['adjustment']='dividend adjusted'
            with self.assertRaises(ValueError):self.run_restore(rows,saved)

    def test_missing_new_session_not_substituted_previous_close(self):
        rows,saved=self.data();rows[-1]['close']=None
        with self.assertRaisesRegex(ValueError,'No exact-date'):self.run_restore(rows,saved)

    def test_invalid_saved_price_preclose_future_snapshot_and_calendar_gap_refused(self):
        for change in ('invalid','preclose','future','gap','partial_mismatch'):
            rows,saved=self.data()
            if change=='invalid':saved['bars'][-1]['low']=100000
            elif change=='preclose':saved['metadata']['retrieved_utc']='2026-10-21T19:00:00+00:00'
            elif change=='future':saved['metadata']['retrieved_utc']='2026-10-24T00:00:00+00:00'
            elif change=='partial_mismatch':rows[-2]['close']=1
            else:rows.pop(-5)
            with self.assertRaises(ValueError):self.run_restore(rows,saved)

if __name__=='__main__':unittest.main()

class ChartDeliveryGateTests(unittest.TestCase):
    def test_signal_is_held_if_chart_date_or_price_does_not_match(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        from scan_watchlist import verify_chart_cache
        with TemporaryDirectory() as tmp:
            out=Path(tmp);folder=out/'history';folder.mkdir()
            saved=dict(metadata={'calendar_completed_through':'2026-10-22'},
                       bars=[dict(date='2026-10-22',open=100,high=110,low=90,close=101,volume=100)])
            p=folder/'TGT.json';p.write_text(json.dumps(saved))
            row=dict(ticker='TGT',date='2026-10-22',close=101,high=110,low=90)
            self.assertTrue(verify_chart_cache(row,out))
            row['date']='2026-10-23'
            with self.assertRaises(ValueError):verify_chart_cache(row,out)
            row['date']='2026-10-22';row['close']=102
            with self.assertRaises(ValueError):verify_chart_cache(row,out)
