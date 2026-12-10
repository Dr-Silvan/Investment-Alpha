import unittest

from edge_lab.more_trades import limit_fill
from edge_lab.stages import V2, reaction_window


def bar(o, h, l, c):
    return dict(open=o, high=h, low=l, close=c)


class LimitFillTests(unittest.TestCase):
    def test_fills_at_limit_intraday(self):
        bars = [bar(10, 10, 10, 10), bar(10.5, 11, 9.8, 10.2), bar(10, 10.1, 9.4, 9.9)]
        self.assertEqual(limit_fill(bars, 0, 9.5, 9.0, 5), ((2, 9.5), None))

    def test_fills_at_open_under_limit(self):
        bars = [bar(10, 10, 10, 10), bar(9.3, 9.6, 9.2, 9.5)]
        self.assertEqual(limit_fill(bars, 0, 9.5, 9.0, 5), ((1, 9.3), None))

    def test_gap_below_stop_cancels(self):
        bars = [bar(10, 10, 10, 10), bar(8.9, 9.2, 8.5, 9.0)]
        self.assertEqual(limit_fill(bars, 0, 9.5, 9.0, 5), (None, 'gap_below_stop'))

    def test_expires(self):
        bars = [bar(10, 10, 10, 10)] + [bar(10, 10.2, 9.8, 10)] * 6
        self.assertEqual(limit_fill(bars, 0, 9.5, 9.0, 5), (None, 'unfilled'))


class ReactionWindowTests(unittest.TestCase):
    def test_discount_waits_15_sessions(self):
        self.assertEqual(reaction_window('Discount 200'), 15)
        self.assertEqual(reaction_window('Discount 50'), 15)
        self.assertEqual(reaction_window('Discount 200 터치'), 10)
        self.assertEqual(reaction_window('Swing AVWAP'), 10)
        self.assertEqual(reaction_window('Discount 200', V2), 10)


if __name__ == '__main__':
    unittest.main()
