from copy import deepcopy
import unittest
from display_evidence import project, scope
from supplemental_v2 import analyze
from test_supplemental_v2 import bars


class DisplayTests(unittest.TestCase):
    def setUp(self):
        self.payload = analyze(bars())
        self.day = self.payload['session']
        self.event = dict(id='A|'+self.day+'|BUY_CANDIDATE', ticker='A', session=self.day,
                          origin='detected', delivery='sent', observedAt='original',
                          body='header\n\noriginal cause\n\n보조 근거 · old votes')
        self.manual = dict(origin='manual_reanalysis', session=self.day, computed_at='later',
                           results=[dict(ticker='A', evidence=self.payload)],
                           market=dict(session=self.day, summary='manual market'))

    def test_live_preserved_manual_is_separate_unsent_card(self):
        original = deepcopy(self.event)
        output = project([self.event], {}, self.manual)
        self.assertEqual(len(output), 2)
        for field in ('id', 'body', 'delivery', 'origin', 'observedAt'):
            self.assertEqual(output[0][field], original[field])
        self.assertEqual(output[1]['delivery'], 'not_sent')
        self.assertEqual(output[1]['observedAt'], '')
        self.assertNotIn('old votes', output[1]['body'])
        self.assertIn('가격 모멘텀', output[1]['supplementalSummary'])
        self.assertIn('새 변화 없음', output[1]['supplementalDetails'])
        self.assertEqual(self.event, original)

    def test_market_origin_isolation_and_session_match(self):
        frozen = {self.event['id']: dict(version='v1', session=self.day,
                                       market=dict(session=self.day, summary='frozen market'))}
        output = project([self.event], frozen, self.manual)
        self.assertEqual(output[0]['marketSummary'], 'frozen market')
        self.assertEqual(output[1]['marketSummary'], 'manual market')
        self.assertEqual(output[0]['evidenceVersion'], 'v1')
        frozen[self.event['id']]['market']['session'] = '1999-01-01'
        self.manual['market']['session'] = '1999-01-01'
        output = project([self.event], frozen, self.manual)
        self.assertTrue(all('미판정' in e['marketSummary'] for e in output))

    def test_wrong_manual_session_or_schema_not_attached(self):
        for field, value in (('session', '1999-01-01'), ('origin', 'live_detection')):
            manual = dict(self.manual, **{field: value})
            self.assertEqual(len(project([self.event], {}, manual)), 1)
        self.manual['results'][0]['evidence']['schema_version'] = 'v1'
        self.assertEqual(len(project([self.event], {}, self.manual)), 1)

    def test_reanalysis_not_duplicated_and_idempotent(self):
        self.event['origin'] = 'rule_recalculated'
        once = project([self.event], {}, self.manual)
        self.assertEqual(len(once), 1)
        self.assertEqual(project(once, {}, self.manual), once)
        self.assertEqual(once[0]['recordScope'], 'reanalysis')

    def test_legacy_and_unknown_not_called_actual(self):
        self.assertEqual(scope('imported_delivery'), 'history')
        self.assertEqual(scope('unknown'), 'history')
        self.assertEqual(scope('historical_replay'), 'reanalysis')
        self.assertEqual(scope('detected'), 'live')

    def test_frozen_wrong_session_not_attached(self):
        frozen = {self.event['id']: dict(session='1999-01-01', market=dict(summary='wrong'))}
        event = project([self.event], frozen)[0]
        self.assertNotIn('evidenceVersion', event)
        self.assertNotIn('wrong', event['marketSummary'])

    def test_frozen_v2_uses_original_version_and_events(self):
        frozen = {self.event['id']: dict(self.payload, rules_version='evidence-daily-v2', market=dict(session=self.day, summary='frozen v2'))}
        event = project([self.event], frozen)[0]
        self.assertEqual(event['evidenceVersion'], 'evidence-daily-v2')
        self.assertIn('가격 모멘텀', event['supplementalSummary'])
        self.assertIn('새 변화 없음', event['supplementalDetails'])
        self.assertEqual(event['origin'], 'detected')
        self.assertEqual(event['delivery'], 'sent')
        self.assertEqual(event['marketSummary'], 'frozen v2')

    def test_replay_never_inherits_matching_live_evidence(self):
        self.event.update(origin='rule_recalculated', supplementalDetails='live-only details')
        frozen = {self.event['id']: dict(self.payload, market=dict(session=self.day, summary='live only'))}
        event = project([self.event], frozen)[0]
        self.assertNotIn('supplementalDetails', event)
        self.assertNotIn('live only', event['marketSummary'])


if __name__ == '__main__':
    unittest.main()
