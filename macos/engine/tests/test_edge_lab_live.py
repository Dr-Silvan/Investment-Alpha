import json
import unittest
from pathlib import Path

from types import SimpleNamespace

from edge_lab.live import STRATEGY_OF, app_document, entry_window, stage_view
from edge_lab.stage_stats import HORIZONS, hold

HISTORY = Path(__file__).parent / 'fixtures/primary_baseline_v1/history'


def bars(ticker):
    return json.loads((HISTORY / f'{ticker}.json').read_text())['bars']


class HoldTests(unittest.TestCase):
    def test_hold_return_and_excursions(self):
        rows = [dict(date=str(i), open=10, high=h, low=l, close=c, volume=1)
                for i, (h, l, c) in enumerate([(10, 10, 10), (11, 9, 10), (12, 8, 11)])]
        ret, gain, draw = hold(rows, 1, 10.0, 1, cost_bps=0)
        self.assertAlmostEqual(ret, 0.1)
        self.assertAlmostEqual(gain, 0.2)
        self.assertAlmostEqual(draw, -0.2)
        self.assertIsNone(hold(rows, 1, 10.0, 2))  # window not finished


class LiveViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars = bars('AMZN')
        cls.view = stage_view(cls.bars, with_stats=True)

    def test_documents_for_every_strategy(self):
        close = self.bars[-1]['close']
        for sid in list(STRATEGY_OF) + ['laser']:
            stage, plan = app_document(self.view, sid, close)
            json.dumps([stage, plan], allow_nan=False)
            self.assertIn(stage['stage'], range(6))
            self.assertEqual(stage['version'], 'stage-v3.2')
            self.assertEqual(set(stage['current_conditions']) >= {'0', '1'}, True)
            if plan['status'] == 'valid':
                self.assertEqual(stage['lifecycle'], 'Active')
                self.assertLess(plan['stop'], plan['target'])
        stage, plan = app_document(self.view, 'laser', close)
        self.assertEqual((stage['stage'], plan['status']), (0, 'unavailable'))

    def test_chart_bands_are_clusters(self):
        cut = self.bars[:-170]  # Discount 50 episodes at Stage 2 on this date (stage-v3 plan zones)
        view, close, seen = stage_view(cut), cut[-1]['close'], 0
        for sid in STRATEGY_OF:
            stage, _ = app_document(view, sid, close)
            seen += len(stage['chart']['bands'])
            chart = stage['chart']
            self.assertTrue(all(l['kind'] in ('stop', 'trigger', 'entry') for l in chart['levels']))
            for b in chart['bands']:
                self.assertIn(b['kind'], ('support', 'target', 'resistance'))
                self.assertLessEqual(b['low'], b['high'])
                if b['families']:
                    self.assertGreaterEqual(len(b['families']), 1)  # strength may come from two Fibonacci legs
                    self.assertTrue(all(b['low'] - 1e-9 <= m['price'] <= b['high'] + 1e-9 for m in b['members']))
        self.assertGreater(seen, 0)

    def test_divergences_are_live_at_latest_bar(self):
        b = bars('AVGO')
        view = stage_view(b)
        found = view['divergences']
        self.assertTrue(found)
        for d in found:
            self.assertIn(d['vote'], ('buy', 'sell'))
            self.assertIn(d['indicator'], ('RSI', 'Stochastic', 'MACD', 'CMF', 'OBV'))
            self.assertLess(d['first'], d['second'])
            self.assertLessEqual(d['confirmed'], b[-1]['date'])

    def test_view_uses_only_supplied_bars(self):
        cut = self.bars[:-300]
        view = stage_view(cut)
        self.assertEqual(view['session'], cut[-1]['date'])
        self.assertEqual(view['stats']['end'] if 'stats' in view else cut[-1]['date'], cut[-1]['date'])
        for row in view['items']:
            self.assertLessEqual(row['session'], cut[-1]['date'])

    def test_stats_funnel_shrinks(self):
        stats = self.view['stats']['stats']
        for strategy, stages in stats.items():
            for d in map(str, HORIZONS):
                counts = [stages.get(str(k), {}).get(d, {}).get('n', 0) for k in range(1, 5)]
                self.assertEqual(counts, sorted(counts, reverse=True), (strategy, d, counts))
                for k in range(5):
                    cell = stages.get(str(k), {}).get(d)
                    if cell and cell['n']:
                        self.assertTrue(0 <= cell['win'] <= 1)


class EntryWindowTests(unittest.TestCase):
    def test_window_counts_remaining_sessions_and_rr(self):
        ep = SimpleNamespace(trigger=110.0, max_entry=115.0, stop=100.0, t1=140.0, deadline=12)
        w = entry_window(ep, '2026-12-04', 10)  # Friday; deadline two sessions ahead
        self.assertEqual(w['sessions_left'], 2)
        self.assertEqual((w['start'], w['until']), ('2026-12-07', '2026-12-08'))
        self.assertAlmostEqual(w['rr'], 3.0)
        self.assertEqual((w['trigger'], w['max_entry'], w['stop'], w['target']), (110.0, 115.0, 100.0, 140.0))


if __name__ == '__main__':
    unittest.main()


class GaugeSplitTests(unittest.TestCase):
    def test_gauge_split_counts_match_plain_counts(self):
        from edge_lab.stage_stats import finish, finish_gauge, ticker_stats
        from edge_lab.stages import TickerData
        from edge_lab.live import all_signals
        b = bars('AVGO')
        data = TickerData('AVGO', b, {})
        total = ticker_stats(data, all_signals(data), gauge='events')
        plain, split = finish(total), finish_gauge(total)
        for strategy, stages in split.items():
            for stage, horizons in stages.items():
                for h, cells in horizons.items():
                    n = plain[strategy][stage][h]['n']
                    for prefix in ('x:', 'c:', 'r:'):
                        self.assertEqual(sum(c['n'] for k, c in cells.items() if k.startswith(prefix)), n)

    def test_view_carries_current_gauge(self):
        view = stage_view(bars('AVGO'), with_stats=True)
        g = view['stats']['gauge']
        self.assertEqual(len(g['keys']), 3)
        self.assertTrue(g['keys'][0].startswith('x:') and len(g['keys'][0]) == 11)


class PlanTradeTests(unittest.TestCase):
    def rows(self, spec):
        return [dict(date=str(i), open=o, high=h, low=l, close=c, volume=1) for i, (o, h, l, c) in enumerate(spec)]

    def test_target_first(self):
        from edge_lab.stage_stats import plan_trade
        rows = self.rows([(10, 10, 10, 10), (10, 13, 9.5, 12)] + [(12, 12, 12, 12)] * 21)
        ret, gain, draw, how = plan_trade(rows, 1, 10.0, 9.0, 12.0, cost_bps=0)
        self.assertEqual(how, 'target')
        self.assertAlmostEqual(ret, 0.2)

    def test_stop_wins_same_bar_and_gap(self):
        from edge_lab.stage_stats import plan_trade
        rows = self.rows([(10, 10, 10, 10), (10, 13, 8, 12)] + [(12, 12, 12, 12)] * 21)
        self.assertEqual(plan_trade(rows, 1, 10.0, 9.0, 12.0, cost_bps=0)[3], 'stop')
        rows = self.rows([(10, 10, 10, 10), (10, 10.5, 9.5, 10), (8, 8.5, 7.5, 8)] + [(8, 8, 8, 8)] * 20)
        ret, _, _, how = plan_trade(rows, 1, 10.0, 9.0, 12.0, cost_bps=0)
        self.assertEqual(how, 'stop')
        self.assertAlmostEqual(ret, -0.2)  # gap below the stop fills at the open

    def test_time_exit_and_invalid(self):
        from edge_lab.stage_stats import plan_trade
        rows = self.rows([(10, 10.5, 9.5, 10)] * 22)
        self.assertEqual(plan_trade(rows, 1, 10.0, 9.0, 12.0)[3], 'time')
        self.assertIsNone(plan_trade(rows, 1, 10.0, 10.5, 12.0))  # entry below stop
        self.assertIsNone(plan_trade(rows, 5, 10.0, 9.0, 12.0))   # window not finished

    def test_plan_cells_and_cases(self):
        view = stage_view(bars('AVGO'), with_stats=True)
        stats = view['stats']['stats']
        for strategy, stages in stats.items():
            for k in ('2', '3', '4'):
                cell = stages.get(k, {}).get('plan')
                if cell and cell['n']:
                    self.assertLessEqual(cell['hit_t1'] + cell['hit_stop'], 1.0 + 1e-9)
                    self.assertLessEqual(cell['n'], stages[k]['20']['n'])
        cases = view['stats']['cases']
        self.assertTrue(cases)
        self.assertEqual([c['session'] for c in cases], sorted((c['session'] for c in cases), reverse=True))
        for c in cases:
            self.assertLess(c['path']['signal'], len(c['path']['close']))


class StopStudyTradeTests(unittest.TestCase):
    def _bars(self, rows):
        return [dict(open=o, high=h, low=l, close=c) for o, h, l, c in rows]

    def test_close_basis_ignores_intraday_wick(self):
        from edge_lab.stop_study import trade
        bars = self._bars([(100, 101, 99, 100), (100, 101, 94, 99), (99, 111, 98, 110)] + [(110, 111, 109, 110)] * 20)
        self.assertEqual(trade(bars, 0, 100, 95, 110, 'low', cost_bps=0)[1], 'stop')
        ret, how = trade(bars, 0, 100, 95, 110, 'close', cost_bps=0)
        self.assertEqual(how, 'target')
        self.assertAlmostEqual(ret, 0.1)

    def test_close_basis_exits_at_close_below_stop(self):
        from edge_lab.stop_study import trade
        bars = self._bars([(100, 101, 99, 100), (100, 101, 92, 93)] + [(93, 94, 92, 93)] * 20)
        ret, how = trade(bars, 0, 100, 95, 110, 'close', cost_bps=0)
        self.assertEqual(how, 'stop')
        self.assertAlmostEqual(ret, -0.07)

    def test_no_stop_no_target_holds_to_time(self):
        from edge_lab.stop_study import trade
        bars = self._bars([(100, 101, 99, 100)] * 21 + [(100, 101, 80, 90)] * 2)
        ret, how = trade(bars, 0, 100, None, None, days=20, cost_bps=0)
        self.assertEqual(how, 'time')
        self.assertAlmostEqual(ret, 0.0)


class StageV3Tests(unittest.TestCase):
    def test_episodes_follow_the_v3_plan(self):
        from edge_lab.live import all_signals
        from edge_lab.stages import TickerData, run_episode
        data = TickerData('AMZN', bars('AMZN'), {})
        allowed = {'incomplete', 'expired', 'reaction_fail', 'missed', 'entered', 'open_at_end'}
        entered = 0
        for sig in all_signals(data, 200):
            ep = run_episode(data, sig)
            self.assertIn(ep.outcome, allowed)
            if ep.outcome == 'entered':
                entered += 1
                self.assertIn(ep.exit_reason, ('t1', 'stop', 'time'))
                self.assertLessEqual(ep.hold, 61)
                self.assertLess(ep.stop, ep.entry)
                self.assertLessEqual(ep.entry, ep.max_entry + 1e-9)
                self.assertEqual(ep.entry_index, ep.reaction + 1)
        self.assertGreater(entered, 0)


class EpisodeAndReferenceTests(unittest.TestCase):
    def test_repeated_candidates_count_once(self):
        from edge_lab.stage_stats import episodes
        sigs = [dict(strategy='Discount 50', index=i) for i in (100, 101, 105, 114, 130)] + [dict(strategy='Swing AVWAP', index=101)]
        kept = [(s['strategy'], s['index']) for s in episodes(sigs)]
        self.assertEqual(kept, [('Discount 50', 100), ('Swing AVWAP', 101), ('Discount 50', 130)])

    def test_reference_plan_when_stage2_fails(self):
        b = bars('AVGO')
        view = stage_view(b)
        refs = [r for r in view['items'] if r.get('reference_plan')]
        for r in refs:
            self.assertLess(r['stop'], r['zone_low'])
            self.assertLess(r['zone_high'], b[-1]['close'])
            self.assertGreater(r['t1'], b[-1]['close'])
            self.assertEqual([x['kind'] for x in r['clusters']['bands']][:2], ['support', 'target'])


class ReferenceChartTests(unittest.TestCase):
    def test_reference_plan_draws_the_dip_to_stage_2(self):
        from edge_lab.live import _chart
        row = dict(stop=76.4, t1=79.0, max_entry=77.44, outcome='watching', reference_plan=True, zone_low=77.2, zone_high=78.1,
                   clusters=dict(bands=[dict(low=77.2, high=78.1, kind='support')]))
        chart = _chart({}, row, True)
        self.assertEqual(chart['scenario']['kind'], 'pullback')
        self.assertEqual(chart['scenario']['pivot'], 77.44)
        self.assertIn('$77.44', chart['scenario']['success'])
        self.assertEqual(len(chart['bands']), 1)
        self.assertEqual(chart['levels'][0]['label'], '참고 손절')
        planned = _chart({}, dict(row, reference_plan=False), True)
        self.assertEqual(planned['scenario']['kind'], 'reaction')


class HalfExitTests(unittest.TestCase):
    """Exit H (2026-12-11): half at T1, half at T2, stop moves to the entry after T1."""

    def bars(self, rows):
        return [dict(date=f'2026-01-{i + 1:02d}', open=o, high=h, low=l, close=c, volume=1)
                for i, (o, h, l, c) in enumerate(rows)]

    def plan(self):
        return dict(stop=90.0, t1=110.0, t2=120.0, t1_zone=dict(bottom=110, top=111), atr=2.0)

    def test_both_targets(self):
        from edge_lab import plans
        b = self.bars([(100, 101, 99, 100), (100, 111, 100, 110), (110, 121, 109, 120)] + [(120, 121, 119, 120)] * 3)
        r = plans.simulate(b, 0, 100.0, self.plan(), 'H', max_hold=4)
        self.assertEqual(r['how'], 'target/target2')
        self.assertAlmostEqual(r['ret'], (0.5 * 110 + 0.5 * 120) * (1 - plans.COST) / (100 * (1 + plans.COST)) - 1)

    def test_stop_moves_to_entry_after_t1(self):
        from edge_lab import plans
        b = self.bars([(100, 101, 99, 100), (100, 111, 100, 105), (104, 104, 98, 99), (98, 99, 97, 98)] + [(98, 99, 97, 98)] * 2)
        r = plans.simulate(b, 0, 100.0, self.plan(), 'H', max_hold=4)
        self.assertEqual(r['how'], 'target/raised_stop')
        self.assertAlmostEqual(r['ret'], (0.5 * 110 + 0.5 * 98) * (1 - plans.COST) / (100 * (1 + plans.COST)) - 1)
