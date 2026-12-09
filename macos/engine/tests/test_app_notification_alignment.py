import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
import control_cli,control_store
from notification_policy import eligible

class AppRecommendationTests(unittest.TestCase):
    def test_snapshot_and_telegram_share_policy_without_deleting_raw_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'종목목록.txt').write_text('AMGN\nAVGO\nTGT\n')
            control_store.sync_watchlist(root)
            items=[('AMGN|2026-10-26|LASER_SUSPICION_STARTED','laser suspicion'),('AVGO|2026-10-26|SUSPICION_STARTED','discount'),('TGT|2026-10-26|LASER_BUY_CANDIDATE','laser buy')]
            control_store.record_signals({'results':[{'ticker':t} for t in ['AMGN','AVGO','TGT']]},items,root=root)
            report={'results':[{'ticker':'AMGN','date':'2026-10-26','laser':{'status':'SUSPICION_STARTED'}},{'ticker':'AVGO','date':'2026-10-26','discount':{'events':[{'kind':'SUSPICION_STARTED','period':50}]}},{'ticker':'TGT','date':'2026-10-26','laser':{'status':'BUY_CANDIDATE'}}]}
            folder=root/'data/watchlist';folder.mkdir(parents=True);(folder/'latest_scan.json').write_text(json.dumps(report))
            (root/'laser_config.json').write_text(json.dumps({'enabled':True,'effective_after_session':'2026-10-22'}))
            connection=control_store.connection
            with patch.object(control_cli,'ROOT',root),patch.object(control_store,'sync_watchlist'),patch.object(control_store,'connection',side_effect=lambda *_args,**_kwargs:connection(root)),patch.object(control_store,'notifications_enabled',return_value=True),patch.object(control_cli.subprocess,'run'):
                result=control_cli.snapshot()
            # Laser was removed from the app (2026-12-09): its records stay in the DB but are not shown.
            self.assertEqual({e['id'] for e in result['events']},{k for k,_ in eligible(items) if 'LASER' not in k})
            statuses={r['symbol']:r['status'] for r in result['stocks']}
            self.assertEqual(statuses['AMGN'],'새 신호 없음')
            self.assertEqual(statuses['TGT'],'새 신호 없음')
            with connection(root) as db:self.assertEqual(db.execute('select count(*) from signal_records').fetchone()[0],3)
