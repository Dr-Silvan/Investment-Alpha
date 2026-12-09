import unittest
from datetime import datetime, timezone
from market_calendar import calendar, completed, due_session, next_due

D=lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)

class CalendarTests(unittest.TestCase):
    def test_holiday_and_early_closes_official_2026(self):
        c=calendar(D('2026-10-20T00:00'))
        for day in ['2026-01-01','2026-01-19','2026-02-16','2026-04-03','2026-05-25','2026-06-19','2026-07-03','2026-09-07','2026-11-26','2026-12-25']:
            self.assertFalse(c.is_session(day),day)
        self.assertEqual(c.session_close('2026-11-27').hour,18)
        self.assertEqual(c.session_close('2026-12-24').hour,18)
        self.assertEqual(c.session_close('2026-07-02').hour,20)
    def test_dst_and_buffer(self):
        self.assertFalse(completed('2026-10-20',D('2026-10-20T20:19')))
        self.assertTrue(completed('2026-10-20',D('2026-10-20T20:20')))
        self.assertFalse(completed('2026-11-02',D('2026-11-02T21:19')))
        self.assertTrue(completed('2026-11-02',D('2026-11-02T21:20')))
        self.assertFalse(completed('2026-11-26',D('2026-11-27T22:00')))
    def test_activation_and_sleep(self):
        self.assertIsNone(due_session(D('2026-10-20T20:19'),D('2026-10-20T08:00')))
        self.assertEqual(due_session(D('2026-10-20T20:20'),D('2026-10-20T08:00')),'2026-10-20')
        self.assertEqual(due_session(D('2026-10-21T08:00'),D('2026-10-20T08:00')),'2026-10-20')
        self.assertIsNone(due_session(D('2026-10-21T14:00'),D('2026-10-20T08:00')))
        self.assertIsNone(due_session(D('2026-10-20T22:00'),D('2026-10-20T21:00')))
    def test_weekend_next(self):
        self.assertEqual(next_due(D('2026-11-27T18:21')),D('2026-11-30T21:20'))
