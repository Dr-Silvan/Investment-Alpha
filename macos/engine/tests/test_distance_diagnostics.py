import unittest
from engine import Bar
from distance_diagnostics import indicators

class DistanceTests(unittest.TestCase):
    def fixture(self):return [Bar('2025-01-02',10,11,9,10,100),Bar('2025-01-03',15,16,14,15,100),Bar('2025-01-06',15,16,14,15,100)]
    def test_atr_counts_overnight_gap(self):
        r=indicators(self.fixture(),atr_length=2,bb_length=2)
        self.assertIsNone(r[0]['atr14'])
        self.assertEqual(r[1]['atr14'],4)
        self.assertEqual(r[2]['atr14'],3)
    def test_bb_uses_population_stdev(self):
        r=indicators(self.fixture(),atr_length=2,bb_length=2)[1]
        self.assertEqual((r['bb_basis'],r['bb_lower'],r['bb_upper']),(12.5,7.5,17.5))
    def test_no_future_change(self):
        b=self.fixture();self.assertEqual(indicators(b[:2]),indicators(b)[:2])
