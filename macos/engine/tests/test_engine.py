import unittest, math
from engine import Bar, calculate

class IndicatorTests(unittest.TestCase):
    def fixture(self):
        return [Bar('2025-01-02',10,11,9,10,100),
                Bar('2025-01-03',10,12,10,11,200),
                Bar('2025-01-06',10,11,8,9,150),
                Bar('2025-01-07',10,13,9,12,180)]
    def test_reversal_replays_anchor_including_anchor_bar(self):
        bars=self.fixture();s=calculate(bars,period=2);a=1-math.exp(-math.log(2)/20)
        p=9*100;v=100
        for b in bars[:2]:
            p=(1-a)*p+a*((b.high+b.low+b.close)/3)*b.volume
            v=(1-a)*v+a*b.volume
        self.assertAlmostEqual(s[1].vwap,p/v)
        self.assertTrue(s[1].changed)
        self.assertEqual(s[1].anchor_date,'2025-01-02')
        self.assertEqual(s[1].anchor_label,'')
        self.assertEqual(s[2].anchor_label,'HH')
        self.assertEqual(s[3].anchor_label,'LL')
    def test_prefix_is_not_repainted_by_future_bars(self):
        b=self.fixture()
        self.assertEqual(calculate(b[:3],period=2),calculate(b,period=2)[:3])
    def test_uniform_volume_scaling_does_not_change_vwap(self):
        b=self.fixture();scaled=[Bar(x.date,x.open,x.high,x.low,x.close,x.volume*3) for x in b]
        for x,y in zip(calculate(b),calculate(scaled)):
            self.assertAlmostEqual(x.vwap,y.vwap)
    def test_duplicate_and_invalid_bars_rejected(self):
        b=self.fixture()
        with self.assertRaises(ValueError):calculate([b[0],b[0]])
        with self.assertRaises(ValueError):calculate([Bar('2025-01-02',10,9,8,10,100)])
    def test_zero_volume_is_missing_not_buy(self):
        self.assertIsNone(calculate([Bar('2025-01-02',10,11,9,10,0)])[0].vwap)
    def test_unsupported_adaptation_rejected(self):
        with self.assertRaises(ValueError):calculate(self.fixture(),use_adapt=True)

if __name__=='__main__':unittest.main()
