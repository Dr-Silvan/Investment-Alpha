from datetime import date,timedelta
import unittest
from dataclasses import replace
from engine import Bar
from discount_signals import evaluate,DiscountRules

R=DiscountRules(periods=(2,3),atr_period=4,rsi_period=2)
def bars(values):
    return [Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),*x) for i,x in enumerate(values)]
BASE=[(100,110,90,100,100)]*4
class DiscountTests(unittest.TestCase):
    def test_warmup_and_previous_boundaries(self):
        b=bars(BASE+[(95,100,89,95,100)])
        r=evaluate(b,R)
        self.assertFalse(r[0]['events']);self.assertFalse(r[1]['events'])
        self.assertEqual(len(r[-1]['events']),2)
        self.assertEqual(r[-1]['events'][0]['top'],90)
        self.assertEqual(r[-1]['events'][0]['as_of'],b[-2].date)
    def test_touch_and_gap_labels(self):
        for value,kind in [((95,100,90,95,100),'TOP_TOUCH'),((85,89,80,85,100),'GAP_BELOW_TOP'),((40,45,35,40,100),'GAP_BELOW_BOX')]:
            self.assertEqual(evaluate(bars(BASE+[value]),R)[-1]['events'][0]['contact'],kind)
    def test_long_layer_does_not_require_short_notification(self):
        b=bars([(100,110,80,100,100)]*150+[(100,110,90,100,100)]*50+[(95,100,89,95,100),(85,90,79,85,100)])
        r=evaluate(b)
        self.assertEqual([e['period'] for e in r[-2]['events'] if e['kind']=='BUY_CANDIDATE'],[50])
        self.assertEqual([e['period'] for e in r[-1]['events'] if e['kind']=='BUY_CANDIDATE'],[50,200])
    def test_prefix_invariant(self):
        b=bars(BASE+[(95,100,89,95,100),(102,110,101,105,100),(102,110,101,105,100),(105,110,99,102,100)])
        full=evaluate(b,R)
        for i in range(1,len(b)+1):self.assertEqual(evaluate(b[:i],R),full[:i])
    def test_invalid_data_and_rules(self):
        with self.assertRaises(ValueError):evaluate(bars([(100,101,102,100,100)]),R)
        with self.assertRaises(ValueError):evaluate([],replace(R,width_atr=-1))
    def test_intraday_touch_even_when_close_recovers(self):
        r=evaluate(bars(BASE+[(100,115,89,114,100)]),R)
        self.assertEqual(r[-1]['events'][0]['kind'],'SUSPICION_STARTED')
        self.assertGreater(r[-1]['events'][0]['close'],r[-1]['events'][0]['top'])
    def test_previous_close_on_boundary_still_qualifies(self):
        b=bars(BASE[:-1]+[(100,110,90,90,100),(90,100,89,95,100)])
        self.assertEqual(evaluate(b,R)[-1]['events'][0]['kind'],'SUSPICION_STARTED')
    def test_near_is_suspicion_not_buy_and_does_not_repeat(self):
        r=evaluate(bars(BASE+[(100,110,91,100,100),(100,110,92,100,100),(100,110,89,100,100)]),R)
        self.assertEqual(len(r[4]['events']),2)
        self.assertTrue(all(e['kind']=='SUSPICION_STARTED' for e in r[4]['events']))
        self.assertFalse(r[5]['events'])
        self.assertTrue(all(e['kind']=='SUSPICION_STARTED' for e in r[6]['events']))
    def test_far_above_does_not_warn(self):
        r=evaluate(bars(BASE+[(150,160,140,150,100)]),R)
        self.assertFalse(r[-1]['events'])
    def test_daily_buys_without_recovery(self):
        r=evaluate(bars(BASE+[(95,100,89,95,100),(90,95,80,85,100),(80,85,70,75,100)]),R)
        for day in r[4:]:
            self.assertEqual([e['period'] for e in day['events'] if e['kind']=='BUY_CANDIDATE'],[2,3])
    def test_daily_buys_at_equal_boundary(self):
        r=evaluate(bars(BASE+[(100,110,90,100,100)]*3),R)
        self.assertTrue(all(len(x['events'])==2 for x in r[4:]))

class ProximityV4Tests(unittest.TestCase):
    def test_range_cap_exact_boundary_and_above(self):
        for low,warn in [(92,True),(92.0001,False)]:
            r=evaluate(bars(BASE+[(100,110,low,100,100)]),R)[-1]
            self.assertEqual(bool(r['events']),warn)
            self.assertEqual(r['layers'][0]['proximity_top'],92)
    def test_atr_cap_can_be_narrower_for_both_layers(self):
        v=[(100,101,99,100,100)]*200
        v[160]=(100,200,99,100,100)
        row=evaluate(bars(v+[(101,102,100,101,100)]))[-1]
        for layer in row['layers']:
            self.assertAlmostEqual(layer['proximity_width'],layer['atr'])
            self.assertLess(layer['proximity_width'],.1*(layer['premium_bottom']-layer['top']))
    def test_current_high_does_not_expand_band(self):
        row=evaluate(bars(BASE+[(100,10000,93,100,100)]),R)[-1]
        self.assertFalse(row['events'])
        self.assertEqual(row['layers'][0]['premium_bottom'],110)
    def test_invalid_range_fraction(self):
        for fraction in [0,-.1,1.1,float('nan')]:
            with self.assertRaises(ValueError):evaluate([],replace(R,suspicion_range_fraction=fraction))


class DiscountRSIV5Tests(unittest.TestCase):
    def test_gate_boundary_and_missing_both_layers(self):
        from unittest.mock import patch
        for value,kind in [(29.99,'BUY_CANDIDATE'),(30,'BUY_CANDIDATE'),(30.01,'SUSPICION_STARTED'),(None,'SUSPICION_STARTED')]:
            b=bars(BASE+[(95,100,89,95,100)])
            with patch('discount_signals.rsi_series',return_value=[None]*4+[value]):
                events=evaluate(b,R)[-1]['events']
            self.assertEqual([e['kind'] for e in events],[kind,kind])
            self.assertTrue(all(e['rsi']==value for e in events))
    def test_oversold_without_price_touch_cannot_buy(self):
        from unittest.mock import patch
        b=bars(BASE+[(100,110,91,100,100)])
        with patch('discount_signals.rsi_series',return_value=[None]*4+[20]):
            self.assertTrue(all(e['kind']=='SUSPICION_STARTED' for e in evaluate(b,R)[-1]['events']))
    def test_close_rsi_matches_existing_indicator(self):
        from supplemental import series
        from discount_signals import rsi_series
        b=bars([(100+i%7,110+i%7,90+i%7,100+i%7,100) for i in range(60)])
        self.assertEqual(rsi_series(b),series(b)['RSI'])
    def test_price_contact_can_escalate_without_leaving_zone(self):
        from unittest.mock import patch
        b=bars(BASE+[(95,100,89,95,100),(90,95,80,85,100)])
        with patch('discount_signals.rsi_series',return_value=[None]*4+[35,25]):
            result=evaluate(b,R)
        self.assertEqual(result[-2]['events'][0]['kind'],'SUSPICION_STARTED')
        self.assertEqual(result[-1]['events'][0]['kind'],'BUY_CANDIDATE')
    def test_notification_body_explains_gate_and_avwap_remains_independent(self):
        from notify_signals import messages
        from notification_policy import digest
        from unittest.mock import patch
        b=bars(BASE+[(95,100,89,95,100)])
        row=dict(ticker='TEST',date=b[-1].date,event='INACTIVE',close=95,low=89,vwap=100,reason='test')
        with patch('discount_signals.rsi_series',return_value=[None]*4+[40]):row['discount']=evaluate(b,R)[-1]
        items=messages({'results':[row]},b[-1].date,discount_enabled=True)
        self.assertTrue(items[0][0].endswith('SUSPICION_STARTED'));self.assertIn('과매도 기준(30 이하)을 충족하지 않아',items[0][1])
        self.assertIn('매수 후보 0종목',digest(items,b[-1].date))
        row['event']='BUY_CANDIDATE'
        self.assertTrue(messages({'results':[row]},b[-1].date,discount_enabled=True)[0][0].endswith('BUY_CANDIDATE'))
