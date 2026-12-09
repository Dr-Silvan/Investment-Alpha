"""Book-boundary regressions, not fitted trading-performance tests."""
import unittest
from unittest.mock import patch
from supplemental import analyze, series
from stochastic_rules import stochastic_events
from test_supplemental import bars
from market_outlook import outlook

class RefinementAuditTests(unittest.TestCase):
    def test_bearish_cross_is_inside_overbought_not_below_it(self):
        self.assertIn('CROSS_DOWN_ABOVE80', [e['code'] for e in stochastic_events([95,85],[90,90])[-1]])
        self.assertIn('CROSS_DOWN_ABOVE80', [e['code'] for e in stochastic_events([95,80],[90,85])[-1]])
        self.assertEqual([e['code'] for e in stochastic_events([95,70],[90,75])[-1]], ['LEAVE80'])
        self.assertEqual(stochastic_events([75,60],[70,65])[-1], [])

    def stoch_vote(self,k,d):
        data=bars();s=series(data)
        s['Stochastic']=[None]*(len(data)-len(k))+k
        s['D']=[None]*(len(data)-len(d))+d
        with patch('supplemental.series',return_value=s), patch('supplemental.divergence',return_value=[]):
            return next(i for i in analyze(data)['indicators'] if i['name']=='Stochastic')['vote']

    def test_live_vote_needs_joint_extreme_episode(self):
        self.assertEqual(self.stoch_vote([19,25],[40,42]),'wait')
        self.assertEqual(self.stoch_vote([81,75],[60,58]),'wait')
        self.assertEqual(self.stoch_vote([10,25,30],[15,19,25]),'buy')
        self.assertEqual(self.stoch_vote([90,75,70],[85,81,75]),'sell')
        self.assertEqual(self.stoch_vote([10,25,30,35],[15,19,25,30]),'wait')

    def market(self,trend='UNKNOWN',vix=35,status='valid'):
        return {'components':{'SPX':{'state':trend},'Breadth':{'state':'UNKNOWN'},
                'VIX':{'status':status,'values':{'value':vix,'previous':vix/1.2,'change':vix-vix/1.2}}}}

    def test_observed_risk_not_hidden_by_missing_price_or_reason_override(self):
        for trend in ('UNKNOWN','UP','DOWN','MIXED'):
            result=outlook(self.market(trend))
            self.assertEqual(result['headline'],'불안')
            self.assertIn('35.00',result['message'])
        self.assertIn('확인하지 못',outlook(self.market())['message'])
        self.assertEqual(outlook(self.market(vix=19))['headline'],'판단 보류')
        self.assertEqual(outlook(self.market(status='stale'))['headline'],'판단 보류')

    def test_no_new_tuned_weather_thresholds(self):
        for value,expected in ((19.99,'양호'),(20,'주의'),(29.99,'주의'),(30,'불안')):
            s=self.market('UP',value);s['components']['VIX']['values']['change']=0
            self.assertEqual(outlook(s)['headline'],expected)

if __name__=='__main__':unittest.main()
