from copy import deepcopy
import unittest
import test_market_model as fixtures
from market_model import build,fingerprint,presentation
from market_outlook import outlook


class MarketOutlookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.MarketModelTests.setUpClass()

    def snapshot(self,primary_missing=True):
        helper=fixtures.MarketModelTests();data=helper.observations()
        proxy=deepcopy(data['SPX']);proxy.update(series_id='SPY',universe='SPY',provider='SPY fixture',provisional=True)
        data['PriceProxy']=proxy
        if primary_missing:
            data['SPX']['rows'][-2]['close']=None
            data['SPX']['input_sha256']=fingerprint(data['SPX']['rows'])
        return helper.result(data),data

    def test_proxy_keeps_index_unknown_and_does_not_fabricate_breadth(self):
        snapshot,data=self.snapshot();self.assertEqual(snapshot['components']['SPX']['state'],'UNKNOWN')
        self.assertEqual(snapshot['price_proxy']['state'],'UP')
        ui=presentation(snapshot)
        self.assertEqual(ui['headline'],'양호');self.assertIn('SPY',ui['basis'])
        self.assertTrue(ui['message'].startswith('양호: '));self.assertIn('ETF 대체 근거',ui['details'])
        self.assertEqual(snapshot['price_proxy']['universe'],'SPY')
        self.assertEqual(data['SPX']['rows'][-2]['close'],None)

    def test_index_is_preferred_when_usable(self):
        s,_=self.snapshot(False);self.assertNotIn('price_proxy',s)
        self.assertEqual(presentation(s)['basis'],'S&P 500 지수 기준')

    def test_proxy_missing_stale_wrong_identity_and_unavailable_are_not_used(self):
        for change in ('gap','stale','identity','future'):
            helper=fixtures.MarketModelTests();s,data=self.snapshot()
            p=data['PriceProxy']
            if change=='gap':p['rows'][-2]['close']=None
            elif change=='stale':p['rows'].pop()
            elif change=='identity':p['universe']='SPX'
            else:p['available_at']=p['retrieved_at']='2026-10-23T00:00:00+00:00'
            p['input_sha256']=fingerprint(p['rows']);r=helper.result(data)
            self.assertEqual(presentation(r)['headline'],'판단 보류',change)

    def test_one_sentence_weather_reason_and_fear_are_not_probability(self):
        s,_=self.snapshot();v=s['components']['VIX']['values']
        v.update(value=19.03,previous=16.68,change=2.35)
        r=outlook(s);self.assertEqual(r['headline'],'주의')
        self.assertIn('상승이지만',r['message']);self.assertIn('14.1%',r['message'])
        s['price_proxy']['state']='DOWN'
        r=outlook(s);self.assertTrue(r['message'].startswith('불안: '));self.assertIn('하락',r['message'])
        self.assertEqual(r['message'].count('습니다.'),0)
        self.assertNotIn('확률',r['message'])

    def test_snapshot_tamper_detected(self):
        s,_=self.snapshot();s['price_proxy']['values']['close']=0
        with self.assertRaises(ValueError):presentation(s)

    def test_etf_adapter_tries_next_whole_series_after_a_gap(self):
        import json
        from datetime import datetime,timezone
        from unittest.mock import patch
        from market_sources_v2 import fetch_price_proxy
        helper=fixtures.MarketModelTests();rows=helper.observations()['SPX']['rows']
        q={k:[r[k] for r in rows] for k in ('high','low','close')}
        raw=dict(chart=dict(result=[dict(timestamp=[int(datetime.fromisoformat(r['date']+'T16:00:00+00:00').timestamp()) for r in rows],indicators=dict(quote=[q]))]))
        invalid=deepcopy(raw);invalid['chart']['result'][0]['indicators']['quote'][0]['close'][-2]=None
        with patch('market_sources_v2.download',side_effect=[json.dumps(invalid),json.dumps(raw)]) as fetch:
            p=fetch_price_proxy(helper.day)
        self.assertEqual(p['series_id'],'VOO');self.assertEqual(p['universe'],'VOO')
        self.assertEqual(fetch.call_count,2);self.assertEqual(p['query_audit'][0]['status'],'missing')
