import unittest
from dataclasses import replace
from engine import Bar,State
from signals import evaluate as evaluate_full, Rules

def evaluate(bars, states, rules=Rules()):
    return evaluate_full(bars, states, replace(rules, atr_exit_enabled=False))

def fixture(closes,label='HL'):
    bars=[];states=[]
    for i,c in enumerate(closes):
        d=f'2025-01-{i+2:02}'
        b=Bar(d,99.8,max(c,100.2),min(c,99.5),c,100)
        s=State(d,c,100,100,1,False,'2024-12-02',98,label,105,98,1,0,10000,100,97)
        bars.append(b);states.append(s)
    return bars,states

class SignalsTests(unittest.TestCase):
    def test_hl_and_ll_both_supported(self):
        for label in ['HL','LL']:
            b,s=fixture([99,100.4],label)
            self.assertEqual([x['event'] for x in evaluate(b,s)],['SUSPICION_STARTED','BUY_CANDIDATE'])
    def test_no_buy_without_prior_suspicion(self):
        b,s=fixture([100.4,100.5]);self.assertNotIn('BUY_CANDIDATE',[x['event'] for x in evaluate(b,s)])
    def test_extended_recovery_review_only(self):
        b,s=fixture([99,102]);self.assertEqual(evaluate(b,s)[-1]['event'],'REVIEW_EXTENDED')
    def test_no_repeated_buy_and_rearm_on_new_decline(self):
        b,s=fixture([99,100.4,100.5,99.5,100.3]);e=[x['event'] for x in evaluate(b,s)]
        self.assertEqual(e,['SUSPICION_STARTED','BUY_CANDIDATE','NONE','SUSPICION_STARTED','BUY_CANDIDATE'])
    def test_new_anchor_cannot_reuse_old_watch(self):
        b,s=fixture([99,100.4]);s[1]=replace(s[1],anchor_date='2024-12-03')
        self.assertEqual(evaluate(b,s)[-1]['event'],'NONE')
    def test_hh_inactive_and_above_open_recovery_allowed(self):
        b,s=fixture([99,100.4],'HH');self.assertEqual(evaluate(b,s)[-1]['event'],'INACTIVE')
        b,s=fixture([99,100.4]);b[1]=replace(b[1],open=100.3,high=100.5)
        self.assertEqual(evaluate(b,s)[-1]['event'],'BUY_CANDIDATE')
    def test_future_cannot_change_past(self):
        b,s=fixture([99,100.4,102]);self.assertEqual(evaluate(b[:2],s[:2]),evaluate(b,s)[:2])

    def test_above_open_without_below_line_low_is_not_recovery(self):
        b,s=fixture([99,100.4]);b[1]=replace(b[1],open=100.3,low=100.1,high=100.5)
        self.assertEqual(evaluate(b,s)[-1]['event'],'REVIEW_NO_RETEST')
    def test_reclaimed_line_but_weak_close_is_review_only(self):
        b,s=fixture([99,100.1]);b[1]=replace(b[1],open=100.5,high=102,low=99.8)
        self.assertEqual(evaluate(b,s)[-1]['event'],'REVIEW_WEAK_CLOSE')
    def test_below_line_branch_not_silently_excluded(self):
        b,s=fixture([99,99.8]);r=evaluate(b,s)[-1]
        self.assertEqual(r['event'],'SUSPICION_CONTINUES')
        self.assertTrue(r['unresolved_below_vwap_branch'])
