from copy import deepcopy
import json
import math
import unittest
from unittest.mock import patch

from market_model import build, fingerprint, presentation
from breadth_source_v2 import adapt_export
from test_breadth_source import fixture_definition
from market_sources_v2 import session_contract, parse_spx, parse_vix, parse_pcr


class MarketModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.day = '2026-10-21'
        cls.sessions, cls.close = session_contract(cls.day)

    def observations(self, sign=1):
        rows = [{'date': d, 'close': 1000+sign*i, 'high': 1001+sign*i, 'low': 999+sign*i}
                for i, d in enumerate(self.sessions[-325:])]
        data = {'SPX': rows,
                'VIX': [dict(date=d, close=15+i/10) for i, d in enumerate(self.sessions[-21:])],
                'PCR': [dict(date=self.day, total_put_call=.87)],
                'Breadth': [dict(date=d, ad_line=sign*i, ad_volume=sign*i*100,
                                above50=60 if sign > 0 else 30,
                                above200=60 if sign > 0 else 30, summation=sign*50)
                            for i, d in enumerate(self.sessions[-6:])]}
        out = {}
        for name, values in data.items():
            out[name] = dict(series_id=name, rows=values, provider='explicit-test-fixture',
                             universe={'SPX': 'SPX', 'VIX': 'CBOE_VIX', 'PCR': 'CBOE_TOTAL_OPTIONS', 'Breadth': 'NYSE'}[name],
                             revision='fixture-v1', input_sha256=fingerprint(values),
                             retrieved_at='2026-10-21T21:00:00+00:00', available_at='2026-10-21T21:00:00+00:00',
                             availability_basis='first_observed', population_verified=True,
                             summation_baseline_verified=True)
        source = out['Breadth']
        raw = [dict(r, population_id='synthetic-NYSE-fixture',
                    above50_count=int(r['above50']*1000), eligible50_count=100000,
                    above200_count=int(r['above200']*1000), eligible200_count=100000)
               for r in source['rows']]
        out['Breadth'] = adapt_export(dict(provider='explicit-test-fixture', revision='fixture-v1',
                    retrieved_at=source['retrieved_at'], definition=fixture_definition(), rows=raw),
                    captured_at=source['retrieved_at'])
        return out

    def result(self, data=None, **kwargs):
        return build(self.day, observations=self.observations() if data is None else data,
                     asof=kwargs.pop('asof', '2026-10-22T02:00:00+00:00'),
                     closed_at=self.close, sessions=self.sessions, **kwargs)

    def test_four_axes_up_and_down(self):
        for sign, expected in ((1, 'UP_CONFIRMED'), (-1, 'DOWN_CONFIRMED')):
            result = self.result(self.observations(sign))
            self.assertEqual(result['regime'], expected)
            self.assertEqual(result['status'], 'complete')
            self.assertEqual(result['components']['PCR']['state'], 'OBSERVED')
            self.assertNotIn('bullish', str(result['components']['VIX']))

    def test_breadth_missing_is_not_confirmed_market(self):
        data = self.observations(); del data['Breadth']
        result = self.result(data)
        self.assertEqual(result['regime'], 'UP_UNCONFIRMED')
        self.assertIn('가격 방향만 확인됨', result['summary'])
        self.assertEqual(result['status'], 'partial')

    def test_opposing_breadth_preserves_conflict(self):
        data = self.observations()
        data['Breadth'] = self.observations(-1)['Breadth']
        self.assertEqual(self.result(data)['regime'], 'DIRECTION_BREADTH_CONFLICT')

    def test_boundary_above50_and200_not_strong_confirmation(self):
        for a, b in ((50, 60), (60, 49.999), (60, 50), (40, 30)):
            data = self.observations()
            package = data['Breadth']['source_export']
            package['rows'][-1].update(above50_count=round(a*1000), above200_count=round(b*1000))
            data['Breadth'] = adapt_export(package, captured_at=data['Breadth']['retrieved_at'])
            self.assertEqual(self.result(data)['components']['Breadth']['state'], 'MIXED')

    def test_constant_spx_is_mixed_not_sideways_certification(self):
        result = self.result(self.observations(0))
        self.assertEqual(result['regime'], 'PRICE_MIXED')
        self.assertEqual(result['components']['SPX']['values']['macd'], 0)
        self.assertEqual(result['components']['SPX']['values']['sma200'], 1000)
        self.assertEqual(result['components']['Breadth']['state'], 'UNKNOWN')

    def test_all_sources_missing_not_neutral_or_bullish(self):
        result = self.result({})
        self.assertEqual(result['regime'], 'UNKNOWN')
        self.assertTrue(all(x['state'] == 'UNKNOWN' for x in result['components'].values()))

    def test_stale_displayed_with_own_date_not_current_vote(self):
        data = self.observations(); data['VIX']['rows'].pop()
        data['VIX']['input_sha256'] = fingerprint(data['VIX']['rows'])
        data['VIX']['retrieved_at'] = data['VIX']['available_at'] = '2026-10-20T21:00:00+00:00'
        result = self.result(data)
        self.assertEqual(result['components']['VIX']['status'], 'stale')
        self.assertIn('마지막 자료 2026-10-20', result['summary'])
        self.assertNotIn('values', result['components']['VIX'])

    def test_future_availability_not_retroactive(self):
        data = self.observations(); before = deepcopy(data)
        result = self.result(data, asof='2026-10-21T20:30:00+00:00')
        self.assertEqual(result['components']['SPX']['reason_codes'], ['NOT_AVAILABLE_ASOF'])
        self.assertEqual(data, before)
        original = self.result(data)
        data['SPX']['rows'][-1]['close'] += .1
        data['SPX']['input_sha256'] = fingerprint(data['SPX']['rows'])
        data['SPX']['retrieved_at'] = data['SPX']['available_at'] = '2026-10-22T03:00:00+00:00'
        self.assertEqual(self.result(data)['components']['SPX']['state'], 'UNKNOWN')
        self.assertEqual(original['regime'], 'UP_CONFIRMED')

    def test_preclose_never_classified(self):
        result = self.result(asof='2026-10-21T19:59:00+00:00')
        self.assertTrue(all(x['reason_codes'] == ['SESSION_NOT_CLOSED'] for x in result['components'].values()))

    def test_calendar_gap_duplicate_future_rows_rejected(self):
        for change, code in (('gap', 'INSUFFICIENT_HISTORY'), ('duplicate', 'DUPLICATE_OR_UNSORTED_DATES'),
                             ('future', 'FUTURE_ROWS_NOT_TRIMMED')):
            data = self.observations()
            if change == 'gap': data['SPX']['rows'].pop(-5)
            elif change == 'duplicate': data['SPX']['rows'][-2] = data['SPX']['rows'][-1]
            else: data['SPX']['rows'].append(dict(data['SPX']['rows'][-1], date='2026-10-22'))
            data['SPX']['input_sha256'] = fingerprint(data['SPX']['rows'])
            self.assertEqual(self.result(data)['components']['SPX']['reason_codes'], [code])

    def test_universe_and_baseline_cannot_be_substituted(self):
        for field, value, code in (('universe', 'WATCHLIST23', 'UNIVERSE_MISMATCH'),
                                   ('summation_baseline_verified', False, 'BREADTH_DEFINITION_UNVERIFIED')):
            data = self.observations(); data['Breadth'][field] = value
            self.assertEqual(self.result(data)['components']['Breadth']['reason_codes'], [code])

    def test_provisional_feed_not_called_complete(self):
        data = self.observations(); data['SPX']['provisional'] = True
        result = self.result(data)
        self.assertEqual(result['status'], 'partial')
        self.assertIn('잠정 공급원', result['summary'])

    def test_invalid_missing_hash_metadata_and_nonfinite(self):
        changes = [('hash', 'INPUT_HASH_MISMATCH'), ('nan', 'MISSING_OR_NONFINITE_VALUES'),
                   ('missing', 'MISSING_OR_NONFINITE_VALUES'), ('time', 'TIMEZONE_REQUIRED')]
        for change, code in changes:
            data = self.observations()
            if change == 'hash': data['VIX']['input_sha256'] = 'tampered'
            elif change == 'nan': data['VIX']['rows'][-1]['close'] = math.nan
            elif change == 'missing': del data['VIX']['rows'][-1]['close']
            else: data['VIX']['available_at'] = '2026-10-21T21:00:00'
            self.assertEqual(self.result(data)['components']['VIX']['reason_codes'], [code])

    def test_identity_hash_deterministic_and_input_immutable(self):
        data = self.observations(); before = deepcopy(data)
        self.assertEqual(self.result(data), self.result(data))
        self.assertEqual(data, before)
        json.dumps(self.result(data), allow_nan=False)

    def test_spx_parser_preserves_null_and_removes_future(self):
        from datetime import datetime, timezone
        stamps = [int(datetime(2026, 10, d, 20, tzinfo=timezone.utc).timestamp()) for d in (21, 22)]
        text = json.dumps({'chart': {'result': [{'timestamp': stamps, 'indicators': {'quote': [
            {'high': [None, 2], 'low': [1, 1], 'close': [1, 2]}]}}]}})
        self.assertEqual(parse_spx(text, self.day), [dict(date=self.day, high=None, low=1, close=1)])

    def test_vix_and_pcr_parsers_preserve_reported_date_and_category(self):
        text = 'DATE,CLOSE\n10/20/2026,15\n10/22/2026,30\n'
        self.assertEqual(parse_vix(text, self.day), [dict(date='2026-10-20', close=15)])
        data = {'data': {'selectedDate': '2026-10-20', 'optionsData': {'ratios': [
            {'name': 'TOTAL PUT/CALL RATIO', 'value': '.87'}, {'name': 'EQUITY PUT/CALL RATIO', 'value': '1.8'}]}}}
        html = '<script>self.__next_f.push('+json.dumps([1, json.dumps(data)])+')</script>'
        self.assertEqual(parse_pcr(html, self.day), [dict(date='2026-10-20', total_put_call=.87)])

    def test_present_stored_snapshot_and_reject_changed_revision(self):
        data = self.result()
        ui = presentation(data)
        self.assertIn('S&P 500 상승 추세', ui['summary'])
        self.assertIn('first_observed', ui['details'])
        self.assertIn('Total Put/Call', ui['details'])
        data['components']['SPX']['values']['close'] += 1
        with self.assertRaisesRegex(ValueError, 'HASH_MISMATCH'):
            presentation(data)

    def test_unpublished_pcr_not_reported_as_zero(self):
        html = '<script>self.__next_f.push('+json.dumps([1, '{"data":null,"optionsData":null}'])+')</script>'
        with self.assertRaisesRegex(ValueError, 'PCR_DATE_RESPONSE_EMPTY'):
            parse_pcr(html, self.day)

    def test_early_close_dst_and_holiday(self):
        _, close = session_contract('2026-11-27')
        self.assertIn('18:00:00', close)
        _, close = session_contract('2026-10-21')
        self.assertIn('20:00:00', close)
        with self.assertRaisesRegex(ValueError, 'NOT_A_US_EQUITY_SESSION'):
            session_contract('2026-11-26')


if __name__ == '__main__': unittest.main()
