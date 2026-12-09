import unittest,tempfile,contextlib,io
from pathlib import Path
from unittest.mock import patch
from scan_watchlist import run

class WatchlistTests(unittest.TestCase):
    def test_failure_isolated_and_lagging_date_flagged(self):
        def fake(symbol,out,refresh):
            if symbol=='BAD':raise ValueError('missing prices')
            return dict(ticker=symbol,date='2025-03-07' if symbol=='AAA' else '2025-03-06',
                        status='새 신호 없음',close=100,vwap=99,direction=1,anchor_label='HL')
        with tempfile.TemporaryDirectory() as d,patch('scan_watchlist.scan_one',side_effect=fake),contextlib.redirect_stdout(io.StringIO()):
            r=run({'tickers':['AAA','BAD','BBB']},Path(d))
        self.assertEqual([x['ticker'] for x in r['results']],['AAA','BBB'])
        self.assertIn('BAD',r['errors'])
        self.assertFalse(r['results'][0]['behind_peer_latest'])
        self.assertTrue(r['results'][1]['behind_peer_latest'])
        self.assertFalse(r['calendar_validated'])
    def test_duplicate_tickers_rejected(self):
        with tempfile.TemporaryDirectory() as d,self.assertRaises(ValueError):
            run({'tickers':['AAA','AAA']},Path(d))
