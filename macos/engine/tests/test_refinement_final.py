import unittest,tempfile,sqlite3
from pathlib import Path
from unittest.mock import patch
from notification_policy import eligible,digest,deliver_digest
from notify_signals import DeliveryPaused
from supplemental_v2 import analyze

class NotificationPolicyTests(unittest.TestCase):
    def items(self):return [('A|2026-10-23|BUY_CANDIDATE','🟢 A\n▸ Discount 50일 도달'),('A|2026-10-23|LASER_BUY_CANDIDATE','Laser'),('B|2026-10-23|LASER_SUSPICION_STARTED','관찰'),('C|2026-10-23|SUSPICION_STARTED','🟡 C\n▸ AVWAP 아래 종가')]
    def test_filter_preserves_observation_and_groups_ticker(self):
        original=self.items();filtered=eligible(original)
        self.assertEqual(len(original),4);self.assertEqual(len(filtered),3)
        text=digest(filtered,'2026-10-23');self.assertIn('매수 후보 1종목 · 의심 1종목',text);self.assertNotIn('B —',text)
        self.assertEqual(text.count('A —'),1);self.assertIn('Laser',text)
    def test_delivery_idempotent_and_new_key_only(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'d.sqlite';sent=[]
            deliver_digest(self.items(),p,sent.append);self.assertEqual(len(sent),1)
            deliver_digest(self.items(),p,sent.append);self.assertEqual(len(sent),1)
            deliver_digest(self.items()+[('D|2026-10-23|BUY_CANDIDATE','▸ AVWAP 회복')],p,sent.append)
            self.assertEqual(len(sent),2);self.assertNotIn('A —',sent[-1]);self.assertIn('D —',sent[-1])
    def test_uncertain_never_resends_and_paused_never_reserves(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'d.sqlite'
            with self.assertRaises(DeliveryPaused):deliver_digest(self.items(),p,lambda _:None,allowed=lambda:False)
            def fail(_):raise OSError('network')
            with self.assertRaises(RuntimeError):deliver_digest(self.items(),p,fail)
            with self.assertRaises(RuntimeError):deliver_digest(self.items(),p,lambda _:self.fail('duplicate'))
    def test_chunk_limit(self):
        rows=[(f'X{i}|2026-10-23|BUY_CANDIDATE','▸ '+'가'*180) for i in range(60)]
        with tempfile.TemporaryDirectory() as d:
            sent=[];deliver_digest(rows,Path(d)/'d.sqlite',sent.append)
            self.assertGreater(len(sent),1)
            self.assertTrue(all(len(t.encode('utf-16-le'))//2<=3500 for t in sent))

class EvidenceSeparationTests(unittest.TestCase):
    def test_divergence_cannot_replace_state(self):
        from engine import Bar
        bars=[Bar(f'2025-{1+i//28:02}-{1+i%28:02}',100+i,102+i,99+i,101+i,1000) for i in range(250)]
        div={'vote':'sell','first':bars[-10].date,'second':bars[-4].date,'confirmed':bars[-1].date}
        with patch('supplemental_v2.divergence',return_value=[div]):out=analyze(bars)
        rsi=next(x for x in out['indicators'] if x['name']=='RSI')
        self.assertEqual(rsi['state'],'bullish');self.assertEqual(rsi['divergences'],[div])
        self.assertTrue(any(e['code']=='DIVERGENCE_CONFIRMED' for e in rsi['events']))

class MarketAxesTests(unittest.TestCase):
    def snapshot(self):
        return {'session':'2026-10-23','components':{'SPX':{'state':'UP','status':'valid','values':{'close':100,'sma200':90}},'VIX':{'status':'valid','values':{'value':18,'previous':18,'change':0}},'Breadth':{'status':'missing','state':'UNKNOWN'}}}
    def test_missing_is_not_opposition_and_long_position_not_trend(self):
        from market_outlook import outlook
        s=self.snapshot();self.assertEqual(outlook(s)['headline'],'양호')
        self.assertIn('시장 참여도: 미확인',outlook(s)['axes'])
        s['components']['SPX']['state']='DOWN'
        self.assertIn('현재 추세: 하락 · 장기 위치: 200일선 위',outlook(s)['axes'])
    def test_only_verified_opposition_warns(self):
        from market_outlook import outlook
        s=self.snapshot();s['components']['Breadth'].update(state='OPPOSES',status='stale')
        self.assertEqual(outlook(s)['headline'],'양호')
        s['components']['Breadth']['status']='valid'
        self.assertEqual(outlook(s)['headline'],'주의');self.assertIn('반대',outlook(s)['message'])

class LiveEvidenceTests(unittest.TestCase):
    def test_actual_gap_and_volume_restart(self):
        from history_reconcile import sessions_between
        from engine import Bar
        from live_evidence import analyze
        days=list(sessions_between('2025-01-02','2026-01-02'))
        bars=[Bar(d,100,102,99,101,1000) for d in days]
        del bars[-10]
        evidence=analyze(bars,{'adjustment':'quote OHLCV as supplied','provider':'fixture'})
        self.assertEqual(evidence['source']['status'],'partial')
        self.assertTrue(all(x['status']=='missing' for x in evidence['indicators']))
        self.assertIn('PRICE_ADJUSTMENT_PARITY_UNVERIFIED',evidence['quality']['provisional'])
    def test_v2_freeze_repeated_does_not_replace(self):
        from evidence_store import enrich,read_all
        from engine import Bar
        from live_evidence import analyze
        from history_reconcile import sessions_between
        bars=[Bar(d,100,102,99,101,1000) for d in sessions_between('2025-01-02','2026-01-02')]
        payload=analyze(bars,{})
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);row={'ticker':'X','supplemental':payload};report={'results':[row]}
            key='X|2026-01-02|LASER_BUY_CANDIDATE'
            self.assertEqual(enrich(report,[(key,'original')],root,True),[(key,'original')])
            payload['context']['new']='mutation'
            enrich(report,[(key,'original')],root,True)
            self.assertNotIn('new',read_all(root)[key]['context'])

class DisplayChangeTests(unittest.TestCase):
    def test_ongoing_harmonic_candidate_is_not_today_change(self):
        from display_evidence import v2_text
        p={'rules_version':'test','session':'2026-10-23','input_sha256':'x','indicators':[{'name':'Harmonics','state':'neutral','status':'valid','events':[{'code':'HARMONIC_CANDIDATE'}]}]}
        summary,details,_=v2_text(p)
        self.assertIn('오늘 변화: 새 변화 없음',summary)
        self.assertNotIn('HARMONIC_CANDIDATE',summary)
