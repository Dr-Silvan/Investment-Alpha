import unittest
from datetime import date, timedelta

from edge_lab import plans
from edge_lab.candidates import new_signals, rs_percentiles
from edge_lab.levels import cluster, strength
from edge_lab.patterns import best_line, classify


def zone(bottom, top, s, fams=('x',)):
    return dict(bottom=bottom, top=top, strength=s, families=list(fams), sources=[])


def bars(rows):
    return [dict(date=(date(2020, 1, 1) + timedelta(days=i)).isoformat(), open=o, high=h, low=l, close=c,
                 volume=1000) for i, (o, h, l, c) in enumerate(rows)]


class ZoneTests(unittest.TestCase):
    def test_fib_counts_per_leg_up_to_two(self):
        m = [('fib', 'a', 10, 'leg1'), ('fib', 'b', 10.1, 'leg2'), ('fib', 'c', 10.2, 'leg3'), ('vp', 'poc', 10, 'p')]
        self.assertEqual(strength(m), 3)
        self.assertEqual(strength([('fib', 'a', 10, 'leg1'), ('fib', 'b', 10, 'leg1')]), 1)

    def test_zone_is_at_most_half_atr_thick(self):
        lv = [('hl', 'a', 10.0, 1), ('vp', 'b', 10.4, 2), ('flip', 'c', 10.6, 3)]
        z = cluster(lv, atr=1.0)
        self.assertEqual([(x['bottom'], x['top'], x['strength']) for x in z], [(10.0, 10.4, 2), (10.6, 10.6, 1)])


class PlanTests(unittest.TestCase):
    def test_prefers_strongest_weaker_side_and_stops_at_first_strong_target(self):
        zl = [zone(97, 97.2, 2), zone(95, 95.3, 3), zone(104, 104.2, 2), zone(110, 110.2, 3), zone(115, 115, 4)]
        p, why = plans.make_plan(zl, ref=100, atr=2, window=(0, 3))
        self.assertIsNone(why)
        self.assertEqual(p['stop_zone']['bottom'], 95)       # strength 3 below
        self.assertEqual(p['t1'], 110)                       # first strong zone; 115 is beyond it
        self.assertAlmostEqual(p['stop'], 95 - 0.5)
        self.assertEqual(p['t2'], 115)

    def test_tie_goes_to_closer_target_and_rr_floor(self):
        zl = [zone(96, 96, 2), zone(107, 107, 2), zone(109, 109, 2)]
        p, _ = plans.make_plan(zl, ref=100, atr=2, window=(0, 3))
        self.assertEqual(p['t1'], 107)
        p, why = plans.make_plan([zone(97, 97, 2), zone(103, 103, 2)], ref=100, atr=1, window=(0, 4))
        self.assertIsNone(p)
        self.assertEqual(why, 'rr_below_1.5')

    def test_required_family(self):
        zl = [zone(96, 96, 2, ('hl', 'vp')), zone(110, 110, 2)]
        self.assertEqual(plans.make_plan(zl, 100, 2, require='anchor', window=(0, 3))[1], 'no_stop_zone')
        zl[0]['families'].append('anchor')
        self.assertIsNotNone(plans.make_plan(zl, 100, 2, require='anchor', window=(0, 3))[0])

    def test_stop_window(self):
        zl = [zone(99.9, 99.95, 3), zone(98.5, 98.6, 2), zone(104, 104, 3)]
        p, _ = plans.make_plan(zl, ref=100, atr=1)
        self.assertEqual(p['stop_zone']['bottom'], 98.5)   # the strong zone is closer than 0.5 ATR
        self.assertEqual(plans.make_plan([zone(97, 97, 2), zone(110, 110, 3)], 100, 1)[1], 'no_stop_zone')

    def test_harmonic_falls_back_to_x(self):
        p, _ = plans.harmonic_plan([], ref=100, atr=1, x=95, a=130, d=98, window=(0, 9))
        self.assertAlmostEqual(p['stop'], 94.75)
        self.assertAlmostEqual(p['t1'], 98 + 0.382 * 32)


def plan(stop=95, t1=110, t2=None, top=None):
    return dict(stop=stop, t1=t1, t1_zone=zone(t1, top or t1, 3), t2=t2, atr=1.0)


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.cost, plans.COST = plans.COST, 0

    def tearDown(self):
        plans.COST = self.cost

    def test_entry_modes(self):
        p = plan()
        b = bars([(100, 101, 99, 100), (94, 96, 93, 95)])
        self.assertEqual(plans.enter(b, 0, p, 'open'), (None, 'gap_below_stop'))
        b = bars([(100, 101, 99, 100), (105, 106, 104, 105), (104, 105, 100, 101)])
        cap = (110 + 1.5 * 95) / 2.5
        self.assertEqual(plans.enter(b, 0, p, 'open'), ((1, 105), None))
        self.assertEqual(plans.enter(b, 0, p, 'limit1'), (None, 'unfilled'))
        self.assertEqual(plans.enter(b, 0, p, 'limit3'), ((2, cap), None))

    def test_close_stop_sells_next_open(self):
        b = bars([(100, 101, 99, 100), (100, 100, 94, 94.5), (93, 94, 92, 93)] + [(93, 94, 92, 93)] * 70)
        r = plans.simulate(b, 0, 100, plan(), 'A')
        self.assertEqual((r['how'], r['held']), ('stop', 2))
        self.assertAlmostEqual(r['ret'], -0.07)

    def test_a_target_and_b_runner(self):
        up = [(100, 101, 99, 100), (100, 111, 100, 111), (111, 113, 110, 112), (112, 121, 112, 120)]
        b = bars(up + [(120, 121, 119, 120)] * 70)
        self.assertAlmostEqual(plans.simulate(b, 0, 100, plan(t2=120), 'A')['ret'], 0.10)
        r = plans.simulate(b, 0, 100, plan(t2=120), 'B')
        self.assertEqual(r['how'], 'target2')
        self.assertAlmostEqual(r['ret'], 0.20)
        r = plans.simulate(b, 0, 100, plan(t2=120), 'C')
        self.assertAlmostEqual(r['ret'], 0.15)

    def test_b_failed_breakout_sells_next_open(self):
        b = bars([(100, 101, 99, 100), (100, 111, 100, 108), (107, 108, 106, 107)] + [(107, 108, 106, 107)] * 70)
        r = plans.simulate(b, 0, 100, plan(t2=120), 'B')
        self.assertEqual((r['how'], r['held']), ('runner_sell', 2))
        self.assertAlmostEqual(r['ret'], 0.07)

    def test_without_t2_b_equals_a(self):
        b = bars([(100, 101, 99, 100), (100, 111, 100, 108)] + [(108, 109, 107, 108)] * 70)
        self.assertEqual(plans.simulate(b, 0, 100, plan(), 'B')['how'], 'target')

    def test_two_day_confirmation(self):
        b = bars([(100, 101, 99, 100), (100, 100, 94, 94.5), (95, 97, 95, 96)] + [(96, 97, 95, 96)] * 70)
        self.assertEqual(plans.simulate(b, 0, 100, plan(), 'A', confirm=1)['how'], 'stop')
        self.assertEqual(plans.simulate(b, 0, 100, plan(), 'A', confirm=2)['how'], 'time')


class PatternTests(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify(0.0, 0.0, 10, 10), 'channel')
        self.assertEqual(classify(0.0, 1.0, 10, 5), 'ascending triangle')
        self.assertEqual(classify(-1.0, 1.0, 10, 5), 'symmetric triangle')
        self.assertEqual(classify(1.0, 2.0, 10, 5), 'rising wedge')
        self.assertEqual(classify(-2.0, -1.0, 10, 5), 'falling wedge')
        self.assertIsNone(classify(0.0, 0.0, 10, 20))

    def test_line_touches(self):
        import numpy as np
        pts = [(0, 10.0), (10, 10.05), (20, 9.95), (30, 10.0)]
        closes = np.full(40, 9.0)
        line = best_line(pts, closes, 39, 1.0, +1)
        self.assertEqual(line[0], 4)
        closes[25:28] = 12.0  # three closes far above the upper line void it
        self.assertIsNone(best_line(pts, closes, 39, 1.0, +1))


class CandidateTests(unittest.TestCase):
    def test_rs_percentiles(self):
        rows = {f'T{k}': [(f'd{i}', 100 + k * i) for i in range(70)] for k in range(25)}
        rs = rs_percentiles(rows)
        self.assertAlmostEqual(rs['T24']['d69'], 1.0)
        self.assertAlmostEqual(rs['T0']['d69'], 0.0)

    def test_gap_avwap_first_pullback(self):
        class D:
            pass
        rows = [(100, 101, 99, 100)] * 30 + [(104, 106, 103, 105)] + [(106, 108, 106, 107)] * 3 + \
               [(106, 106, 103.5, 106)] + [(105, 106, 104, 105)] * 5
        d = D()
        d.bars = bars(rows)
        for b in d.bars:
            b['volume'] = 1000
        d.bars[30]['volume'] = 5000
        d.s = dict(EMA21=[None] * len(rows), EMA50=[None] * len(rows))
        d.vol_avg = [None if i < 20 else 1000 for i in range(len(rows))]
        d.atr = lambda i: 1.0
        d.map = type('M', (), {'volume_levels': lambda self, i: []})()
        found = [s for s in new_signals(d, since=25) if s['strategy'] == '실적 갭 AVWAP']
        self.assertEqual([s['index'] for s in found], [34])


if __name__ == '__main__':
    unittest.main()


class FilterTests(unittest.TestCase):
    def test_blocked(self):
        from edge_lab.rescore import blocked

        class D:
            pass
        d = D()
        d.bars = bars([(100, 101, 99, 100)] * 60 + [(110, 111, 109, 110)] * 5)
        d.vol_avg = [1000] * 65
        d.rsi = lambda i: 70.0
        sig = dict(index=61)
        self.assertIsNone(blocked(d, sig, 62, dict(ret60_min=0.07)))
        self.assertEqual(blocked(d, sig, 62, dict(ret60_max=0.05)), 'filter:ret60_max')
        self.assertEqual(blocked(d, sig, 62, dict(rsi_max=65)), 'filter:rsi_max')
        self.assertEqual(blocked(d, sig, 62, dict(rsi_min=75)), 'filter:rsi_min')
        d.atr = lambda i: 2.0
        self.assertEqual(blocked(d, sig, 62, dict(atr_pct_min=0.03)), 'filter:atr_pct_min')
        d.atr = lambda i: 4.0
        self.assertIsNone(blocked(d, sig, 62, dict(atr_pct_min=0.03)))
        d.bars[62]['volume'] = 1600
        self.assertEqual(blocked(d, sig, 62, dict(reaction_volume_max=1.5)), 'filter:reaction_volume_max')

    def test_rr_cap_picks_closer_target(self):
        zl = [zone(98, 98, 2), zone(104, 104, 2), zone(108, 108, 3)]
        self.assertEqual(plans.make_plan(zl, 100, 2, window=(0, 3))[0]['t1'], 104)
        zl = [zone(98, 98, 2), zone(103.2, 103.2, 2), zone(108, 108, 3)]
        self.assertEqual(plans.make_plan(zl, 100, 2, window=(0, 3))[0]['t1'], 108)
        self.assertEqual(plans.make_plan([zone(98, 98, 2), zone(108, 108, 3)], 100, 2, window=(0, 3), rr_max=2.0)[1],
                         'rr_below_1.5')
