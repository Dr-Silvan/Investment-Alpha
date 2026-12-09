from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest,json
from market_runtime import collect
from market_model import fingerprint


class RuntimeMarketTests(unittest.TestCase):
    def test_current_price_partial_history_never_claims_trend_or_unpublished(self):
        day='2026-10-22'
        rows=[dict(date=d,high=110,low=90,close=100) for d in ['2026-10-20','2026-10-21',day]]
        rows[1].update(high=None,low=None,close=None)
        obs=dict(SPX=dict(series_id='SPX',provider='test',universe='SPX',revision='1',
             rows=rows,input_sha256=fingerprint(rows),retrieved_at='2026-10-22T21:00:00+00:00',
             available_at='2026-10-22T21:00:00+00:00',availability_basis='first_observed'))
        with TemporaryDirectory() as tmp,patch('market_runtime.fetch_all',return_value=obs):
            folder=Path(tmp)/'market';r=collect(day,folder,True)
            self.assertIn('종가 100.00 확보',r['summary'])
            self.assertIn('2026-10-21',r['summary'])
            self.assertEqual(r['market_v2']['components']['SPX']['state'],'UNKNOWN')
            self.assertTrue((Path(tmp)/'market_v2/latest.json').exists())
            saved=json.loads((folder/'revisions'/r['snapshot_id']/'observations.json').read_text())
            self.assertEqual(saved,obs)
            with patch('market_runtime.fetch_all',side_effect=AssertionError('cache path must not fetch')):
                self.assertEqual(collect(day,folder,False),r)

    def test_retry_preserves_same_session_successful_source(self):
        from market_sources_v2 import session_contract
        day='2026-10-22';sessions,_=session_contract(day)
        rows=[{'date':d,'close':20.0} for d in sessions[-21:]]
        obs={'VIX':dict(series_id='VIX',provider='test',universe='CBOE_VIX',revision='1',rows=rows,input_sha256=fingerprint(rows),retrieved_at='2026-10-22T21:00:00+00:00',available_at='2026-10-22T21:00:00+00:00',availability_basis='first_observed')}
        with TemporaryDirectory() as tmp:
            folder=Path(tmp)/'market'
            with patch('market_runtime.fetch_all',return_value=obs):first=collect(day,folder,True)
            self.assertEqual(first['market_v2']['components']['VIX']['status'],'valid')
            with patch('market_runtime.fetch_all',return_value={'VIX':{'error':'FETCH_DEADLINE_EXCEEDED'}}):second=collect(day,folder,True)
            self.assertEqual(second['market_v2']['components']['VIX']['status'],'valid')

if __name__=='__main__':unittest.main()
