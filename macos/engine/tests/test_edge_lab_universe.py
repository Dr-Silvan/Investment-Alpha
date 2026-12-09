import json, tempfile, unittest
from pathlib import Path

from engine import Bar
from edge_lab.universe import download, read_tickers


def fake_fetch(ticker, through_session=None):
    if ticker == 'BAD':
        raise ValueError('Missing OHLCV')
    bars = [Bar('2026-01-02', 1, 1, 1, 1, 1), Bar(through_session, 1, 1, 1, 1, 1)]
    return None, bars, {'symbol': ticker}


class UniverseTests(unittest.TestCase):
    def test_reads_csv_and_plain_lists(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / 'a.csv'
            csv_path.write_text('Symbol,Security\nBRK.B,Berkshire\nMMM,3M\n')
            plain = Path(tmp) / 'b.txt'
            plain.write_text('# comment\nmsft\n\naapl\n')
            self.assertEqual(read_tickers(csv_path), ['BRK-B', 'MMM'])
            self.assertEqual(read_tickers(plain), ['AAPL', 'MSFT'])

    def test_bad_symbol_is_logged_not_fatal_and_cache_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok, log = download(['AAA', 'BAD'], tmp, '2026-10-21', delay=0, fetch=fake_fetch)
            self.assertEqual(ok, ['AAA'])
            self.assertEqual(log['BAD']['status'], 'excluded')
            self.assertEqual(json.loads((Path(tmp) / 'watchlist.json').read_text())['tickers'], ['AAA'])
            calls = []
            download(['AAA'], tmp, '2026-10-21', delay=0, fetch=lambda *a, **k: calls.append(a))
            self.assertEqual(calls, [])


if __name__ == '__main__':
    unittest.main()
