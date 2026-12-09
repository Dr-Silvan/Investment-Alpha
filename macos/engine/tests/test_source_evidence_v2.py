from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from market_model import build, fingerprint
from market_sources_v2 import session_contract
from source_evidence_v2 import stock_source, evidence, validate_evidence
from evidence_archive_v2 import save, read_live


class SourceEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = '2026-10-21'
        cls.sessions, cls.close = session_contract(cls.session)
        cls.asof = '2026-10-22T02:00:00+00:00'
        cls.computed = '2026-10-22T03:00:00+00:00'
        cls.key = 'ABC|2026-10-21|BUY_CANDIDATE'

    def cached(self):
        return dict(metadata=dict(symbol='ABC', provider='explicit test source', adjustment='unadjusted',
                                 retrieved_utc='2026-10-21T21:00:00+00:00', feed_parity='unverified'),
                    bars=[dict(date=d, open=100+i*.1, high=102+i*.1, low=98+i*.1,
                               close=101+i*.1, volume=1000) for i, d in enumerate(self.sessions[-260:])])

    def source(self, cached=None, asof=None):
        return stock_source(cached or self.cached(), 'ABC', self.session, asof=asof or self.asof,
                            captured_at='2026-10-21T21:00:00+00:00',
                            sessions=self.sessions, closed_at=self.close)

    def analyze(self, source=None, origin='manual_reanalysis', market=None, computed=None):
        return evidence(source or self.source(), self.key, origin=origin,
                        computed_at=computed or self.computed, market=market)

    def test_source_versions_and_times_bound_to_result(self):
        source = self.source(); result = self.analyze(source)
        self.assertEqual(source['status'], 'valid')
        self.assertEqual(result['source']['available_at'], '2026-10-21T21:00:00+00:00')
        self.assertEqual(result['known_at'], result['source']['available_at'])
        self.assertEqual(result['input_revision'], source['input_revision'])
        self.assertNotIn('SOURCE_AVAILABILITY_NOT_VALIDATED', result['quality']['provisional'])
        self.assertIn('PRICE_FEED_PARITY_UNVERIFIED', result['quality']['provisional'])
        self.assertEqual(validate_evidence(result), result)

    def test_later_download_cannot_be_an_old_known_fact(self):
        source = self.source(asof='2026-10-21T20:30:00+00:00')
        result = self.analyze(source)
        self.assertEqual(source['reason_codes'], ['SOURCE_NOT_AVAILABLE_ASOF'])
        self.assertTrue(all(i['state'] is None and not i['events'] for i in result['indicators']))
        self.assertIsNone(result['known_at'])

    def test_preclose_and_naive_metadata_rejected(self):
        self.assertEqual(self.source(asof='2026-10-21T19:00:00+00:00')['reason_codes'], ['SESSION_NOT_CLOSED'])
        data = self.cached(); data['metadata']['retrieved_utc'] = '2026-10-21T21:00:00'
        self.assertEqual(self.source(data)['reason_codes'], ['TIMEZONE_REQUIRED'])
        data['metadata']['retrieved_utc'] = '2026-10-21T19:00:00+00:00'
        self.assertEqual(self.source(data)['reason_codes'], ['FINAL_BAR_RECEIVED_BEFORE_CLOSE'])

    def test_legacy_received_time_does_not_prove_old_version_availability(self):
        source = stock_source(self.cached(), 'ABC', self.session, asof=self.asof,
                              captured_at='2026-10-22T04:00:00+00:00', sessions=self.sessions, closed_at=self.close)
        self.assertEqual(source['reason_codes'], ['SOURCE_NOT_AVAILABLE_ASOF'])
        source = stock_source(self.cached(), 'ABC', self.session, asof=self.asof,
                              captured_at=self.asof, sessions=self.sessions, closed_at=self.close)
        self.assertEqual(self.analyze(source)['known_at'], self.asof)
        self.assertEqual(source['retrieved_at'], '2026-10-21T21:00:00+00:00')

    def test_source_metadata_and_symbol_must_be_explicit(self):
        for field in ('provider', 'adjustment', 'retrieved_utc', 'symbol'):
            data = self.cached(); del data['metadata'][field]
            self.assertEqual(self.source(data)['status'], 'missing')

    def test_stale_stock_never_uses_pcr_reference_exception(self):
        data = self.cached(); data['bars'].pop()
        source = self.source(data); result = self.analyze(source)
        self.assertEqual(source['status'], 'stale')
        self.assertTrue(all(i['status'] == 'stale' for i in result['indicators']))
        self.assertEqual(result['context'], {})

    def test_gaps_reset_warmup_not_silently_bridge(self):
        for index, ready in ((20, True), (200, False)):
            data = self.cached(); removed = data['bars'].pop(index)['date']
            source = self.source(data); result = self.analyze(source)
            self.assertEqual(source['missing_sessions'], [removed])
            self.assertEqual(source['status'], 'partial')
            macd = next(i for i in result['indicators'] if i['name'] == 'MACD')
            self.assertEqual(macd['status'] == 'valid', ready)
            self.assertEqual(result['segment_start'], source['break_before'][-1])

    def test_bad_prices_or_duplicate_dates_block_calculation(self):
        for mode in ('price', 'duplicate', 'nan'):
            data = self.cached()
            if mode == 'price': data['bars'][-1]['high'] = 1
            elif mode == 'duplicate': data['bars'][-1]['date'] = data['bars'][-2]['date']
            else: data['bars'][-1]['close'] = float('nan')
            self.assertEqual(self.source(data)['status'], 'missing')

    def test_future_rows_are_not_indicator_input_or_revision(self):
        data = self.cached(); before = self.source(data)
        data['bars'].append(dict(data['bars'][-1], date='2026-10-22', close=5000))
        self.assertEqual(self.source(data), before)

    def test_revision_and_adjustment_do_not_overwrite_previous(self):
        data = self.cached(); original = self.source(data); saved = deepcopy(original)
        data['bars'][-1]['volume'] += 10
        changed = self.source(data)
        self.assertNotEqual(original['input_revision'], changed['input_revision'])
        self.assertEqual(original, saved)
        data = self.cached(); data['metadata']['adjustment'] = 'split adjusted'
        self.assertNotEqual(original['source_snapshot_id'], self.source(data)['source_snapshot_id'])

    def market(self, *, asof='2026-10-21T22:00:00+00:00', origin='manual_reanalysis'):
        return build(self.session, asof=asof, closed_at=self.close, sessions=self.sessions,
                     observations={}, origin=origin)

    def test_market_exact_origin_time_and_revision(self):
        market = self.market(); result = self.analyze(market=market)
        self.assertEqual(result['market_snapshot_id'], market['snapshot_id'])
        self.assertEqual(result['known_at'], market['asof'])
        for value, reason in ((self.market(asof='2026-10-22T04:00:00+00:00'), 'MARKET_NOT_AVAILABLE_ASOF'),
                              (self.market(origin='live_detection'), 'MARKET_ORIGIN_MISMATCH')):
            result = self.analyze(market=value)
            self.assertEqual(result['market'], {})
            self.assertEqual(result['market_reason_codes'], [reason])
            self.assertTrue(any(i['status'] == 'valid' for i in result['indicators']))

    def test_tampering_and_event_mismatch_rejected(self):
        source = self.source(); source['provider'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'HASH'): self.analyze(source)
        with self.assertRaisesRegex(ValueError, 'EVENT_SOURCE'):
            evidence(self.source(), 'OTHER|2026-10-21|BUY_CANDIDATE', origin='manual_reanalysis', computed_at=self.computed)
        result = self.analyze(); result['origin'] = 'live_detection'
        with self.assertRaisesRegex(ValueError, 'HASH'): validate_evidence(result)
        with self.assertRaisesRegex(ValueError, 'COMPUTED_BEFORE'):
            self.analyze(computed='2026-10-21T21:00:00+00:00')

    def test_archive_preserves_first_live_and_separates_reanalysis(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'evidence_v2.sqlite3'
            source = self.source(); live = self.analyze(source, origin='live_detection')
            first = save(path, source, live)
            data = self.cached(); data['bars'][-1]['volume'] += 10
            revised = self.source(data)
            self.assertEqual(save(path, revised, self.analyze(revised, origin='live_detection')), first)
            manual = save(path, revised, self.analyze(revised))
            self.assertNotEqual(manual['analysis_id'], first['analysis_id'])
            self.assertEqual(read_live(path, self.key), first)
            self.assertEqual(save(path, revised, self.analyze(revised, computed='2026-10-22T04:00:00+00:00')), manual)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM analyses').fetchone()[0], 2)
                self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_concurrent_first_live_is_single_and_deterministic_after_freeze(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'evidence_v2.sqlite3'; source = self.source()
            payload = self.analyze(source, origin='live_detection')
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: save(path, source, payload), range(2)))
            self.assertEqual(results[0], results[1])
            self.assertEqual(read_live(path, self.key), payload)


if __name__ == '__main__': unittest.main()
