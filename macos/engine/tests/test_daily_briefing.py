import unittest,tempfile,json
from pathlib import Path
from datetime import datetime,timezone
from unittest.mock import patch
import daily_briefing as b
NOW=datetime(2026,10,22,23,tzinfo=timezone.utc)
NEWS=[dict(id='N1',title='Headline',excerpt='Public text',url='https://example.com/1',provider='test'),dict(id='N2',title='Next',excerpt='Public text',url='https://example.com/2',provider='test')]
PAYLOAD=dict(news=NEWS,events=[],sourceStatus=['test'],calendarCoverage='test')
RETIRED=unittest.skip('시장 편지 자동 생성은 사용자 요청으로 종료됨 (daily_briefing.work가 항상 비활성 응답을 반환). 기능을 되살리면 이 표시를 지우세요.')
LETTER=dict(headline='오늘',summary='확인된 뉴스',items=[dict(title='이슈',body='내용',sourceIds=['N1'])])
class BriefingTests(unittest.TestCase):
    def root(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);r=Path(t.name)
        b.write(r/'data/briefing/settings.json',dict(b.DEFAULT,enabled=True,activatedAt='2026-10-22T21:00:00+00:00'))
        return r
    def test_local_key_permissions_and_no_keychain(self):
        import os
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'key'
            with patch.object(b,'key_path',return_value=path),patch.object(b.subprocess,'run') as run:
                self.assertEqual(b.key(),'')
                path.write_text('sk-'+('x'*30));path.chmod(0o600)
                self.assertEqual(b.key(),'sk-'+('x'*30))
                path.chmod(0o644)
                self.assertEqual(b.key(),'')
                path.unlink()
                other=Path(folder)/'other';other.write_text('sk-'+('x'*30));other.chmod(0o600)
                path.symlink_to(other)
                self.assertEqual(b.key(),'')
                run.assert_not_called()

    @RETIRED
    def test_manual_generates_when_auto_off_and_reuses_without_send(self):
        r=self.root();b.configure('enabled','off',r)
        with patch.object(b,'key',return_value='dummy'),patch.object(b,'collect_sources',return_value=PAYLOAD.copy()),patch('control_store.active_tickers',return_value=[]),patch.object(b,'generate',return_value=(LETTER,dict(input_tokens=100,output_tokens=100))) as generate,patch.object(b,'send_letter') as send:
            b.work(r,NOW,manual=True)
            b.work(r,NOW,manual=True)
            self.assertEqual(generate.call_count,1)
            send.assert_not_called()
            self.assertEqual(b.view(r)['session'],'2026-10-22')
            self.assertIn('추가 API 비용',b.view(r)['status'])

    def test_generation_lock_blocks_duplicate(self):
        import fcntl
        r=self.root()
        with (r/'data/briefing/generation.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(b,'key') as key:
                self.assertFalse(b.work(r,NOW,manual=True)['ok'])
                key.assert_not_called()

    def test_feed_dates_and_https(self):
        xml='<rss><channel>'+''.join(f'<item><title>T{i}</title><link>{url}</link><pubDate>{day}</pubDate><description>text</description></item>' for i,(url,day) in enumerate([('https://x.com','Thu, 22 Oct 2026 21:00:00 GMT'),('https://x.com','Fri, 23 Oct 2026 21:00:00 GMT'),('http://x.com','Thu, 22 Oct 2026 21:00:00 GMT'),('https://x.com','Mon, 19 Oct 2026 21:00:00 GMT')]))+'</channel></rss>'
        self.assertEqual(len(b.parse_feed(xml,'test',NOW)),1)
    def test_calendar_timezone(self):
        events=b.parse_calendar('BEGIN:VEVENT\nDTSTART;TZID=America/New_York:20261023T083000\nSUMMARY:Employment\nEND:VEVENT',NOW)
        self.assertEqual(events[0]['koreaTime'],'10-23 21:30')
    def test_bad_citation_rejected(self):
        with self.assertRaises(ValueError):b.validate_letter(dict(LETTER,items=[dict(title='x',body='y',sourceIds=['FAKE'])]),NEWS)
    def test_disabled_no_key_or_network(self):
        r=self.root();b.configure('enabled','off',r)
        with patch.object(b,'key') as key,patch.object(b,'collect_sources') as fetch:
            b.work(r,NOW);key.assert_not_called();fetch.assert_not_called()
    @RETIRED
    def test_once_daily_with_saved_letter(self):
        r=self.root()
        with patch.object(b,'key',return_value='dummy'),patch.object(b,'collect_sources',return_value=PAYLOAD.copy()) as fetch,patch('control_store.active_tickers',return_value=[]),patch.object(b,'generate',return_value=(LETTER,dict(input_tokens=100,output_tokens=100))) as generate,patch.object(b,'send_letter') as send:
            b.work(r,NOW);b.work(r,NOW)
            self.assertEqual(fetch.call_count,1);self.assertEqual(generate.call_count,1)
            self.assertEqual(b.view(r)['headline'],'오늘')
    @RETIRED
    def test_failure_never_retries_paid_request(self):
        r=self.root()
        with patch.object(b,'key',return_value='dummy'),patch.object(b,'collect_sources',return_value=PAYLOAD.copy()),patch('control_store.active_tickers',return_value=[]),patch.object(b,'generate',side_effect=TimeoutError()) as generate:
            b.work(r,NOW);b.work(r,NOW);self.assertEqual(generate.call_count,1)
            self.assertIn('실패',b.view(r)['status'])
    @RETIRED
    def test_budget_stops_before_fetch(self):
        r=self.root();b.write(r/'data/briefing/attempts/old.json',dict(month='2026-10',reserved=5))
        with patch.object(b,'key',return_value='dummy'),patch.object(b,'collect_sources') as fetch:
            b.work(r,NOW);fetch.assert_not_called();self.assertIn('예산',b.view(r)['status'])
    def test_before_two_hours_waits(self):
        r=self.root()
        with patch.object(b,'key') as key:b.work(r,datetime(2026,10,22,21,tzinfo=timezone.utc));key.assert_not_called()
    def test_missing_key_does_not_consume_day(self):
        r=self.root()
        with patch.object(b,'key',return_value=''):b.work(r,NOW)
        self.assertFalse((r/'data/briefing/attempts/2026-10-22.json').exists())

    @RETIRED
    def test_worker_runs_briefing_after_scan_already_complete(self):
        import auto_notify as worker
        r=self.root();b.write(r/'auto_config.json',dict(enabled=True))
        with patch.object(worker,'ROOT',r),patch.object(worker,'DATA',r/'notifications'),patch.object(worker,'CONFIG',r/'auto_config.json'),patch.object(worker,'work',return_value=None),patch.object(b,'work') as brief:
            worker.main();brief.assert_called_once_with(r)
    def test_global_and_local_switches_block_telegram(self):
        r=self.root()
        with patch('control_store.notifications_enabled',return_value=False),patch('notify_signals.credentials') as credentials:
            b.send_letter(r,dict(session='2026-10-22'));credentials.assert_not_called()
        b.configure('telegram','off',r)
        with patch('notify_signals.credentials') as credentials:
            b.send_letter(r,dict(session='2026-10-22'));credentials.assert_not_called()
    def test_duplicate_telegram_is_not_sent_twice(self):
        r=self.root();letter=dict(LETTER,session='2026-10-22',events=[])
        with patch('control_store.notifications_enabled',return_value=True),patch('notify_signals.credentials',return_value=dict(token='dummy',chat_id='test')),patch('setup_telegram.api',return_value=dict(message_id=1)) as send:
            b.send_letter(r,letter);b.send_letter(r,letter);self.assertEqual(send.call_count,1)
    def test_api_request_has_no_search_and_validates_sources(self):
        import io
        response=dict(status='completed',output=[dict(content=[dict(type='output_text',text=json.dumps(LETTER))])],usage=dict(input_tokens=100,output_tokens=20))
        with patch('urllib.request.urlopen',return_value=io.BytesIO(json.dumps(response).encode())) as call:
            result,usage=b.generate(PAYLOAD,'dummy')
            request=call.call_args.args[0];body=json.loads(request.data)
            self.assertFalse(body['store']);self.assertNotIn('tools',body)
            self.assertEqual(body['max_output_tokens'],3500);self.assertEqual(result,LETTER)
    def test_bea_calendar(self):
        raw='<table><th>Year 2026</th><tr><td>October 29 <small>8:30 AM</small></td><td>N</td><td>GDP</td></tr></table>'
        self.assertEqual(b.parse_bea(raw,NOW)[0]['koreaTime'],'10-29 21:30')
