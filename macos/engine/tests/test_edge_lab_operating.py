import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from edge_lab import operating
from edge_lab.forward import update
from edge_lab.live import all_signals
from edge_lab.stages import RULES, TickerData, run_episode
from edge_lab.trade_book import COMBOS, build, ticker_trades

HISTORY = Path(__file__).parent / 'fixtures/primary_baseline_v1/history'


def data(ticker='AMZN'):
    return TickerData(ticker, json.loads((HISTORY / f'{ticker}.json').read_text())['bars'], {})


class OperatingTests(unittest.TestCase):
    def test_defaults_match_the_tested_limits(self):
        self.assertEqual(operating.limits(operating.default('Discount 200'))[0], dict(reaction_volume_max=1.5))
        self.assertEqual(operating.limits(operating.default('Swing AVWAP'))[0], dict(atr_pct_min=0.03))
        self.assertEqual(operating.limits(operating.default('Discount 50 터치'))[0], {})

    def test_save_applies_from_that_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'rules.json'
            operating.save('Discount 50', dict(stop=False, entry='bogus'), path=p, today=date(2026, 12, 10))
            before = operating.config_at('Discount 50', '2026-12-09', path=p)
            after = operating.config_at('Discount 50', '2026-12-10', path=p)
            self.assertTrue(before['stop'])
            self.assertFalse(after['stop'])
            self.assertEqual(after['entry'], 'limit1')  # bad value -> default
            self.assertTrue(after['reaction_volume'])   # untouched keys keep the default

    def test_config_changes_the_episode(self):
        d = data()
        sigs = [s for s in all_signals(d) if s['strategy'] == 'Discount 50']
        base = [run_episode(d, s) for s in sigs]
        loose = [run_episode(d, s, dict(RULES, config=dict(operating.BASE, rr2=True))) for s in sigs]
        self.assertTrue(all(e.outcome != 'entered' or e.rr >= 2 for e in loose))
        self.assertLessEqual(sum(e.outcome == 'entered' for e in loose),
                             sum(e.outcome in ('entered', 'reaction_fail') for e in base) + len(sigs))
        off = [run_episode(d, s, dict(RULES, config=dict(operating.BASE, stop=False))) for s in sigs]
        self.assertTrue(all(e.exit_reason != 'stop' for e in off if e.outcome == 'entered'))


class TradeBookTests(unittest.TestCase):
    def test_columns_line_up(self):
        d = data()
        rows, examples = ticker_trades(d, all_signals(d))
        book = build([dict(ticker='AMZN', rows=rows, examples=examples, first=d.dates[0], last=d.dates[-1])], 'test')
        n = len(book['trades']['s'])
        self.assertGreater(n, 0)
        self.assertEqual(len(book['combos']), 72)  # w1/w0/ws x 3 entries x A/B/C/H x stop on/off
        for k in COMBOS:
            self.assertEqual(len(book['results'][k]['r']), n)
            self.assertEqual(len(book['results'][k]['f']), n)
        a, b = book['results']['w1|limit1|A|s1'], book['results']['w1|limit1|A|s0']
        self.assertNotIn('s', b['f'])  # stop off never sells on the stop
        self.assertEqual([c == '-' for c in a['f']], [p is None for p in book['plans']['w1']['rr']])
        json.dumps(book, allow_nan=False)


class ForwardTests(unittest.TestCase):
    def test_records_stage3_and_freezes_closed(self):
        item = dict(ticker='AAA', strategy='Discount 50', signal_session='2026-12-10', stage=3, outcome='watching',
                    config=operating.default('Discount 50'))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'log.json'
            update(tmp, [item, dict(item, ticker='BBB', stage=2)], '2026-12-10', path=p)
            update(tmp, [dict(item, stage=4, outcome='entered', ret=0.03)], '2026-12-20', path=p)
            update(tmp, [dict(item, ret=-0.5, outcome='entered')], '2026-12-21', path=p)
            log = json.loads(p.read_text())
            self.assertEqual(list(log['rows']), ['AAA|Discount 50|2026-12-10'])
            self.assertEqual(log['rows']['AAA|Discount 50|2026-12-10']['ret'], 0.03)
