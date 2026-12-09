import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import auto_notify as a

class WorkerTests(unittest.TestCase):
    def test_success_repeat_and_error_hold(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);data=root/'notifications';data.mkdir()
            config=root/'config.json';config.write_text(json.dumps({'enabled':True,'activated_utc':'2026-01-01T00:00:00+00:00'}))
            report={'errors':{},'results':[{'ticker':'A','date':'2025-01-02'}]}
            with patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2025-01-02'),patch.object(a,'load_watchlist',return_value={'tickers':['A']}),patch.object(a,'run',return_value=report) as scan,patch.object(a,'credentials',return_value={'token':'fake','chat_id':1}),patch.object(a,'messages',return_value=[('A|2025-01-02|BUY','candidate')]),patch.object(a,'api') as send:
                a.work();a.work()
                self.assertEqual(scan.call_count,1)
                self.assertEqual(send.call_count,2)
                self.assertEqual(json.loads((data/'auto_state.json').read_text())['completed_session'],'2025-01-02')
            (data/'auto_state.json').unlink()
            report['errors']={'A':'failed'}
            with patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2025-01-02'),patch.object(a,'load_watchlist',return_value={'tickers':['A']}),patch.object(a,'run',return_value=report),patch.object(a,'credentials',return_value={'token':'fake','chat_id':1}),patch.object(a,'api') as send:
                a.work()
                self.assertNotIn('completed_session',json.loads((data/'auto_state.json').read_text()))
                self.assertEqual(send.call_count,1)
                self.assertIn('일부 종목 검사 보류',send.call_args.kwargs['text'])
    def test_disabled_has_no_scan(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'config.json';p.write_text('{"enabled":false}')
            with patch.object(a,'CONFIG',p),patch.object(a,'run') as scan:
                a.work();scan.assert_not_called()

    def test_tightening_does_not_resend_completed_legacy_session(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);data=root/'notifications';data.mkdir()
            config=root/'auto_config.json';config.write_text(json.dumps({'enabled':True,'activated_utc':'2026-01-01T00:00:00+00:00'}))
            legacy='AVWAP+discount-causal-v4+laser-daily-candidate-v2'
            (root/'discount_config.json').write_text(json.dumps({'delivery_enabled':True,'version':'discount-causal-v5-rsi','previous_completed_rules':legacy,'effective_after_session':'2026-11-06'}))
            (root/'laser_config.json').write_text(json.dumps({'enabled':True,'version':'laser-daily-candidate-v2','effective_after_session':'2026-10-22'}))
            (data/'auto_state.json').write_text(json.dumps({'completed_session':'2026-11-06','completed_rules':legacy,'notifications_sent':True}))
            with patch.object(a,'ROOT',root),patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2026-11-06'),patch.object(a,'run') as scan,patch.object(a,'credentials') as creds:
                a.work();scan.assert_not_called();creds.assert_not_called()
