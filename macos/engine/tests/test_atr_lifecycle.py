import unittest
from dataclasses import replace
from engine import Bar,State
from signals import Rules,evaluate

def bars_states():
    # Constant 100 reference; TR seed 2, then modest bars before big move.
    bars=[Bar('2025-01-02',100,101,99,100,1000),
          Bar('2025-01-03',100,101,99,99.5,1000),
          Bar('2025-01-06',100,101,98,100.5,1000),
          Bar('2025-01-07',109,111,108,110,1000),
          Bar('2025-01-08',100,101,99,99.5,1000),
          Bar('2025-01-09',100,101,99,100.4,1000)]
    states=[State(b.date,b.close,b.volume,100,1,False,'2024-12-01',90,'HL',110,90,1,0,100000,1000,89) for b in bars]
    return bars,states

class ATRLifecycleTests(unittest.TestCase):
    def rules(self):return Rules(atr_period=2,exit_up_atr=1,exit_down_atr=1)
    def test_upper_exit_clears_memory_and_reentry_starts_new_observation(self):
        b,s=bars_states();r=evaluate(b,s,self.rules())
        self.assertEqual(r[0]['event'],'WAIT_ATR')
        self.assertEqual(r[3]['event'],'OBSERVATION_ENDED')
        self.assertIsNone(r[3]['recovery_attempt_date'])
        self.assertEqual(r[4]['event'],'SUSPICION_STARTED')
        self.assertTrue(r[4]['near_zone_reentry'])
        self.assertIsNone(r[4]['prior_recovery_date'])
        self.assertEqual(r[5]['observation_started'],b[4].date)
    def test_lower_exit_still_records_new_mechanical_decline(self):
        b,s=bars_states();b[3]=Bar(b[3].date,91,92,89,90,1000);s[3]=replace(s[3],close=90)
        r=evaluate(b,s,self.rules())
        self.assertEqual(r[3]['exit_side'],'below')
        self.assertTrue(r[3]['mechanical_suspicion'])
        self.assertNotEqual(r[3]['event'],'BUY_CANDIDATE')
        self.assertTrue(r[4]['near_zone_reentry'])
        self.assertFalse(r[4]['mechanical_suspicion'])
        self.assertEqual(r[4]['event'],'SUSPICION_STARTED')
    def test_repeated_fresh_crossings_are_not_time_throttled(self):
        b,s=bars_states();b=b[:3]+[replace(b[4],date='2025-01-07'),replace(b[5],date='2025-01-08')]
        s=[replace(s[0],date=x.date,close=x.close) for x in b]
        r=evaluate(b,s,Rules(atr_period=2))
        self.assertEqual([x['event'] for x in r],['WAIT_ATR','SUSPICION_STARTED','BUY_CANDIDATE','SUSPICION_STARTED','BUY_CANDIDATE'])
    def test_prefix_unchanged_and_exit_before_candidate(self):
        b,s=bars_states();r=evaluate(b,s,self.rules())
        self.assertEqual(evaluate(b[:4],s[:4],self.rules()),r[:4])
        self.assertNotEqual(r[3]['event'],'BUY_CANDIDATE')
    def test_bad_threshold_rejected(self):
        b,s=bars_states()
        for v in [0,-1,float('nan')]:
            with self.assertRaises(ValueError):evaluate(b,s,Rules(exit_up_atr=v))
