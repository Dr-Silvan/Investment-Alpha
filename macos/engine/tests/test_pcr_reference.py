from copy import deepcopy
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from market_model import build, fingerprint, presentation
from market_sources_v2 import fetch_pcr, parse_pcr, session_contract


def page(day, ratio=.87):
    data = {'data': {'selectedDate': day, 'optionsData': None if ratio is None else
                     {'ratios': [{'name': 'TOTAL PUT/CALL RATIO', 'value': str(ratio)},
                                 {'name': 'EQUITY PUT/CALL RATIO', 'value': '.52'}]}}}
    return '<script>self.__next_f.push('+json.dumps([1, json.dumps(data)])+')</script>'


class PCRReferenceTests(unittest.TestCase):
    def test_empty_current_and_official_latest_previous(self):
        with patch('market_sources_v2.download', side_effect=[page('2026-10-22', None), page('2026-10-21')]) as get:
            observation = fetch_pcr('2026-10-22')
        self.assertEqual(get.call_count, 2)
        self.assertEqual(observation['rows'], [dict(date='2026-10-21', total_put_call=.87)])
        self.assertEqual(observation['fallback_reason'], 'PCR_DATE_RESPONSE_EMPTY')
        self.assertEqual(observation['fallback_policy'], 'previous_session_reference')
        self.assertEqual(observation['query_audit'][-1]['observation_session'], '2026-10-21')

    def test_current_available_never_uses_previous(self):
        with patch('market_sources_v2.download', return_value=page('2026-10-22', .94)) as get:
            observation = fetch_pcr('2026-10-22')
        self.assertEqual(get.call_count, 1)
        self.assertNotIn('fallback_policy', observation)
        self.assertEqual(observation['rows'][-1]['total_put_call'], .94)

    def test_current_appears_on_latest_page(self):
        with patch('market_sources_v2.download', side_effect=[page('2026-10-22', None), page('2026-10-22', .94)]):
            observation = fetch_pcr('2026-10-22')
        self.assertNotIn('fallback_policy', observation)
        self.assertEqual(observation['rows'][-1]['date'], '2026-10-22')

    def test_network_and_parse_error_do_not_claim_publication_delay(self):
        for response, cause in ((URLError('offline'), 'PCR_FETCH_FAILED'), ('changed schema', 'PCR_RESPONSE_PARSE_FAILED')):
            with patch('market_sources_v2.download', side_effect=[response, page('2026-10-21')]):
                observation = fetch_pcr('2026-10-22')
            self.assertEqual(observation['fallback_reason'], cause)

    def test_two_days_old_not_substituted_and_future_latest_not_used(self):
        with patch('market_sources_v2.download', side_effect=[page('2026-10-22', None), page('2026-10-20'), page('2026-10-20')]):
            observation = fetch_pcr('2026-10-22')
        self.assertIn('error', observation)
        with patch('market_sources_v2.download', side_effect=[page('2026-10-21', None), page('2026-10-22'), page('2026-10-20')]):
            observation = fetch_pcr('2026-10-21')
        self.assertEqual(observation['rows'][-1]['date'], '2026-10-20')

    def model(self, day, observation):
        sessions, close = session_contract(day)
        return build(day, observations={'PCR': observation}, sessions=sessions, closed_at=close,
                     asof=day+'T23:00:00+00:00')

    def reference(self, day='2026-10-22', previous='2026-10-21'):
        rows = [dict(date=previous, total_put_call=.87)]
        return dict(series_id='PCR', rows=rows, provider='Cboe test fixture', universe='CBOE_TOTAL_OPTIONS',
                    revision='fixture', input_sha256=fingerprint(rows), requested_session=day,
                    available_at=day+'T22:00:00+00:00', retrieved_at=day+'T22:00:00+00:00',
                    availability_basis='first_observed', fallback_policy='previous_session_reference',
                    fallback_reason='PCR_DATE_RESPONSE_EMPTY')

    def test_reference_labeled_and_not_current_complete_or_direction_vote(self):
        snapshot = self.model('2026-10-22', self.reference())
        pcr = snapshot['components']['PCR']
        self.assertEqual(pcr['status'], 'reference')
        self.assertEqual(pcr['state'], 'REFERENCE')
        self.assertEqual(snapshot['regime'], 'UNKNOWN')
        self.assertEqual(snapshot['status'], 'partial')
        self.assertIn('0.87 · 전 거래일 2026-10-21 참고', snapshot['summary'])
        details = presentation(snapshot)['details']
        self.assertIn('고정 공개 시각: 공식 무료 안내에서 확인되지 않음', details)
        self.assertIn('발표 전이라고 단정할 수 없음', details)

    def test_reference_skips_weekends_not_trading_sessions(self):
        snapshot = self.model('2026-10-26', self.reference('2026-10-26', '2026-10-23'))
        self.assertEqual(snapshot['components']['PCR']['status'], 'reference')
        self.assertEqual(snapshot['components']['PCR']['lag_sessions'], 1)

    def test_missing_permission_or_bad_hash_or_future_not_accepted(self):
        for change in ('old', 'hash', 'future', 'unapproved'):
            observation = self.reference()
            if change == 'old':
                observation['rows'][-1]['date'] = '2026-10-20'
                observation['input_sha256'] = fingerprint(observation['rows'])
            elif change == 'hash': observation['input_sha256'] = 'changed'
            elif change == 'future':
                observation['available_at'] = observation['retrieved_at'] = '2026-10-23T02:00:00+00:00'
            else: observation.pop('fallback_policy')
            self.assertNotEqual(self.model('2026-10-22', observation)['components']['PCR']['status'], 'reference')

    def test_new_day_result_does_not_mutate_previous_snapshot(self):
        old = self.model('2026-10-22', self.reference()); saved = deepcopy(old)
        observation = self.reference()
        observation['rows'][-1].update(date='2026-10-22', total_put_call=.94)
        observation['input_sha256'] = fingerprint(observation['rows'])
        new = self.model('2026-10-22', observation)
        self.assertEqual(old, saved)
        self.assertNotEqual(old['snapshot_id'], new['snapshot_id'])
        self.assertEqual(new['components']['PCR']['status'], 'valid')

    def test_zero_ratio_allowed_negative_rejected_and_schema_change_distinct(self):
        self.assertEqual(parse_pcr(page('2026-10-22', 0), '2026-10-22')[-1]['total_put_call'], 0)
        with self.assertRaises(ValueError): parse_pcr(page('2026-10-22', -1), '2026-10-22')
        html = '<script>self.__next_f.push('+json.dumps([1, '{"data":{"selectedDate":"2026-10-22","optionsData":[]}}'])+')</script>'
        with self.assertRaisesRegex(ValueError, 'PCR_SCHEMA_CHANGED'): parse_pcr(html, '2026-10-22')

    def test_no_fallback_preserves_failed_lookup_reason(self):
        snapshot = self.model('2026-10-22', dict(error='PCR_FETCH_FAILED',
                              query_audit=[dict(query='requested_session', status='PCR_FETCH_FAILED')]))
        details = presentation(snapshot)['details']
        self.assertIn('연결 실패 · 발표 여부 확인 불가', details)
        self.assertIn('requested_session', details)
        self.assertNotIn('0.87', snapshot['summary'])


if __name__ == '__main__': unittest.main()
