import json
import unittest
from datetime import date, timedelta
from unittest.mock import patch

from engine import Bar
from supplemental import analyze as v1, series
from supplemental_v2 import analyze, stochastic_events, cross, group_summary, indicator


def bars(n=250):
    return [Bar((date(2020, 1, 1)+timedelta(days=i)).isoformat(),
                100+i*.1, 102+i*.1, 98+i*.1, 101+i*.1, 1000)
            for i in range(n)]


def item(result, name):
    return next(x for x in result['indicators'] if x['name'] == name)


class SupplementalV2Tests(unittest.TestCase):
    def test_persistent_macd_is_not_new_signal(self):
        result = analyze(bars())
        macd = item(result, 'MACD')
        self.assertEqual(macd['state'], 'bullish')
        self.assertEqual(macd['events'], [])
        self.assertEqual(result['policy'], 'explanation_only')

    def test_stochastic_requires_joint_oversold(self):
        events = stochastic_events([10, 25, 35], [25, 26, 36])
        self.assertFalse(any(e['code'].startswith('RECOVER') for day in events for e in day))

    def test_staggered_recovery_once_and_rearm(self):
        events = stochastic_events([10, 25, 26, 35, 36, 10, 40],
                                   [15, 18, 25, 34, 35, 15, 40])
        codes = [[e['code'] for e in day if e['code'].startswith('RECOVER')] for day in events]
        self.assertEqual(codes, [[], [], ['RECOVER20'], ['RECOVER30'], [], [], ['RECOVER20', 'RECOVER30']])
        self.assertEqual(events[-1][0]['episode_index'], 5)

    def test_episode_missing_resets_and_symmetric_exit(self):
        events = stochastic_events([10, None, 40, 90, 70, 60], [10, None, 40, 90, 75, 65])
        self.assertEqual(events[2], [])
        # Leaving 80 is not the book's separate cross while still above 80.
        self.assertEqual([e['code'] for e in events[4]], ['LEAVE80'])
        self.assertEqual(events[5], [])

    def test_cross_equality_boundary(self):
        self.assertFalse(cross(29, 30, 30))
        self.assertTrue(cross(30, 31, 30))
        self.assertTrue(cross(70, 69, 70, False))
        self.assertFalse(cross(None, 31, 30))

    def test_missing_is_not_neutral(self):
        result = analyze(bars(199))
        self.assertTrue(all(x['status'] == 'missing' and x['state'] is None and not x['events']
                            for x in result['indicators']))
        self.assertEqual(item(analyze(bars()), 'Harmonics')['state'], 'neutral')
        self.assertEqual(item(analyze(bars()), 'Harmonics')['status'], 'valid')

    def test_break_restarts_warmup(self):
        data = bars(450)
        result = analyze(data, break_before=[data[300].date])
        self.assertIsNone(item(result, 'MACD')['state'])
        self.assertEqual(result['segment_start'], data[300].date)
        self.assertEqual(item(analyze(data, break_before=[data[250].date]), 'MACD')['status'], 'valid')

    def test_zero_volume_resets_volume_only(self):
        data = bars()
        b = data[-1]
        data[-1] = Bar(b.date, b.open, b.high, b.low, b.close, 0)
        result = analyze(data)
        self.assertEqual(item(result, 'MACD')['status'], 'valid')
        self.assertEqual(item(result, 'OBV')['status'], 'missing')
        self.assertEqual(item(result, 'CMF')['status'], 'missing')
        # 21 positive-volume bars are needed after the bad observation.
        data = bars(280)
        b = data[250]; data[250] = Bar(b.date, b.open, b.high, b.low, b.close, 0)
        self.assertEqual(item(analyze(data[:271]), 'OBV')['status'], 'missing')
        self.assertEqual(item(analyze(data[:272]), 'OBV')['status'], 'valid')

    def test_gap_boundary_touch_and_new_gap(self):
        data = bars(280)
        # Move whole later regime, creating one gap, not a gap back next day.
        for i in range(250, len(data)):
            b = data[i]; data[i] = Bar(b.date, b.open+20, b.high+20, b.low+20, b.close+20, b.volume)
        self.assertEqual(item(analyze(data[:271]), 'CMF')['reason_codes'], ['PRICE_GAP_HOLD_21'])
        self.assertEqual(item(analyze(data[:272]), 'CMF')['status'], 'valid')
        b = data[275]; data[275] = Bar(b.date, b.open+20, b.high+20, b.low+20, b.close+20, b.volume)
        self.assertEqual(item(analyze(data[:276]), 'CMF')['status'], 'missing')
        touching = bars()
        b = touching[-1]; prev = touching[-2]
        touching[-1] = Bar(b.date, prev.high, prev.high+2, prev.high, prev.high+1, 1000)
        self.assertEqual(item(analyze(touching), 'CMF')['status'], 'valid')

    def test_hand_computed_constant_geometry_values(self):
        s = series(bars())
        # Every bar has MFM=(2*(low+3)-high-low)/4 = 1/2.
        self.assertAlmostEqual(s['CMF'][-1], .5)
        self.assertEqual(s['RSI'][14], 100)
        self.assertIsNone(s['RSI'][13])
        self.assertEqual(s['OBV'][-1], 249000)
        self.assertEqual(s['ATR'][13], 4)
        self.assertIsNone(s['ATR'][12])
        self.assertAlmostEqual(s['ADX'][-1], 100)
        # 25-bar window spans 6.4; current close is 5.4 above its low.
        self.assertIsNone(s['Stochastic'][27])
        self.assertAlmostEqual(s['Stochastic'][28], 100*5.4/6.4)
        self.assertIsNone(s['D'][31])
        self.assertAlmostEqual(s['D'][32], 100*5.4/6.4)
        # EMA(first sample seed) closed-form for a linear slope of 0.1.
        expected = {}
        for n in (12, 26):
            q = 1-2/(n+1)
            expected[n] = 101+.1*(249-q*(1-q**249)/(1-q))
        self.assertAlmostEqual(s['MACD'][-1], expected[12]-expected[26])

    def test_flat_and_finite_serialization(self):
        data = [Bar(b.date, 100, 100, 100, 100, 1000) for b in bars()]
        result = analyze(data)
        self.assertEqual(item(result, 'RSI')['status'], 'missing')
        self.assertEqual(item(result, 'Stochastic')['status'], 'missing')
        self.assertEqual(item(result, 'MACD')['state'], 'neutral')
        json.dumps(result, allow_nan=False)

    def test_divergence_separate_from_state_and_confirmation_event(self):
        data = bars()
        div = dict(vote='sell', confirmed=data[-1].date, second=data[-4].date)
        with patch('supplemental_v2.divergence', return_value=[div]):
            macd = item(analyze(data), 'MACD')
            self.assertEqual(macd['state'], 'bullish')
            self.assertEqual(macd['divergences'], [div])
            self.assertEqual([x['code'] for x in macd['events']], ['DIVERGENCE_CONFIRMED'])
        div['confirmed'] = data[-2].date
        with patch('supplemental_v2.divergence', return_value=[div]):
            self.assertEqual(item(analyze(data), 'MACD')['events'], [])

    def test_group_conflict_and_missing_coverage(self):
        items = [indicator('RSI', state='bullish'), indicator('Stochastic', state='bullish'),
                 indicator('MACD', state='bearish'), indicator('CMF', reason='GAP'),
                 indicator('OBV', state='bullish'), indicator('Harmonics', reason='UNVERIFIED')]
        groups = group_summary(items)
        self.assertEqual(groups[0]['state'], 'conflict')
        self.assertEqual(groups[1]['state'], 'bullish')
        self.assertEqual(groups[1]['coverage'], 'partial')
        self.assertIsNone(groups[2]['state'])

    def test_prefix_and_v1_unchanged(self):
        data = bars(270)
        original = v1(data[:240])
        result = analyze(data[:240])
        analyze(data)
        for i in range(240, len(data)):
            b = data[i]; data[i] = Bar(b.date, 1000, 1001, 999, 1000, 10)
        self.assertEqual(result, analyze(data[:240]))
        self.assertEqual(original, v1(data[:240]))

    def test_reject_bad_input_and_future(self):
        data = bars()
        with self.assertRaises(ValueError): analyze(data, asof=data[-2].date)
        with self.assertRaises(ValueError): analyze(data, break_before=['1999-01-01'])
        with self.assertRaises(ValueError): analyze(data[::-1])


if __name__ == '__main__':
    unittest.main()
