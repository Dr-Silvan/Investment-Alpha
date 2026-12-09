import unittest
from valuation_validation import validate
class ValidationTests(unittest.TestCase):
 def test_unknown_basis_never_buy(self):
  r=validate({'info':{'currentPrice':100,'forwardEps':5,'forwardPE':20}},'2026-11-04')
  self.assertFalse(r['fair_value_eligible'])
  self.assertEqual(r['checks']['forward']['arithmetic'],'consistent_within_rounding')
 def test_bad_ratio(self):
  r=validate({'info':{'currentPrice':100,'forwardEps':5,'forwardPE':10}},'2026-11-04')
  self.assertEqual(r['checks']['forward']['arithmetic'],'unverified_or_mismatch')
 def test_period_currency_required(self):
  raw={'info':{'currentPrice':100,'currency':'USD'},'earnings_estimate':{'0y':{'avg':5,'currency':'USD'}}}
  self.assertIsNone(validate(raw,'x')['period_estimates'][0]['period_pe'])
  raw['earnings_periods']=[{'period':'0y','endDate':'2026-12-31'}]
  self.assertEqual(validate(raw,'x')['period_estimates'][0]['period_pe'],20)
 def test_negative_eps(self):
  r=validate({'info':{'currentPrice':100,'forwardEps':-1}},'x')
  self.assertIsNone(r['checks']['forward']['recomputed_pe'])
