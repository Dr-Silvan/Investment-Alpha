import unittest,sys,copy
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from engine import Bar
from decision_support.adapter import confluence,level
from decision_support.overlay import observe,assess,trade_plan
from decision_support.core import Config

class OverlayTests(unittest.TestCase):
    def source(self,day='2026-01-01',sid='discount_50'):
        return dict(strategy_id=sid,name=sid,session=day,event_id=day+sid,original_event_id=None,
            origin='historical_reconstruction',trigger=True,status='SUSPICION_STARTED',raw={},
            original_buy_signal=False,source_atr=2,source_atr_period=200,
            primary_levels=[level(100,'Discount50',sid,day,'detection_boundary'),
                level(98,'Discount bottom',sid,day,'zone_boundary'),level(120,'Premium50',sid,day,'premium_boundary')])
    def test_primary_cannot_be_replaced_and_equal_prices_count_once(self):
        src=self.source();before=copy.deepcopy(src)
        g=confluence(src,[dict(price=100,source='Discount200',tier='primary'),dict(price=100.5,source='SMA200',tier='secondary')],2,110,Config())['items'][0]
        self.assertEqual(g['primary_price'],100)
        self.assertEqual(g['unique_price_count'],2)
        self.assertEqual(g['role'],'strategy_anchored_reference')
        self.assertEqual(g['reaction_status'],'not_confirmed')
        self.assertEqual(src,before)
    def test_no_event_no_episode(self):
        src=self.source();src['trigger']=False
        s=observe(None,src,'X',0,101,2,Config())
        self.assertIsNone(s['episode']);self.assertEqual(s['stage'],0)
    def test_strategy_episodes_are_distinct_and_repeat_does_not_extend(self):
        cfg=Config();a=observe(None,self.source(),'X',0,101,2,cfg)
        b=observe(None,self.source(sid='discount_200'),'X',0,101,2,cfg)
        self.assertNotEqual(a['episode'],b['episode'])
        again=observe(a,self.source('2026-01-02'),'X',1,110,2,cfg)
        self.assertEqual(a['expires_index'],again['expires_index'])
        self.assertEqual(a['source_event_id'],again['source_event_id'])
    def test_data_driven_stages_regress_missing_and_invalidate(self):
        cfg=Config();src=self.source();s=observe(None,src,'X',0,102,2,cfg)
        bars=[Bar(str(i),101,104,100,102,1000) for i in range(4)]
        facts={n:dict(current=v,windows={'3':{'delta':change}}) for n,v,change in [('RSI',40,5),('Stochastic',30,2),('D',25,1),('CMF',-.1,.1)]}
        trade=trade_plan(src,s,102,cfg)
        s=assess(s,src,bars,facts,[],trade,cfg)
        self.assertEqual(s['stage'],3)
        self.assertEqual(trade['stop'],97);self.assertEqual(trade['target'],120)
        src2=self.source('2026-01-02');s=observe(s,src2,'X',1,102,2,cfg)
        bad=copy.deepcopy(facts);bad['RSI']['current']=25;bad['Stochastic']['current']=15
        s=assess(s,src2,bars,bad,[],trade,cfg)
        self.assertEqual((s['stage'],s['peak_stage']),(2,3))
        s=observe(s,self.source('2026-01-03'),'X',2,96,2,cfg)
        bars[-1]=Bar('2026-01-03',97,98,95,96,1000)
        s=assess(s,src,bars,facts,[],trade,cfg)
        self.assertEqual(s['lifecycle'],'Invalidated');self.assertEqual(src['status'],'SUSPICION_STARTED')
    def test_swing_uses_legacy_recovery_not_discount_cmf(self):
        src=self.source(sid='swing');src['primary_levels']=[level(100,'AVWAP','swing',src['session'],'strategy_reference')]
        src['raw']={'recovery_attempt_date':'2026-01-01'}
        s=observe(None,src,'X',0,102,2,Config())
        bars=[Bar('2026-01-01',101,103,99,102,100)]
        s=assess(s,src,bars,{},[],trade_plan(src,s,102,Config()),Config())
        self.assertEqual(s['stage'],3)
        self.assertEqual(s['current_conditions']['4']['status'],'unknown')
    def test_recorded_event_supersedes_reconstruction_without_repricing(self):
        cfg=Config();src=self.source();s=observe(None,src,'X',0,101,2,cfg)
        actual=self.source('2026-01-02');actual.update(original_event_id='X|2026-01-02|SUSPICION_STARTED',origin='recorded_detected')
        newer=observe(s,actual,'X',1,101,2,cfg)
        self.assertNotEqual(newer['episode'],s['episode'])
        self.assertEqual(newer['original_event_id'],actual['original_event_id'])
        self.assertEqual(newer['frozen_source']['primary_levels'],actual['primary_levels'])

    def test_target_not_fabricated_for_rr(self):
        src=self.source();s=observe(None,src,'X',0,119,2,Config())
        p=trade_plan(src,s,119,Config(required_rr=100))
        self.assertEqual(p['target'],120)
        self.assertEqual(p['entry_quality'],'rr_insufficient')

if __name__=='__main__':unittest.main()
