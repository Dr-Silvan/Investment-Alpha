import json, tempfile, unittest
from pathlib import Path

import numpy as np

from edge_lab.events import Event
from edge_lab.ledger import record
from edge_lab.splits import default_holdout_start, judge, markdown, reserved_tickers, validate
from tests.test_edge_lab import make_bars

FIXTURE = Path(__file__).parent / 'fixtures/primary_baseline_v1/history'


def universe(edge_until=None, tickers='ABCDEFGHIJKLMNOP', seed=5):
    """Signals every 25 bars, followed by a 5% rise only before `edge_until` (bar index)."""
    rng = np.random.default_rng(seed)
    bars, events = {}, []
    for t in tickers:
        moves = rng.normal(0, 0.01, 1500)
        for i in range(10, 1450, 25):
            if edge_until is None or i < edge_until:
                moves[i + 2] += 0.05
            events.append((t, i))
        bars[t] = make_bars(100 * np.exp(np.cumsum(moves)))
    return bars, [Event(t, bars[t][i]['date'], 'S', 'BUY_CANDIDATE') for t, i in events]


class SplitTests(unittest.TestCase):
    def test_reserved_tickers_stable_under_universe_changes(self):
        a = reserved_tickers(['AAPL', 'MSFT', 'NVDA', 'SPY', 'TGT'])
        b = reserved_tickers(['AAPL', 'MSFT', 'NVDA', 'SPY', 'TGT', 'ZZZ'])
        self.assertEqual([t for t in b if t != 'ZZZ'], a)

    def test_default_holdout_is_last_40_percent(self):
        self.assertEqual(default_holdout_start('2021-10-21', '2026-10-21'), '2024-10-21')

    def test_lasting_edge_validates(self):
        bars, events = universe()
        start, end = bars['A'][0]['date'], bars['A'][-1]['date']
        rows = validate(events, bars, start, end, horizons=(5,), sims=300)['rows']
        self.assertEqual(rows[0]['verdict'], 'validated_edge')

    def test_edge_that_disappears_fails(self):
        bars, events = universe(edge_until=900)  # edge only in the first 60% of bars
        start, end = bars['A'][0]['date'], bars['A'][-1]['date']
        result = validate(events, bars, start, end, horizons=(5,), sims=300)
        self.assertEqual(result['rows'][0]['development']['verdict'], 'in_sample_edge_candidate')
        self.assertEqual(result['rows'][0]['verdict'], 'failed_out_of_sample')
        self.assertIn('검증 실패', markdown(result))
        json.dumps(result)

    def test_holdout_and_reserved_are_disjoint_from_development(self):
        bars, events = universe()
        start, end = bars['A'][0]['date'], bars['A'][-1]['date']
        result = validate(events, bars, start, end, horizons=(5,), sims=50)
        self.assertFalse(set(result['development_tickers']) & set(result['reserved_tickers']))
        self.assertEqual(set(result['development_tickers']) | set(result['reserved_tickers']), set(bars))

    def test_judge_small_development(self):
        small = dict(verdict='sample_too_small', excess=0.01, clusters=10)
        ok = dict(excess=0.01, clusters=20)
        self.assertEqual(judge(small, ok, ok, ok, dict(years=5, positive_years=4)), 'consistent_but_small')
        self.assertEqual(judge(small, ok, dict(ok, excess=-0.01), ok, dict(years=5, positive_years=4)),
                         'development_sample_too_small')


class LedgerTests(unittest.TestCase):
    def test_warns_only_when_a_different_rule_saw_the_holdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ledger.jsonl'
            self.assertIsNone(record(path, '2024-01-01', '2026-01-01', 'r1', ['A']))
            self.assertIsNone(record(path, '2024-01-01', '2026-01-01', 'r1', ['A']))
            self.assertIsNotNone(record(path, '2024-01-01', '2026-01-01', 'r2', ['A']))
            self.assertIsNone(record(path, '2025-01-01', '2026-01-01', 'r3', ['A']))


class HarmonicsAdapterTests(unittest.TestCase):
    def test_matches_live_signal_rule_on_fixture(self):
        from edge_lab.harmonics_adapter import harmonic_events
        bars = {'OKE': json.loads((FIXTURE / 'OKE.json').read_text())['bars'][:900]}
        start, end = bars['OKE'][200]['date'], bars['OKE'][-1]['date']
        events = harmonic_events(bars, start, end)
        self.assertTrue(events)
        self.assertTrue(all(e.strategy == 'Harmonics' and start <= e.session <= end for e in events))
        self.assertEqual(len({e.session for e in events}), len(events))


if __name__ == '__main__':
    unittest.main()
