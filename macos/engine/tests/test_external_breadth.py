import unittest,json,tempfile
from pathlib import Path
from unittest.mock import patch
from external_breadth import collect
class ExternalBreadthTests(unittest.TestCase):
    def test_failure_cached_and_date_isolated(self):
        with tempfile.TemporaryDirectory() as folder, patch('market_context.download',side_effect=OSError('offline')) as download:
            self.assertEqual(collect('2026-10-22',folder)['status'],'unavailable')
            collect('2026-10-22',folder)
            self.assertEqual(download.call_count,1)
            collect('2026-10-23',folder)
            self.assertEqual(download.call_count,2)
    def test_real_fixture_success_cache(self):
        fixture=Path(__file__).resolve().parents[2]/'mac_app/build/news-parser-research/tradingtools.html'
        if not fixture.exists():self.skipTest('local research fixture unavailable')
        with tempfile.TemporaryDirectory() as folder, patch('market_context.download',return_value=fixture.read_text()) as download:
            first=collect('2026-10-22',folder)
            self.assertEqual(first['status'],'reference_only')
            self.assertFalse(first['is_official_nyse'])
            self.assertEqual(collect('2026-10-22',folder),first)
            self.assertEqual(download.call_count,1)
