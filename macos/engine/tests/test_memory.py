import unittest
from dataclasses import replace
from engine import Bar,State
from signals import Rules,evaluate as evaluate_full

def evaluate(bars, states, rules=Rules()):
    return evaluate_full(bars, states, replace(rules, atr_exit_enabled=False))

def sequence(recovery=True):
    b=[Bar('2026-10-15',99.5,101,98,100.5,1000),
       Bar('2026-10-16',100.6,100.8,99,99.2,1000),
       Bar('2026-10-19',101,101.2,99.5,99.8,1000)]
    if not recovery:b[0]=replace(b[0],open=100.3,low=100.1)
    s=[State(x.date,x.close,x.volume,100,1,False,'2026-05-19',90,'LL',105,90,1,0,100000,1000,89) for x in b]
    return b,s

class MemoryTests(unittest.TestCase):
    def test_same_final_candle_differs_with_prior_recovery(self):
        b,s=sequence();r=evaluate(b,s)
        self.assertEqual(r[-1]['branch'],'RECOVERY_PULLBACK_REBOUND')
        self.assertEqual(r[-1]['prior_recovery_date'],'2026-10-15')
        self.assertEqual(r[-1]['prior_pullback_date'],'2026-10-16')
        b,s=sequence(False)
        self.assertNotEqual(evaluate(b,s)[-1]['event'],'BUY_CANDIDATE')
    def test_expiration_removes_permission(self):
        b,s=sequence();r=evaluate(b,s,Rules(memory_bars=1))[-1]
        self.assertTrue(r['memory_expired']);self.assertNotEqual(r['event'],'BUY_CANDIDATE')
    def test_anchor_change_resets_memory(self):
        b,s=sequence();s[-1]=replace(s[-1],anchor_date='2026-06-01')
        self.assertIsNone(evaluate(b,s)[-1]['prior_recovery_date'])
    def test_future_does_not_change_memory_or_events(self):
        b,s=sequence();self.assertEqual(evaluate(b[:2],s[:2]),evaluate(b,s)[:2])
    def test_no_same_bar_memory_buy(self):
        b,s=sequence();r=evaluate(b[:1],s[:1])[0]
        self.assertTrue(r['recovery_captured']);self.assertIsNone(r['prior_recovery_date'])
        self.assertNotEqual(r['event'],'BUY_CANDIDATE')
    def test_below_body_branch_rejects_doji_and_failed_test(self):
        b,s=sequence(False)
        b[1]=replace(b[1],open=99.4)
        b[-1]=replace(b[-1],open=99.7,close=99.9,low=99.4,high=100.1)
        s[-1]=replace(s[-1],close=99.9)
        self.assertEqual(evaluate(b,s)[-1]['branch'],'BELOW_LINE_TEST')
        doji=b.copy();doji[-1]=replace(b[-1],open=99.895)
        self.assertNotEqual(evaluate(doji,s)[-1]['event'],'BUY_CANDIDATE')
        no_test=b.copy();no_test[-1]=replace(b[-1],high=99.95)
        self.assertNotEqual(evaluate(no_test,s)[-1]['event'],'BUY_CANDIDATE')
    def test_invalid_rule_values_rejected(self):
        b,s=sequence()
        for r in [Rules(memory_bars=0),Rules(min_body_ratio=float('nan')),Rules(max_below_vwap=float('nan'))]:
            with self.assertRaises(ValueError):evaluate(b,s,r)
