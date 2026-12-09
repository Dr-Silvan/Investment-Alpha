import unittest,json
from datetime import datetime,timezone
from briefing_calendar import parse_fomc,parse_earnings,collect
NOW=datetime(2026,10,24,0,tzinfo=timezone.utc)
class CalendarTests(unittest.TestCase):
    def test_fomc_year_and_date_only(self):
        html='2025 FOMC Meetings<div class="fomc-meeting__month">October</div><div class="fomc-meeting__date">27-28</div>2026 FOMC Meetings<div class="fomc-meeting__month"><strong>October</strong></div><div class="fomc-meeting__date">27-28*</div>'
        rows=parse_fomc(html,NOW);self.assertEqual(len(rows),1);self.assertEqual(rows[0]['startDate'],'2026-10-27');self.assertEqual(rows[0]['precision'],'date_range')
    def test_earnings_filters_and_never_confirms(self):
        raw=json.dumps({'data':{'asOf':'Tue, Oct 27, 2026','rows':[{'symbol':'NVDA','time':'time-after-hours'},{'symbol':'TGT','time':'time-pre-market'},{'symbol':'OTHER','time':'time-after-hours'}]}})
        rows=parse_earnings(raw,'2026-10-27',['TGT'])
        self.assertEqual(len(rows),2);self.assertTrue(all(r['certainty']=='estimated_unverified' for r in rows))
        self.assertIn('장 종료 후',rows[0]['koreaTime'])
        with self.assertRaises(ValueError):parse_earnings(raw,'2026-10-28',['TGT'])
    def test_failed_source_is_not_empty_success(self):
        def fail(url):raise OSError()
        rows,status=collect(NOW,[],fail);self.assertEqual(rows,[]);self.assertTrue(any('0/7' in s for s in status));self.assertTrue(any('미확인 날짜' in s for s in status))
    def test_null_rows_not_claimed_no_events(self):
        with self.assertRaises(ValueError):parse_earnings(json.dumps({'data':{'asOf':'Tue, Oct 27, 2026','rows':None}}),'2026-10-27',[])
