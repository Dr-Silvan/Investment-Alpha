from copy import deepcopy
import unittest

from breadth_source_v2 import CONTRACT, adapt_export, observation_error
from market_model import build, fingerprint


def fixture_definition():
    # Explicitly synthetic: no actual provider rights/coverage are asserted.
    return dict(contract=CONTRACT, provider_documentation='synthetic fixture only',
                rights_reference='test-generated data', reviewed_by='test',
                reviewed_at='2026-10-21T20:30:00+00:00', automated_use_authorized=True,
                population_id='synthetic-NYSE-fixture', inclusions='synthetic issues',
                exclusions='none in synthetic fixture',
                membership_policy='point_in_time_provider_population', volume_scope='synthetic consolidated',
                price_adjustment='synthetic unadjusted', ad_line_baseline='fixture 0 on first row',
                ad_volume_baseline='fixture 0 on first row', summation_method='provider synthetic level',
                summation_baseline='synthetic reference +1000', summation_reference='synthetic reference only',
                summation_baseline_kind='provider_documented_level', publication_policy='not a live source',
                ma_method='SMA', above_test='close_strictly_above',
                component_population_ids={k: 'synthetic-NYSE-fixture' for k in
                    ('ad_line', 'ad_volume', 'above50', 'above200', 'summation')})


class BreadthSourceTests(unittest.TestCase):
    def package(self):
        return dict(provider='synthetic', revision='1', retrieved_at='2026-10-21T21:00:00+00:00',
                    definition=fixture_definition(), rows=[dict(date='2026-10-21',
                    population_id='synthetic-NYSE-fixture', ad_line=10, ad_volume=100,
                    above50_count=3, eligible50_count=4, above200_count=1, eligible200_count=2,
                    summation=1000)])

    def adapt(self, package=None):
        return adapt_export(self.package() if package is None else package,
                            captured_at='2026-10-22T02:00:00+00:00')

    def test_independent_percentage_arithmetic_and_receipt(self):
        p = self.package(); before = deepcopy(p); out = self.adapt(p)
        self.assertEqual(out['rows'][0]['above50'], 75)
        self.assertEqual(out['rows'][0]['above200'], 50)
        self.assertEqual(out['available_at'], '2026-10-22T02:00:00+00:00')
        self.assertEqual(out['reported_retrieved_at'], p['retrieved_at'])
        self.assertEqual(p, before)
        self.assertIsNone(observation_error(out))

    def test_zero_negative_excess_boolean_denominators(self):
        for n, d in ((0, 0), (1, -1), (5, 4), (-1, 4), (True, 4), (1, 4.0)):
            p = self.package(); p['rows'][0].update(above50_count=n, eligible50_count=d)
            self.assertEqual(self.adapt(p)['error'], 'BREADTH_INVALID_COUNTS')

    def test_population_swap_and_today_survivors_rejected(self):
        p = self.package(); p['rows'][0]['population_id'] = 'SP500'
        self.assertEqual(self.adapt(p)['error'], 'BREADTH_POPULATION_CHANGED')
        p = self.package(); p['definition']['membership_policy'] = 'current_members_backfilled'
        self.assertEqual(self.adapt(p)['error'], 'BREADTH_MEMBERSHIP_UNVERIFIED')
        p = self.package(); p['definition']['component_population_ids']['above50'] = 'WATCHLIST23'
        self.assertEqual(self.adapt(p)['error'], 'BREADTH_COMPONENT_POPULATION_MISMATCH')

    def test_rights_and_baseline_required(self):
        for k, v, reason in [('automated_use_authorized', False, 'BREADTH_USE_NOT_VERIFIED'),
                ('summation_baseline_kind', 'arbitrary_zero', 'BREADTH_BASELINE_UNVERIFIED'),
                ('rights_reference', '', 'BREADTH_DEFINITION_INCOMPLETE')]:
            p = self.package(); p['definition'][k] = v
            self.assertEqual(self.adapt(p)['error'], reason)

    def test_tampered_normalization_and_raw_hash(self):
        for key in ('rows', 'raw_sha256', 'definition'):
            out = self.adapt()
            if key == 'rows': out[key][0]['above50'] = 99
            elif key == 'definition': out[key]['volume_scope'] = 'changed'
            else: out[key] = 'wrong'
            self.assertEqual(observation_error(out), 'BREADTH_EXPORT_BINDING_MISMATCH')

    def test_bad_times_duplicates_nan(self):
        p = self.package(); p['retrieved_at'] = '2026-10-23T00:00:00+00:00'
        self.assertEqual(self.adapt(p)['error'], 'BREADTH_RECEIPT_AFTER_CAPTURE')
        p = self.package(); p['rows'].append(deepcopy(p['rows'][0]))
        self.assertEqual(self.adapt(p)['error'], 'DUPLICATE_OR_UNSORTED_DATES')
        p = self.package(); p['rows'][0]['summation'] = float('nan')
        self.assertEqual(self.adapt(p)['error'], 'MISSING_OR_NONFINITE_VALUES')

    def test_arbitrary_verified_booleans_not_sufficient(self):
        out = self.adapt(); del out['definition']
        self.assertEqual(observation_error(out), 'BREADTH_CONTRACT_MISSING')


if __name__ == '__main__': unittest.main()
