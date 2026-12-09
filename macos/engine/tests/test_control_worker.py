import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import auto_notify as a

class IndependentWorkerTests(unittest.TestCase):
    def test_notifications_off_still_scans_and_records_without_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);data=root/'notifications';data.mkdir()
            config=root/'config.json';config.write_text(json.dumps({'enabled':True,'control_store_enabled':True,'activated_utc':'2026-01-01T00:00:00+00:00'}))
            (root/'discount_config.json').write_text('{"delivery_enabled":true,"version":"test"}')
            report={'errors':{},'results':[{'ticker':'A','date':'2026-01-02'}]}
            with patch.object(a,'ROOT',root),patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2026-01-02'),patch.object(a.control_store,'notifications_enabled',return_value=False),patch.object(a.control_store,'active_tickers',return_value=['A']),patch.object(a.control_store,'record_signals') as records,patch.object(a.control_store,'record_run') as runs,patch.object(a,'run',return_value=report) as scan,patch.object(a,'messages',return_value=[('A|2026-01-02|BUY_CANDIDATE','signal')]),patch.object(a,'credentials') as credentials,patch.object(a,'api') as send:
                a.work()
                scan.assert_called_once();records.assert_called_once();runs.assert_called_once();credentials.assert_not_called();send.assert_not_called()
                state=json.loads((data/'auto_state.json').read_text());self.assertFalse(state['notifications_sent'])
    def test_rule_tightening_skips_completed_legacy_but_scans_next_session(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);data=root/'notifications';data.mkdir()
            config=root/'config.json';config.write_text(json.dumps({'enabled':True,'activated_utc':'2026-01-01T00:00:00+00:00'}))
            (root/'discount_config.json').write_text(json.dumps({'delivery_enabled':True,'version':'v4','previous_version':'v3','effective_after_session':'2026-10-21'}))
            (data/'auto_state.json').write_text(json.dumps({'completed_session':'2026-10-21','completed_rules':'AVWAP+v3','notifications_sent':True}))
            with patch.object(a,'ROOT',root),patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2026-10-21'),patch.object(a,'credentials') as creds,patch.object(a,'run') as scan:
                a.work();scan.assert_not_called();creds.assert_not_called()
            with patch.object(a,'ROOT',root),patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2026-10-22'),patch.object(a,'load_watchlist',return_value={'tickers':['A']}),patch.object(a,'run',side_effect=RuntimeError('scan requested')) as scan:
                with self.assertRaisesRegex(RuntimeError,'scan requested'):a.work()
                scan.assert_called_once()
