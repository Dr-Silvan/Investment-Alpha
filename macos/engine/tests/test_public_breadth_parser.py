import unittest
from research.public_breadth_parser import parse

HTML='''TradeStation daily prices and dated security classifications
As of market close on October 22, 2026, 2,386 US stocks advanced and 2,068 declined (52% advancers) — net advances of +318.
The 63-session advance share is 47.4% across 4,559 eligible common stocks.
Advancing 2,386 Declining 2,068 Unchanged 105 A-D Line 11,575'''


class PublicBreadthParserTests(unittest.TestCase):
    def parse(self,html=HTML,session='2026-10-22',captured_at='2026-10-23T06:00:00+00:00'):
        return parse(html,session,captured_at=captured_at)

    def test_numbers_and_explicit_non_nyse_provenance(self):
        result=self.parse();self.assertEqual(result['net_advances'],318)
        self.assertEqual(result['advancing']+result['declining']+result['unchanged'],4559)
        self.assertFalse(result['is_official_nyse']);self.assertFalse(result['operating_connected'])

    def test_stale_missing_conflicting_and_future_publication_are_rejected(self):
        for html,session,captured in [
            (HTML,'2026-10-23','2026-10-23T06:00:00+00:00'),
            (HTML.replace('2,386','2,380'),'2026-10-22','2026-10-23T06:00:00+00:00'),
            (HTML.replace('TradeStation','Unknown'),'2026-10-22','2026-10-23T06:00:00+00:00'),
            (HTML,'2026-10-22','2026-10-22T18:00:00+00:00'),
            (HTML+' Advancing 2,387 Declining 2,068 Unchanged 105 A-D Line 11,575','2026-10-22','2026-10-23T06:00:00+00:00')]:
            with self.assertRaises(ValueError):self.parse(html,session,captured)
