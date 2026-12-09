import unittest
from types import SimpleNamespace as B
from decision_support.performance import collect

class StagePerformanceTests(unittest.TestCase):
    def test_exact_stage_first_occurrence_and_next_open(self):
        bars=[B(date=f'2026-01-{i+1:02}',open=100+i,close=102+i,high=104+i,low=98+i) for i in range(25)]
        def row(i,stage=3,event='original'):
            return dict(session=bars[i].date,config_hash='config',strategy_documents=[dict(stage=dict(episode='e',stage=stage,original_event_id=event,lifecycle='Active',strategy_id='swing'))])
        records=collect('A',[row(0),row(1),row(2,4)],bars)
        self.assertEqual(len(records),8)
        self.assertEqual({r['stage'] for r in records},{3,4})
        r=next(r for r in records if r['stage']==3 and r['days']==2)
        self.assertEqual(r['entryDate'],bars[1].date)
        self.assertEqual(r['exitDate'],bars[3].date)
        self.assertAlmostEqual(r['returnValue'],bars[3].close*.999/(bars[1].open*1.001)-1)
        self.assertEqual(collect('A',[row(0,event=None)],bars),[])
    def test_incomplete_is_not_zero_return(self):
        bars=[B(date='2026-01-01',open=100,close=100,high=101,low=99)]
        row=dict(session=bars[0].date,config_hash='c',strategy_documents=[dict(stage=dict(episode='e',stage=1,original_event_id='x',lifecycle='Touched',strategy_id='laser'))])
        records=collect('A',[row],bars)
        self.assertTrue(all(r['status']=='pending' and r['returnValue'] is None for r in records))
if __name__=='__main__':unittest.main()

class RulesetTests(unittest.TestCase):
    def test_code_and_settings_changes_invalidate_report(self):
        from unittest.mock import patch
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from decision_support.ruleset import manifest
        from decision_support.core import Config
        with TemporaryDirectory() as temp:
            path=Path(temp)/'rules.py';path.write_text('stage = 2\n')
            with patch('decision_support.ruleset.import_module',return_value=B(__file__=str(path))):
                first=manifest(Config(enabled=True))
                self.assertEqual(first,manifest(Config(enabled=True)))
                path.write_text('stage = 3\n')
                self.assertNotEqual(first['id'],manifest(Config(enabled=True))['id'])
                self.assertNotEqual(manifest(Config(enabled=True))['id'],manifest(Config(enabled=True,watch_sessions=11))['id'])
