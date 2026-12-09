from copy import deepcopy
import unittest
from engine import Bar
from history_reconcile import sessions_between
from laser_signals import decide,evaluate,messages,market_context


class LaserTests(unittest.TestCase):
    def test_duplicate_releases_lock_before_next_shared_database_setting_check(self):
        from notify_signals import deliver
        import sqlite3
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'delivery.sqlite3';sent=[]
            def allowed():
                with sqlite3.connect(path,timeout=.1) as db:
                    db.execute('CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT)')
                    db.execute("INSERT OR IGNORE INTO settings VALUES ('notifications_enabled','true')")
                return True
            deliver([('old','old')],path,sent.append,allowed=allowed)
            deliver([('old','old'),('new','new')],path,sent.append,allowed=allowed)
            self.assertEqual(sent,['old','new'])

    def values(self):
        return dict(close=110,ema50=100,rsi=31,k=21,d=22,macd=1,macd_signal=0)

    def test_all_states_and_new_event_required_with_strict_boundaries(self):
        v=self.values()
        self.assertEqual(decide(v,['RSI_RECOVER30'])['status'],'BUY_CANDIDATE')
        self.assertEqual(decide(v,[])['status'],'SUSPICION_STARTED')
        for key,level in [('close',100),('rsi',30),('k',20),('d',20),('macd',0)]:
            with self.subTest(key=key):
                self.assertEqual(decide(dict(v,**{key:level}),['RSI_RECOVER30'])['status'],'NOT_READY')
        for bad in (None,float('nan'),float('inf'),True):
            self.assertEqual(decide(dict(v,rsi=bad),['RSI_RECOVER30'])['status'],'DATA_BLOCKED')

    def bars(self):
        dates=sessions_between('2025-01-02','2026-01-30')[:202]
        return [Bar(d,100,101,99,100,1000) for d in dates[:200]]+[
            Bar(dates[200],100,111,99,110,1000),Bar(dates[201],110,116,109,115,1000)]

    def test_actual_series_cross_day_only_and_no_future_dependency(self):
        bars=self.bars();before=deepcopy(bars)
        first=evaluate(bars[:-1]);second=evaluate(bars)
        self.assertEqual(first['status'],'BUY_CANDIDATE')
        self.assertIn('MACD_CROSS_UP',first['events'])
        self.assertEqual(second['status'],'SUSPICION_STARTED')
        self.assertEqual(evaluate(bars[:-1]),first)
        self.assertEqual(bars,before)
        self.assertAlmostEqual(first['values']['ema50'],100+20/51)

    def test_missing_sessions_never_bridged(self):
        bars=self.bars();del bars[100]
        self.assertEqual(evaluate(bars)['status'],'DATA_BLOCKED')
        self.assertEqual(evaluate([])['status'],'DATA_BLOCKED')

    def report(self):
        return dict(results=[dict(ticker='TEST',date='2026-10-23',
                    laser=dict(decide(self.values(),['MACD_CROSS_UP']),session='2026-10-23'))])

    def test_market_unknown_annotation_and_known_conflict_block(self):
        config=dict(enabled=True,effective_after_session='2026-10-22')
        report=self.report();items=messages(report,'2026-10-23',config)
        self.assertEqual(items[0][0],'TEST|2026-10-23|LASER_BUY_CANDIDATE')
        self.assertIn('시장 확인 불완전',items[0][1]);self.assertIn('Laser',items[0][1])
        self.assertIn('MACD가 신호선을 상향 돌파',items[0][1])
        report['market']=dict(market_v2=dict(session='2026-10-23',components={
            'SPX':dict(status='valid',state='DOWN')}))
        self.assertIn('시장 상승 조건 미충족',messages(report,'2026-10-23',config)[0][1])
        report['market']['market_v2']['session']='2026-10-22'
        self.assertFalse(market_context(report['market'],'2026-10-23')[0])

    def test_disable_activation_session_and_stale_rows(self):
        report=self.report();config=dict(enabled=True,effective_after_session='2026-10-23')
        self.assertEqual(messages(report,'2026-10-23',config),[])

    def test_suspicion_from_agreement_without_recovery_and_market_does_not_filter(self):
        config=dict(enabled=True,effective_after_session='2026-10-22')
        report=self.report();row=report['results'][0]
        row['laser']=dict(decide(self.values(),[]),session='2026-10-23')
        report['market']=dict(market_v2=dict(session='2026-10-23',components={
            'SPX':dict(status='valid',state='DOWN')}))
        items=messages(report,'2026-10-23',config)
        self.assertEqual(items[0][0],'TEST|2026-10-23|LASER_SUSPICION_STARTED')
        self.assertIn('네 지표가 동의',items[0][1]);self.assertIn('시장 상승 조건 미충족',items[0][1])
        config.update(enabled=False,effective_after_session='2026-10-22')
        self.assertEqual(messages(report,'2026-10-23',config),[])
        config['enabled']=True;report['results'][0]['behind_peer_latest']=True
        self.assertEqual(messages(report,'2026-10-23',config),[])

    def test_independent_delivery_key_preserves_existing_primary_message(self):
        from notify_signals import messages as primary_messages,deliver
        from pathlib import Path
        from tempfile import TemporaryDirectory
        report=self.report();report['results'][0].update(event='NONE',behind_peer_latest=False)
        from unittest.mock import patch
        with patch('market_calendar.completed',return_value=True):
            self.assertEqual(primary_messages(report,'2026-10-23',calendar_checked=True),[])
        items=messages(report,'2026-10-23',dict(enabled=True,effective_after_session='2026-10-22'))
        with TemporaryDirectory() as tmp:
            sent=[];deliver(items,Path(tmp)/'test.sqlite3',sent.append)
            deliver(items,Path(tmp)/'test.sqlite3',sent.append)
            self.assertEqual(len(sent),1)

    def test_worker_no_longer_sends_laser_even_if_config_enabled(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        import auto_notify as a
        report=self.report();report.update(errors={},chart_cache_required=True)
        report['results'][0].update(event='NONE',behind_peer_latest=False)
        with TemporaryDirectory() as tmp:
            root=Path(tmp);data=root/'notifications';data.mkdir()
            config=root/'auto_config.json';config.write_text(json.dumps(dict(enabled=True,activated_utc='2026-01-01T00:00:00+00:00')))
            (root/'discount_config.json').write_text(json.dumps(dict(version='test',delivery_enabled=False)))
            (root/'laser_config.json').write_text(json.dumps(dict(version='laser-daily-candidate-v1',enabled=True,effective_after_session='2026-10-22')))
            with patch.object(a,'ROOT',root),patch.object(a,'DATA',data),patch.object(a,'CONFIG',config),patch.object(a,'due_session',return_value='2026-10-23'),patch.object(a,'load_watchlist',return_value={'tickers':['TEST']}),patch.object(a,'run',return_value=report) as scan,patch.object(a,'credentials',return_value={'token':'fake','chat_id':1}),patch.object(a,'messages',return_value=[]),patch.object(a,'api') as send,patch('scan_watchlist.verify_chart_cache',return_value=True) as gate:
                a.work();a.work()
                # Laser was removed (2026-12-09): only the daily summary goes out, once.
                self.assertEqual(scan.call_count,1);self.assertEqual(send.call_count,1)
                gate.assert_called_once()
                texts=[call.kwargs['text'] for call in send.call_args_list]
                self.assertNotIn('Laser',texts[0])
                state=json.loads((data/'auto_state.json').read_text())
                self.assertNotIn('laser',state['completed_rules'])
