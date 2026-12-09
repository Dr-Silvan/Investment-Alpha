from copy import deepcopy
from datetime import date,timedelta
import math
import unittest
from engine import Bar
from harmonic_math import F,closest,score,valid_types,symmetry,prz
from harmonics import pivots,timeline,analyze,find_xabc


class HarmonicTests(unittest.TestCase):
    def bars(self,n=130):
        # Deterministic oscillations; no expected pattern labels taken from detector.
        out=[]
        for i in range(n):
            value=130+20*math.sin(i/7)+3*math.sin(i/2)
            out.append(Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),value,value+1,value-1,value,1000))
        return out

    def test_fibonacci_reference_and_tied_closest_pair(self):
        self.assertEqual(F[.886],.8866517793121622)
        self.assertEqual(closest([1,3,5,None]),(1,3))
        self.assertEqual(closest([None,7,None,None]),(7,7))

    def test_manual_gartley_arithmetic_and_mirrored_direction(self):
        # XA=100, AB=61.80339887498948, BC=.382*AB.
        x,a=100.,200.;b=a-100*F[.618];c=b+(a-b)*F[.382];d=a-100*F[.786]
        pts=[(0,x),(10,a),(20,b),(30,c),(40,d)]
        self.assertIn(1,valid_types(pts))
        result=score(1,pts)
        # XAD projection is exactly the constructed D.
        self.assertAlmostEqual(result['prz_levels'][2],d,places=12)
        self.assertAlmostEqual(result['d_error'],0,places=12)
        self.assertGreater(result['score'],.9)
        mirror=[(i,400-y) for i,y in pts]
        self.assertEqual(valid_types(pts),valid_types(mirror))
        self.assertAlmostEqual(score(1,mirror)['score'],result['score'],places=12)

    def test_all_six_prz_formulas_against_independent_decimal_arithmetic(self):
        from decimal import Decimal as D
        # XA=100, BC=40, XC=80; independently transcribed reference formulas.
        expected=[
            [D(180)-D('1.2720196495140689')*40,D(180)-D('1.6180339887498948')*40,D(200)-D('.7861513777574233')*100,None],
            [D(180)-D('1.6180339887498948')*40,D(180)-D('2.6180339887498948')*40,D(200)-D('.8866517793121622')*100,None],
            [D(180)-D('1.6180339887498948')*40,D(180)-D('2.6180339887498948')*40,D(200)-D('1.2720196495140689')*100,D(200)-D('1.6180339887498948')*100],
            [D('90.4'),D('35.28'),D(200)-D('1.6180339887498948')*100,None],
            [D(180)-D('1.6180339887498948')*40,D('90.4'),D(200)-D('.8866517793121622')*100,D(87)],
            [None,None,D(180)-D('.7861513777574233')*80,None]]
        for tp,values in enumerate(expected,1):
            actual=prz(tp,[(0,100),(10,200),(20,140),(30,180)])
            for a,b in zip(actual,values):
                if b is None:self.assertIsNone(a)
                else:self.assertAlmostEqual(a,float(b),places=11)

    def test_ratios_are_endpoint_alternatives_not_generic_ranges(self):
        # Bat AB=.44 is between .382 and .5 but outside both 1% windows.
        pts=[(0,100),(10,200),(20,156),(30,172.807)]
        self.assertNotIn(2,valid_types(pts,pct=1))

    def test_degenerate_input_no_spurious_signal(self):
        self.assertEqual(valid_types([(0,100),(1,100),(2,100),(3,100)]),[])
        self.assertFalse(symmetry([(0,1),(0,2),(1,3),(2,4)]))
        out=analyze([Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),100,100,100,100,1) for i in range(80)])
        self.assertEqual(out['state'],'neutral');self.assertEqual(out['events'],[])

    def test_pivot_only_at_confirmation_and_equal_extreme_policy(self):
        self.assertEqual(pivots([1,2,3,2,1],2,1,True),[None,None,None,3,None])
        self.assertEqual(pivots([1,3,3,2],1,1,True),[None,None,None,3])

    def test_prefix_causality_and_no_input_mutation(self):
        bars=self.bars();before=deepcopy(bars);full=timeline(bars)
        for n in (40,65,90,110):self.assertEqual(timeline(bars[:n])[-1],full[n-1])
        self.assertEqual(bars,before)
        for i,row in enumerate(full):
            for r in row['patterns']:
                self.assertGreaterEqual(r['detected_index'],r['points'][4]['index']+1)
                self.assertLessEqual(r['detected_index'],i)
        # Future replacement cannot affect prior prefix.
        self.assertEqual(timeline(bars[:100])[-1],full[99])

    def test_constructed_pattern_confirms_after_d_once(self):
        anchors=[(0,130),(10,100),(20,200),(30,200-100*F[.618]),(40,160),(50,121.5),(65,145)]
        bars=[]
        for i in range(66):
            a,b=next((a,b) for a,b in zip(anchors,anchors[1:]) if a[0]<=i<=b[0])
            v=a[1]+(b[1]-a[1])*(i-a[0])/(b[0]-a[0])
            bars.append(Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),v,v+.1,v-.1,v,1000))
        rows=timeline(bars)
        mirrored=[Bar(b.date,400-b.open,400-b.low,400-b.high,400-b.close,b.volume) for b in bars]
        self.assertTrue(any(r['type']=='Gartley' and r['direction']=='bearish' for r in timeline(mirrored)[51]['patterns']))
        self.assertFalse(any(r['patterns'] for r in rows[:51]))
        g=[r for r in rows[51]['patterns'] if r['type']=='Gartley' and r['direction']=='bullish']
        self.assertEqual(len(g),1)
        self.assertEqual(g[0]['points'][4]['index'],50)
        self.assertEqual(g[0]['detected_index'],51)
        events=[e for r in rows for e in r['events'] if e['pattern_id']==g[0]['pattern_id']]
        self.assertEqual([e['code'] for e in events],['HARMONIC_CANDIDATE','HARMONIC_CONFIRMED'])
        self.assertEqual(timeline(bars[:52])[-1],rows[51])
        # Entry window is 0.5*(D-X)=20 bars; expires strictly after day70.
        extended=bars+[Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),145,146,144,145,1000) for i in range(66,76)]
        self.assertFalse(any(r['pattern_id']==g[0]['pattern_id'] for r in timeline(extended)[71]['patterns']))
        # A new low invalidates the current pattern; original snapshots survive.
        bad=bars[:52]+[Bar('2025-02-22',120,121,119,120,1000)]
        self.assertFalse(timeline(bad)[-1]['patterns'])
        self.assertEqual(timeline(bars[:52])[-1]['patterns'],rows[51]['patterns'])

    def test_short_history_is_missing_not_neutral(self):
        self.assertEqual(analyze(self.bars(20))['status'],'missing')
        self.assertIsNone(analyze(self.bars(20))['state'])

if __name__=='__main__':unittest.main()
