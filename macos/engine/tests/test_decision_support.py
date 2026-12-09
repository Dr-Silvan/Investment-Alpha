import sys,unittest,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine import Bar
from decision_support.core import Config,changes,swings,clusters,plan
from decision_support.state import advance
from decision_support.store import Store

class DecisionTests(unittest.TestCase):
    def test_max_entry_and_invalid(self):
        p=plan(150,144,165,2)
        self.assertEqual(p['max_entry'],151)
        self.assertEqual(p['rr'],2.5)
        self.assertFalse(p['is_buy_signal'])
        self.assertEqual(plan(152,144,165)['entry_quality'],'rr_insufficient')
        self.assertEqual(plan(140,144,165)['status'],'invalid')
        self.assertEqual(plan(150,None,165)['status'],'unknown')
    def test_changes_do_not_bridge_missing(self):
        self.assertAlmostEqual(changes([-.5,-.4,-.3,-.2])['windows']['3']['delta'],.3)
        self.assertEqual(changes([-.5,None,-.3,-.2])['windows']['3']['status'],'unknown')
    def test_cluster_max_width_and_duplicate(self):
        levels=[{'price':p,'source':str(i)} for i,p in enumerate([100,100,104,108])]
        groups=clusters(levels,10,110)['items']
        self.assertEqual(len(groups),2)
        self.assertEqual(groups[0]['unique_price_count'],2)
        self.assertEqual(len(groups[0]['levels'][0]['sources']),2)
        self.assertEqual(clusters(levels,0,110)['status'],'unknown')
    def test_swing_causality(self):
        bars=[Bar(f'2026-01-{i+1:02}',v,v+1,v-1,v,100) for i,v in enumerate([10,12,15,12,10,13,16,13,11])]
        cfg=Config(swing_left=2,swing_right=2)
        full=swings(bars,cfg)
        for n in range(3,len(bars)+1):
            available=[r for r in full if r['confirmed_session'] and r['confirmed_session']<=bars[n-1].date]
            actual=[r for r in swings(bars[:n],cfg) if r['status']=='confirmed']
            self.assertEqual(actual,available)
    def step(self,prev,i,close=102,conditions=None,missing=False):
        return advance(prev,ticker='X',session=f'2026-01-{i+2:02}',session_index=i,
            bar=None if missing else Bar(f'2026-01-{i+2:02}',close,close+2,close-2,close,100),
            zone={'id':'z1','low':100,'high':101,'available_session':'2026-01-01'},atr14=2,
            conditions=conditions or {})
    def test_location_remembers_and_expires(self):
        s=self.step(None,0)
        self.assertEqual(s['lifecycle'],'Touched')
        s=self.step(s,1,110)
        self.assertEqual(s['lifecycle'],'Active')
        s=self.step(s,10,110)
        self.assertEqual(s['lifecycle'],'Active')
        s=self.step(s,11,missing=True)
        self.assertEqual(s['lifecycle'],'Expired')
        self.assertEqual(self.step(s,12)['lifecycle'],'Expired')
    def test_invalidate_and_stage_regression(self):
        conditions={str(i):{'status':'pass','reason':'fixture'} for i in (2,3)}
        s=self.step(None,0,conditions=conditions)
        self.assertEqual(s['stage'],3)
        s=self.step(s,1,conditions={'2':{'status':'pass','reason':'ok'},'3':{'status':'fail','invalidates':True,'reason':'momentum_lost'}})
        self.assertEqual((s['stage'],s['peak_stage']),(2,3))
        s=self.step(s,2,98)
        self.assertEqual(s['lifecycle'],'Invalidated')
    def test_missing_not_failure(self):
        s=self.step(None,0,conditions={'2':{'status':'pass','reason':'ok'}})
        s=self.step(s,1,missing=True)
        self.assertEqual(s['stage'],2)
        self.assertEqual(s['assessment'],'unknown')
    def test_store_idempotence_revisions(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'analysis.sqlite3')
            self.assertTrue(s.save('X','2026-01-01','v1',{'a':1},{'stage':1}))
            self.assertFalse(s.save('X','2026-01-01','v1',{'a':1},{'stage':1}))
            with self.assertRaises(ValueError):s.save('X','2026-01-01','v1',{'a':1},{'stage':2})
            self.assertTrue(s.save('X','2026-01-01','v1',{'a':2},{'stage':2}))
            self.assertTrue(s.backup().exists());s.close()
    def test_known_invalidation_survives_missing_earlier_indicator(self):
        s=self.step(None,0,conditions={str(i):{'status':'pass','reason':'fixture'} for i in (2,3,4)})
        s=self.step(s,1,conditions={'2':{'status':'unknown','reason':'missing'},
            '4':{'status':'fail','invalidates':True,'reason':'structure_broken'}})
        self.assertEqual(s['stage'],3)
        self.assertEqual(s['peak_stage'],4)
        self.assertNotIn('4',s['evidence'])
        self.assertEqual(s['assessment'],'unknown')

class ReplayTests(unittest.TestCase):
    def test_prefix_replay_matches(self):
        from decision_support.analyzer import replay
        import math
        from datetime import date,timedelta
        bars=[]
        for i in range(235):
            v=100+math.sin(i/6)*5+i*.01
            bars.append(Bar(str(date(2020,1,1)+timedelta(days=i)),v,v+1,v-1,v+.1,1000))
        def run(b):return replay('X',b,[x.date for x in b],{'calendar_completed_through':b[-1].date})
        full=run(bars)
        for n in (211,220,230):
            self.assertEqual(run(bars[:n])[-1]['stage'],full[n-201]['stage'])
            self.assertEqual(run(bars[:n])[-1]['general_swings'],full[n-201]['general_swings'])
        with self.assertRaises(ValueError):replay('X',bars,[x.date for x in bars[:-1]],{})

class RiskTests(unittest.TestCase):
    def test_current_value_heat_and_unknown(self):
        from decision_support.risk import portfolio,size
        p={'position_id':'a','quantity':100,'current_price':130,'average_price':100,'stop':110,'fx_to_account':1}
        r=portfolio([p],100000)
        self.assertEqual(r['known_risk'],2000)
        self.assertEqual(r['positions'][0]['pnl_at_stop'],1000)
        self.assertEqual(r['heat'],.02)
        r=portfolio([dict(p,stop=None)],100000)
        self.assertEqual(r['unknown_value'],13000)
        self.assertEqual(r['completeness'],'partial')
        self.assertEqual(portfolio([dict(p,stop=140)],100000)['positions'][0]['status'],'stop_breached')
        with self.assertRaises(ValueError):portfolio([p,p],100000)
        self.assertEqual(size(150,144,10000,.01,10000,5000,12)['quantity'],2)

if __name__=='__main__':unittest.main()
