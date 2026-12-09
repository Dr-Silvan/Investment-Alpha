import json, sqlite3, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from edge_lab.baselines import random_entry_null, ticker_pools
from edge_lab.events import Event, drop_overlapping, load_events
from edge_lab.outcomes import excursions, forward_return
from edge_lab.report import build, markdown
from edge_lab.stats import benjamini_hochberg, block_ids, cluster_bootstrap_ci


def make_bars(closes, start=date(2020, 1, 1)):
    return [dict(date=(start + timedelta(days=i)).isoformat(), open=c, high=c * 1.01,
                 low=c * 0.99, close=c, volume=1) for i, c in enumerate(closes)]


class OutcomeTests(unittest.TestCase):
    def test_next_open_entry_and_costs(self):
        bars = make_bars([100, 100, 110, 121])
        bars[1]['open'] = 100
        self.assertAlmostEqual(forward_return(bars, 0, 2, cost_bps=0), 0.21)
        self.assertAlmostEqual(forward_return(bars, 0, 2, cost_bps=10), 121 * .999 / (100 * 1.001) - 1)

    def test_incomplete_window_is_none(self):
        bars = make_bars([100] * 5)
        self.assertIsNone(forward_return(bars, 2, 2))
        self.assertIsNone(excursions(bars, 3, 2))
        self.assertIsNotNone(forward_return(bars, 1, 2))

    def test_bad_price_is_none(self):
        bars = make_bars([100] * 5)
        bars[1]['open'] = 0
        self.assertIsNone(forward_return(bars, 0, 2))


class EventTests(unittest.TestCase):
    def test_drop_overlapping_per_ticker_and_strategy(self):
        bars = {'A': make_bars([1] * 30), 'B': make_bars([1] * 30)}
        d = lambda i: bars['A'][i]['date']
        events = [Event('A', d(0), 'S', 'BUY_CANDIDATE'), Event('A', d(3), 'S', 'BUY_CANDIDATE'),
                  Event('A', d(5), 'S', 'BUY_CANDIDATE'), Event('A', d(3), 'T', 'BUY_CANDIDATE'),
                  Event('B', d(1), 'S', 'BUY_CANDIDATE')]
        kept = drop_overlapping(events, bars, horizon=5)
        self.assertEqual({(e.ticker, e.strategy, e.session) for e in kept},
                         {('A', 'S', d(0)), ('A', 'S', d(5)), ('A', 'T', d(3)), ('B', 'S', d(1))})

    def test_load_events_reads_only_requested_kinds(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(Path(tmp) / 'replay.sqlite3')
            db.execute('CREATE TABLE signals(id TEXT,ticker TEXT,session TEXT,strategy TEXT,kind TEXT,cohort TEXT,rule TEXT,payload TEXT,outcome TEXT)')
            db.execute("INSERT INTO signals VALUES ('1','A','2020-01-02','Discount 50','BUY_CANDIDATE','','','','')")
            db.execute("INSERT INTO signals VALUES ('2','A','2020-01-03','Laser','SUSPICION_STARTED','','','','')")
            db.commit(); db.close()
            self.assertEqual(load_events(tmp), [Event('A', '2020-01-02', 'Discount 50', 'BUY_CANDIDATE')])


class StatsTests(unittest.TestCase):
    def test_bh_matches_reference(self):
        q = benjamini_hochberg([0.01, 0.04, 0.03, 0.2])
        np.testing.assert_allclose(q, [0.04, 0.16 / 3, 0.16 / 3, 0.2])

    def test_cluster_ci_widens_when_signals_bunch(self):
        rng = np.random.default_rng(1)
        shocks = rng.normal(0, 1, 20)
        values = np.repeat(shocks, 10)  # ten copies of each shock: really only 20 observations
        naive = cluster_bootstrap_ci(values, np.arange(200))
        clustered = cluster_bootstrap_ci(values, np.repeat(np.arange(20), 10))
        self.assertGreater(clustered[1] - clustered[0], 2 * (naive[1] - naive[0]))

    def test_block_ids(self):
        cal = ['d%02d' % i for i in range(10)]
        self.assertEqual(block_ids(['d00', 'd04', 'd05', 'd09'], cal, 5).tolist(), [0, 0, 1, 1])

    def test_random_null_matches_pool_mean(self):
        pools = {'A': np.array([0.0, 0.1]), 'B': np.array([1.0])}
        null = random_entry_null(['A', 'A', 'B'], pools, sims=4000, seed=2)
        self.assertAlmostEqual(null.mean(), (0.05 * 2 + 1) / 3, places=2)


class BuildTests(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(3)
        self.bars = {}
        self.events = []
        for t in 'ABCDEFGH':
            moves = rng.normal(0, 0.01, 1500)
            # Every 25th bar is followed by a clear 5% rise: the "skilled" strategy sees it coming.
            for i in range(10, 1450, 25):
                moves[i + 2] += 0.05
                self.events.append((t, i))
            self.bars[t] = make_bars(100 * np.exp(np.cumsum(moves)))
        self.start, self.end = self.bars['A'][0]['date'], self.bars['A'][-1]['date']

    def run_build(self, strategy_events):
        events = [Event(t, self.bars[t][i]['date'], s, 'BUY_CANDIDATE') for t, i, s in strategy_events]
        return build(events, self.bars, self.start, self.end, horizons=(5,), sims=500)

    def test_skill_detected_and_random_is_not(self):
        rng = np.random.default_rng(4)
        skilled = [(t, i, 'Skilled') for t, i in self.events]
        lucky = [(t, int(rng.integers(0, 1400)), 'Random') for t, _ in self.events]
        rows = {r['strategy']: r for r in self.run_build(skilled + lucky)['rows']}
        self.assertEqual(rows['Skilled']['verdict'], 'in_sample_edge_candidate')
        self.assertGreater(rows['Skilled']['ci_low'], 0)
        self.assertNotEqual(rows['Random']['verdict'], 'in_sample_edge_candidate')

    def test_small_sample_flagged_and_report_renders(self):
        result = self.run_build([(t, i, 'Few') for t, i in self.events[:5]])
        self.assertEqual(result['rows'][0]['verdict'], 'sample_too_small')
        self.assertIn('표본 부족', markdown(result))
        json.dumps(result)


if __name__ == '__main__':
    unittest.main()
