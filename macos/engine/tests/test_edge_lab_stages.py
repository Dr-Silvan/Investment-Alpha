import unittest
from datetime import date, timedelta

import numpy as np

from edge_lab.price_map import TickerMap, pivots, profile, zones
from edge_lab.stages import Episode, RULES, V2, manage

V1 = dict(RULES, exit_mode='targets')


def bars_from(rows, start=date(2020, 1, 1)):
    return [dict(date=(start + timedelta(days=i)).isoformat(), open=o, high=h, low=l, close=c, volume=v)
            for i, (o, h, l, c, v) in enumerate(rows)]


class FakeData:
    def __init__(self, rows, ema21=None):
        self.bars = bars_from(rows)
        self.dates = [b['date'] for b in self.bars]
        self.s = dict(EMA21=ema21 or [None] * len(rows))


class ProfileTests(unittest.TestCase):
    def test_hand_computed_profile(self):
        # Range 0..10 in 10 rows (step 1). Wide bar spreads 100 over 11 buckets
        # (the Pine loop includes the bucket that starts at the range high);
        # the narrow bar puts 50 into buckets 2 and 3.
        high = np.array([10.0, 3.0]); low = np.array([0.0, 2.0]); vol = np.array([100.0, 50.0])
        p = profile(high, low, vol, 0, 1, 0, 1, rows=10, va=0.68)
        self.assertAlmostEqual(p['poc'], 2.5)
        self.assertAlmostEqual(p['val'], 2.0)
        self.assertAlmostEqual(p['vah'], 7.0)

    def test_empty_or_flat_profile(self):
        high = np.array([5.0, 5.0]); low = np.array([5.0, 5.0]); vol = np.array([1.0, 1.0])
        self.assertIsNone(profile(high, low, vol, 0, 1, 0, 1))
        self.assertIsNone(profile(high, low, vol, 1, 0, 0, 1))


class PivotTests(unittest.TestCase):
    def test_pivot_is_known_only_after_right_bars(self):
        highs = np.array([1, 2, 5, 2, 1, 1, 1], dtype=float)
        lows = highs - 0.5
        found = pivots(highs, lows, 2)
        self.assertIn(('H', 2, 5.0, 4), found)
        self.assertFalse(any(p[1] == 2 for p in pivots(highs[:4], lows[:4], 2)))

    def test_ties_are_not_pivots(self):
        highs = np.array([1, 5, 5, 1, 1], dtype=float)
        self.assertFalse([p for p in pivots(highs, highs - 1, 1) if p[0] == 'H'])


class MapTests(unittest.TestCase):
    def make(self, n=260, seed=1):
        rng = np.random.default_rng(seed)
        close = 100 + np.cumsum(rng.normal(0, 1, n))
        rows = [(c, c + 1, c - 1, c, 1000 + 10 * i) for i, c in enumerate(close)]
        return bars_from(rows)

    def test_levels_do_not_change_when_future_changes(self):
        bars = self.make()
        ema = [b['close'] for b in bars]
        i = 200
        full = TickerMap(bars, ema, ema, ema).levels(i, [('AVWAP', 100.0)])
        future = [dict(b) for b in bars]
        for b in future[i + 1:]:
            b['high'] *= 3; b['low'] *= 0.3; b['volume'] *= 50
        changed = TickerMap(future, ema, ema, ema).levels(i, [('AVWAP', 100.0)])
        self.assertEqual(full, changed)
        cut = TickerMap(bars[:i + 1], ema[:i + 1], ema[:i + 1], ema[:i + 1]).levels(i, [('AVWAP', 100.0)])
        self.assertEqual(full, cut)

    def test_zone_needs_two_families(self):
        atr = 1.0
        same = zones([('ema', 'EMA21', 100.0), ('ema', 'EMA50', 100.2)], atr)
        self.assertEqual(same, [])
        mixed = zones([('ema', 'EMA21', 100.0), ('vp', 'VP POC', 100.4), ('fib', 'Fib 0.5', 103.0)], atr)
        self.assertEqual(len(mixed), 1)
        self.assertEqual(mixed[0]['families'], ['ema', 'vp'])
        self.assertAlmostEqual(mixed[0]['bottom'], 100.0)

    def test_zone_width_is_capped(self):
        chain = [('ema', 'a', 100.0), ('vp', 'b', 100.5), ('fib', 'c', 101.0), ('swing', 'd', 101.5),
                 ('strategy', 'e', 102.0)]
        out = zones(chain, 1.0)
        self.assertTrue(all(z['top'] - z['bottom'] <= 1.5 for z in out))


class ManageTests(unittest.TestCase):
    def episode(self, data, entry=100.0, stop=95.0, t1=110.0, t2=120.0):
        ep = Episode('T', 's', 0, data.dates[0], stop=stop, t1=t1, t2=t2)
        ep.entry_index, ep.entry = 1, entry
        return ep

    def test_stop_wins_when_both_touched_same_day(self):
        data = FakeData([(100, 100, 100, 100, 1), (100, 111, 94, 105, 1)] + [(105, 106, 104, 105, 1)] * 30)
        ep = self.episode(data)
        manage(data, ep, dict(V1, cost_bps=0))
        self.assertEqual(ep.exit_reason, 'stop')
        self.assertAlmostEqual(ep.ret, -0.05)
        self.assertAlmostEqual(ep.r_multiple, -1.0)

    def test_half_at_t1_then_breakeven(self):
        rows = [(100, 100, 100, 100, 1), (100, 101, 99, 100, 1), (100, 111, 100, 108, 1),
                (108, 108, 99, 100, 1)] + [(100, 101, 99, 100, 1)] * 40
        data = FakeData(rows)
        ep = self.episode(data)
        manage(data, ep, dict(V1, cost_bps=0))
        self.assertEqual(ep.exit_reason, 'breakeven')
        self.assertAlmostEqual(ep.ret, 0.05)

    def test_gap_below_stop_exits_at_open(self):
        rows = [(100, 100, 100, 100, 1), (100, 101, 99, 100, 1), (90, 91, 89, 90, 1)] + [(90, 91, 89, 90, 1)] * 30
        data = FakeData(rows)
        ep = self.episode(data)
        manage(data, ep, dict(V1, cost_bps=0))
        self.assertAlmostEqual(ep.ret, -0.10)

    def test_time_stop_without_t1(self):
        data = FakeData([(100, 100, 100, 100, 1)] + [(100, 101, 99, 101, 1)] * 30)
        ep = self.episode(data)
        manage(data, ep, dict(V1, cost_bps=0))
        self.assertEqual(ep.exit_reason, 'time')
        self.assertEqual(ep.hold, RULES['t1_time_stop'])

    def test_ema_trail_after_t1_sells_next_open(self):
        rows = [(100, 100, 100, 100, 1), (100, 111, 100, 109, 1), (109, 109, 104, 104, 1),
                (103, 104, 102, 103, 1)] + [(103, 104, 102, 103, 1)] * 40
        ema = [None, 100, 106, 106] + [106] * 40
        data = FakeData(rows, ema)
        ep = self.episode(data)
        manage(data, ep, dict(V1, cost_bps=0))
        self.assertEqual(ep.exit_reason, 'ema21_trail')
        self.assertAlmostEqual(ep.ret, 0.5 * 0.10 + 0.5 * 0.03)


class StopHoldTests(unittest.TestCase):
    def run_rows(self, rows):
        data = FakeData(rows)
        ep = Episode('T', 's', 0, data.dates[0], stop=95.0, t1=110.0)
        ep.entry_index, ep.entry = 1, 100.0
        manage(data, ep, dict(V2, cost_bps=0))
        return ep

    def test_holds_twenty_sessions_through_targets(self):
        ep = self.run_rows([(100, 100, 100, 100, 1)] + [(100, 120, 99, 101, 1)] * 19 + [(101, 102, 100, 112, 1)] * 5)
        self.assertEqual((ep.exit_reason, ep.hold), ('time', 20))
        self.assertAlmostEqual(ep.ret, 0.12)

    def test_stop_exits_early(self):
        ep = self.run_rows([(100, 100, 100, 100, 1), (100, 101, 99, 100, 1), (98, 99, 94, 96, 1)] + [(96, 97, 95.5, 96, 1)] * 30)
        self.assertEqual((ep.exit_reason, ep.hold), ('stop', 2))
        self.assertAlmostEqual(ep.ret, -0.05)


if __name__ == '__main__':
    unittest.main()
