import unittest

import numpy as np
import pandas as pd

from edge_lab.midterm import lab, portfolio
from edge_lab.midterm.membership import Membership, intervals
from edge_lab.midterm.panel import Panel


def synthetic(n=800, m=40, seed=0):
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range('2005-01-03', periods=n)
    ret = rng.normal(0.0003, 0.02, (n, m))
    close = 50 * np.exp(np.cumsum(ret, axis=0))
    open_ = close * np.exp(rng.normal(0, 0.003, (n, m)))
    spy_c = 100 * np.exp(np.cumsum(rng.normal(0.0003, 0.01, n)))
    spy = pd.DataFrame({'open': spy_c, 'close': spy_c, 'adjclose': spy_c}, index=dates)
    return Panel(dates, [f'T{j}' for j in range(m)], close, open_, close * 1.01, close * 0.99,
                 np.full((n, m), 1e6), np.ones((n, m), bool), ['XLK'] * m, spy)


class LabTests(unittest.TestCase):
    def test_forward_return_uses_next_open_and_costs(self):
        p = synthetic()
        R = lab.forward_returns(p, 5, cost=0.001)
        expect = p.open[11, 3] / p.open[6, 3] * 0.999 / 1.001 - 1
        self.assertAlmostEqual(R[5, 3], expect)
        self.assertTrue(np.isnan(R[-3, 0]))

    def test_planted_signal_is_found(self):  # roadmap E1
        p = synthetic()
        H = 21
        R = lab.forward_returns(p, H)
        ii, jj = np.nonzero(R[:-H - 1] > 0.08)  # look-ahead on purpose
        r = lab.study(p, (ii, jj), H, (0, len(p.dates) - H - 2), R=R)
        self.assertGreater(r.t_stock, 3)
        self.assertGreater(r.excess_stock, 0.05)

    def test_random_signal_is_not_significant(self):  # roadmap E2
        p = synthetic()
        H = 21
        R = lab.forward_returns(p, H)
        w = (0, len(p.dates) - H - 2)
        ts = [lab.study(p, lab.random_events(p, w, 2, s), H, w, R=R).t_stock for s in range(20)]
        self.assertLessEqual(np.mean(np.abs(ts) > 2), 0.15)

    def test_delisting_rules(self):
        p = synthetic()
        p.close[300:, 0] = np.nan
        p.open[300:, 0] = np.nan
        base = lab.forward_returns(p, 21, cost=0, delist='cash')[290, 0]
        worst = lab.forward_returns(p, 21, cost=0, delist='minus100')[290, 0]
        self.assertAlmostEqual(base, p.close[299, 0] / p.open[291, 0] - 1)
        self.assertAlmostEqual(worst, -1.0)


class PortfolioTests(unittest.TestCase):
    def test_slots_and_hold(self):
        p = synthetic()
        signals = {i: [(j, float(j)) for j in range(10)] for i in range(0, 600, 5)}
        eq, trades = portfolio.simulate(p, signals, (0, 600), slots=5, hold=21, sector_cap=0)
        self.assertTrue(len(trades) > 0)
        held = trades.assign(days=(pd.to_datetime(trades.exit) - pd.to_datetime(trades.entry)).dt.days)
        self.assertTrue((held.days <= 32).all())
        self.assertGreater(eq.iloc[-1], 0)

    def test_sector_cap(self):
        p = synthetic()
        signals = {10: [(j, float(j)) for j in range(10)]}
        eq, trades = portfolio.simulate(p, signals, (0, 200), slots=5, hold=21, sector_cap=2)
        self.assertEqual(len(trades), 2)


class MembershipTests(unittest.TestCase):
    def test_spans_and_lookup(self):
        rows = [('2005-01-01', frozenset('AB')), ('2006-01-01', frozenset('BC'))]
        self.assertEqual(intervals(rows, '2007-01-01'),
                         [('A', '2005-01-01', '2006-01-01'), ('B', '2005-01-01', None), ('C', '2006-01-01', None)])
        m = Membership(rows)
        self.assertEqual(m.on('2005-06-01'), frozenset('AB'))
        self.assertEqual(m.on('2004-06-01'), frozenset())


if __name__ == '__main__':
    unittest.main()


class LiveInsiderTests(unittest.TestCase):
    def test_parse_purchase_only(self):
        from edge_lab.midterm.live_insider import parse
        xml = '''<SEC-DOCUMENT><ownershipDocument><documentType>4</documentType>
        <issuer><issuerCik>0000012345</issuerCik><issuerTradingSymbol>abc</issuerTradingSymbol></issuer>
        <reportingOwner><reportingOwnerId><rptOwnerCik>0000999</rptOwnerCik><rptOwnerName>DOE JANE</rptOwnerName>
        </reportingOwnerId><reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle>
        </reportingOwnerRelationship></reportingOwner><aff10b5One>0</aff10b5One>
        <nonDerivativeTable>
        <nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
        <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
        <transactionAmounts><transactionShares><value>1000</value></transactionShares>
        <transactionPricePerShare><value>50.5</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
        </nonDerivativeTransaction>
        <nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
        <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
        <transactionAmounts><transactionShares><value>10</value></transactionShares>
        <transactionPricePerShare><value>51</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode></transactionAmounts>
        </nonDerivativeTransaction></nonDerivativeTable></ownershipDocument></SEC-DOCUMENT>'''
        rows = parse(xml, 'acc', '2026-12-02')
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r['ticker'], r['issuer_cik'], r['owner_cik'], r['title']), ('ABC', '12345', '999', 'CEO'))
        self.assertAlmostEqual(r['value'], 50500)
        self.assertEqual(r['plan'], '')


class LiveTests(unittest.TestCase):
    def test_slots_exit_and_digest(self):
        import tempfile
        from edge_lab.midterm import live
        cal = [f'2026-12-{d:02d}' for d in range(1, 31)]
        with tempfile.TemporaryDirectory() as root:
            sig = [dict(ticker=t, candidate='S3', grade='B', why='내부자 3명 매수', score=s, hold=3)
                   for t, s in (('AAA', 1), ('BBB', 2), ('CCC', 3))]
            state, digest = live.run(root, '2026-12-01', sig, cal, slots=2)
            self.assertEqual([p['ticker'] for p in state['positions']], ['CCC', 'BBB'])
            self.assertIn('CCC', digest)
            self.assertEqual(state['positions'][0]['exit'], '2026-12-05')
            again, d2 = live.run(root, '2026-12-01', sig, cal, slots=2)
            self.assertEqual(d2, digest)
            state, digest = live.run(root, '2026-12-05', [], cal, slots=2)
            self.assertEqual(state['positions'], [])
            self.assertIn('⏹', digest)


class SnapshotTests(unittest.TestCase):
    def test_collect_skew_and_resume(self):
        import tempfile
        import types
        import pandas as pd
        from edge_lab.midterm import snapshots

        class T:
            def __init__(self, t):
                self.t = t
                self.fast_info = {'last_price': 100.0}
                self.options = ('2026-12-05', '2027-01-08', '2027-03-19')
                self.eps_trend = pd.DataFrame({'current': [1.0], '30daysAgo': [0.9]}, index=['0q'])

            @property
            def eps_revisions(self):
                raise RuntimeError('no data')

            def option_chain(self, e):
                assert e == '2027-01-08'  # nearest 30 days (>= 10)
                calls = pd.DataFrame({'strike': [95, 100, 110], 'impliedVolatility': [0.30, 0.25, 0.2]})
                puts = pd.DataFrame({'strike': [85, 94, 100], 'impliedVolatility': [0.40, 0.35, 0.3]})
                return types.SimpleNamespace(calls=calls, puts=puts)

        yf = types.SimpleNamespace(Ticker=T)
        with tempfile.TemporaryDirectory() as root:
            r = snapshots.collect(root, '2026-12-09', names=['AAA', 'BBB'], pause=0, yf=yf)
            self.assertEqual(r['added'], 2)
            r = snapshots.collect(root, '2026-12-09', names=['AAA', 'BBB', 'CCC'], pause=0, yf=yf)
            self.assertEqual((r['added'], r['total']), (1, 3))
            import json
            from pathlib import Path
            row = json.loads((Path(root) / 'data/midterm_snapshots/2026-12-09.jsonl').read_text().splitlines()[0])
            self.assertEqual(row['option']['call_strike'], 100)
            self.assertEqual(row['option']['put_strike'], 94)
            self.assertAlmostEqual(row['option']['skew'], 0.10)
            self.assertIn('eps_revisions_error', row)
            self.assertEqual(row['eps_trend']['0q']['30daysAgo'], 0.9)


class ForwardTests(unittest.TestCase):
    def test_s3_cluster_cooldown(self):
        import tempfile
        from edge_lab.midterm import forward

        def row(t, o, v, title='', trade='2026-12-01', plan=''):
            return dict(ticker=t, owner_cik=o, value=v, title=title, trade=trade, filed=trade, plan=plan)

        batches = [[row('AAA', '1', 5e4), row('AAA', '2', 4e4), row('AAA', '3', 3e4),
                    row('BBB', '4', 1e6, 'CEO'), row('BBB', '5', 1e3),
                    row('CCC', '6', 1e6), row('CCC', '7', 1e6, plan='1'),
                    row('ZZZ', '8', 1e6, 'CFO'), row('ZZZ', '9', 1e6)], []]

        def fetch(seen):
            return batches.pop(0), [('acc1', '2026-12-01')]

        with tempfile.TemporaryDirectory() as root:
            new = forward.run(root, '2026-12-02', fetch=fetch, members={'AAA', 'BBB', 'CCC'})
            self.assertEqual([s['ticker'] for s in new], ['AAA', 'BBB'])
            self.assertTrue(all(s['grade'] == 'C' for s in new))
            again = forward.run(root, '2026-12-03', fetch=fetch, members={'AAA', 'BBB', 'CCC'})
            self.assertEqual(again, [])  # cooldown: same clusters do not fire twice
