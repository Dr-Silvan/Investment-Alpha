from copy import deepcopy
import unittest

from market_sources_v2 import session_contract
from source_evidence_v2 import stock_source, evidence
from display_evidence import project


class SourceDisplayTests(unittest.TestCase):
    def setUp(self):
        self.day = '2026-10-21'
        sessions, close = session_contract(self.day)
        cached = dict(metadata=dict(symbol='ABC', provider='fixture', adjustment='unadjusted',
                                    retrieved_utc='2026-10-21T21:00:00+00:00'),
                      bars=[dict(date=d, open=100+i*.1, high=102+i*.1, low=98+i*.1,
                                 close=101+i*.1, volume=100) for i, d in enumerate(sessions[-260:])])
        self.source = stock_source(cached, 'ABC', self.day, sessions=sessions, closed_at=close,
                                   captured_at='2026-10-21T21:00:00+00:00',
                                   asof='2026-10-22T02:00:00+00:00')
        self.key = 'ABC|'+self.day+'|BUY_CANDIDATE'
        self.event = dict(id=self.key, ticker='ABC', session=self.day, origin='detected',
                          body='original body', delivery='sent', observedAt='original-time')

    def payload(self, origin):
        return evidence(self.source, self.key, origin=origin, computed_at='2026-10-22T03:00:00+00:00')

    def test_source_fields_visible_and_actual_origin_preserved(self):
        payload = self.payload('live_detection')
        output = project([self.event], {self.key: payload})[0]
        self.assertIn('캐시에 기록된 수신 시각: 2026-10-21T21:00', output['supplementalDetails'])
        self.assertIn('가격 조정 기준: unadjusted', output['supplementalDetails'])
        self.assertIn(self.source['input_revision'], output['supplementalDetails'])
        self.assertEqual(output['body'], self.event['body'])
        self.assertEqual(output['delivery'], 'sent')
        self.assertEqual(output['evidenceComputedAt'], payload['computed_at'])

    def test_manual_data_cannot_be_presented_as_frozen_actual(self):
        output = project([self.event], {self.key: self.payload('manual_reanalysis')})[0]
        self.assertIn('확인 실패', output['supplementalSummary'])
        self.assertNotIn('evidenceOrigin', output)

    def test_bad_integrity_does_not_display_colored_evidence(self):
        payload = self.payload('live_detection')
        payload['indicators'][0]['state'] = 'bearish' if payload['indicators'][0]['state'] == 'bullish' else 'bullish'
        output = project([self.event], {self.key: payload})[0]
        self.assertIn('확인 실패', output['supplementalSummary'])
        self.assertNotIn('supplementalDetails', output)

    def test_manual_market_fallback_is_not_allowed_for_verified_payload(self):
        payload = self.payload('manual_reanalysis')
        manual = dict(origin='manual_reanalysis', session=self.day, computed_at='wrong-report-time',
                      results=[dict(ticker='ABC', evidence=payload)],
                      market=dict(session=self.day, summary='later unbound market'))
        output = project([self.event], {}, manual)[1]
        self.assertNotIn('later unbound market', output['marketSummary'])
        self.assertEqual(output['evidenceComputedAt'], payload['computed_at'])
        self.assertEqual(output['delivery'], 'not_sent')
        self.assertEqual(output['origin'], 'manual_reanalysis')


if __name__ == '__main__': unittest.main()
