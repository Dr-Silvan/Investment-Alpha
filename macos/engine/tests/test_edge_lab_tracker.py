import json
import shutil
import tempfile
import unittest
from pathlib import Path

from edge_lab.tracker import diff, message, run

FIXTURE = Path(__file__).parent / 'fixtures/primary_baseline_v1/history'


def item(ticker='AAA', strategy='Discount 50', signal='2026-01-02', stage=2, live=True, outcome='watching', **kw):
    return dict(dict(ticker=ticker, strategy=strategy, signal_session=signal, stage=stage, outcome=outcome, live=live,
                     status='s', stop=1.0, t1=2.0, trigger=None, entry=None, ret=None), **kw)


class DiffTests(unittest.TestCase):
    def state(self, *items):
        return dict(tracked={f"{i['ticker']}|{i['strategy']}|{i['signal_session']}": i for i in items})

    def test_new_up_and_ended(self):
        prev = self.state(item(stage=2), item(ticker='BBB', stage=3))
        now = [item(stage=3), item(ticker='BBB', stage=3, live=False, outcome='expired'), item(ticker='CCC')]
        kinds = {(c['ticker'], c['kind']) for c in diff(prev, now, 'd')}
        self.assertEqual(kinds, {('AAA', 'up'), ('BBB', 'ended'), ('CCC', 'new')})

    def test_renewed_signal_is_not_ended_and_new(self):
        prev = self.state(item(signal='2026-01-02', stage=2))
        now = [item(signal='2026-01-05', stage=2)]
        self.assertEqual(diff(prev, now, 'd'), [])

    def test_no_message_without_changes(self):
        self.assertIsNone(message('d', [], {}))


class RunTests(unittest.TestCase):
    def test_run_writes_state_once_per_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            hist = Path(tmp) / 'data/watchlist/history'
            hist.mkdir(parents=True)
            for t in ('AMZN', 'IBM'):
                shutil.copy(FIXTURE / f'{t}.json', hist)
            session = json.loads((hist / 'AMZN.json').read_text())['bars'][-1]['date']
            state, digest = run(tmp, ['AMZN', 'IBM', 'NOPE'], session)
            self.assertEqual(state['session'], session)
            self.assertIn('NOPE', state['errors'])
            self.assertTrue(all(v['live'] for v in state['tracked'].values()))
            again, digest2 = run(tmp, ['AMZN', 'IBM'], session)
            self.assertEqual(digest, digest2)
            json.loads((Path(tmp) / 'data/stage_tracker.json').read_text())


if __name__ == '__main__':
    unittest.main()
