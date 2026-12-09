import json, math, sqlite3, tempfile, unittest
from pathlib import Path
from datetime import date, timedelta
from unittest.mock import patch
from engine import Bar
from supplemental import analyze, series, divergence, ema, sma, rma, eligible, missing
from evidence_store import freeze, read_all, enrich
from market_context import dated, spx_state, breadth_state, collect


def bars(n=250):
    return [Bar((date(2025,1,1)+timedelta(days=i)).isoformat(),100+i*.1,102+i*.1,98+i*.1,100+i*.1,1000+i) for i in range(n)]


class EvidenceTests(unittest.TestCase):
    def test_smoothing_reference(self):
        self.assertEqual(ema([1,2,3],3),[1,1.5,2.25])
        self.assertEqual(sma([1,2,3,4],3),[None,None,2,3])
        self.assertEqual(rma([None,1,2,3,4],3),[None,None,None,2,8/3])

    def test_rsi_wilder_reference(self):
        close=[44.34,44.09,44.15,43.61,44.33,44.83,45.10,45.42,45.84,46.08,45.89,46.03,45.61,46.28,46.28,46.00]
        data=[Bar((date(2020,1,1)+timedelta(days=i)).isoformat(),x,x+1,x-1,x,100) for i,x in enumerate(close)]
        actual=series(data)['RSI']
        self.assertAlmostEqual(actual[14],70.464135,places=5)
        self.assertAlmostEqual(actual[15],66.249619,places=5)

    def test_flat_not_buy(self):
        data=[Bar(b.date,100,100,100,100,1000) for b in bars()]
        result=analyze(data)
        self.assertEqual(result['counts']['buy'],0)
        self.assertEqual(result['counts']['sell'],0)
        self.assertEqual(result['indicators'][0]['vote'],'missing')

    def test_one_vote_and_active_harmonics(self):
        result=analyze(bars())
        self.assertEqual(sum(result['counts'].values()),6)
        self.assertEqual(len({x['name'] for x in result['indicators']}),6)
        self.assertEqual(result['indicators'][-1]['vote'],'wait')
        self.assertEqual(result['indicators'][-1]['harmonics']['status'],'valid')
        self.assertTrue(all(x in result['context'] for x in ('ATR','ADX','EMA21','SMA200')))

    def test_no_volume_not_wait(self):
        data=[Bar(b.date,b.open,b.high,b.low,b.close,0) for b in bars()]
        votes={x['name']:x['vote'] for x in analyze(data)['indicators']}
        self.assertEqual(votes['CMF'],'missing');self.assertEqual(votes['OBV'],'missing')

    def test_gap_cmf_withheld(self):
        data=bars();b=data[-1];data[-1]=Bar(b.date,200,202,198,201,1000)
        item=next(x for x in analyze(data)['indicators'] if x['name']=='CMF')
        self.assertEqual(item['vote'],'missing');self.assertIn('갭',item['reason'])

    def test_prefix_independence(self):
        data=bars(280);whole=series(data);prefix=series(data[:240])
        for k in whole:self.assertEqual(whole[k][:240],prefix[k])
        a=analyze(data[:240]);data[240:]=[Bar(b.date,1000,1001,999,1000,999) for b in data[240:]]
        self.assertEqual(a,analyze(data[:240]))

    def test_confirm_expire_invalidate_divergence(self):
        prices=[12]*30;prices[4]=10;prices[12]=9
        data=[Bar((date(2020,1,1)+timedelta(days=i)).isoformat(),p+1,p+2,p,p+1,1) for i,p in enumerate(prices)]
        values=[50]*30;values[4]=20;values[12]=30
        self.assertEqual(divergence(data[:15],values[:15]),[])
        found=divergence(data[:16],values[:16]);self.assertEqual(len(found),1)
        self.assertEqual(found[0]['confirmed'],data[15].date)
        self.assertEqual(divergence(data[:26],values[:26]),[])
        data[16]=Bar(data[16].date,9,10,8,9,1)
        self.assertEqual(divergence(data[:17],values[:17]),[])

    def test_bad_ohlcv_rejected(self):
        data=bars();b=data[-1];data[-1]=Bar(b.date,100,99,98,100,100)
        with self.assertRaises(ValueError):analyze(data)

    def test_scope(self):
        self.assertFalse(eligible({'event':'NONE'}))
        self.assertTrue(eligible({'event':'BUY_CANDIDATE'}))
        self.assertTrue(eligible({'discount':{'events':[{'kind':'BUY_CANDIDATE'}]}}))

    def test_freeze_and_delivery_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);key='ABC|2025-01-02|BUY_CANDIDATE';payload=analyze(bars())
            self.assertEqual(freeze(root,key,payload),freeze(root,key,missing('later')))
            report={'results':[{'ticker':'ABC','supplemental':missing('later')}]}
            result=enrich(report,[(key,'original')],root,True)
            self.assertEqual(result[0][0],key);self.assertTrue(result[0][1].startswith('original'))
            self.assertNotIn('later',result[0][1]);self.assertEqual(len(read_all(root)),1)

    def test_legacy_not_backfilled(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);dbpath=root/'data/notifications/delivery.sqlite3';dbpath.parent.mkdir(parents=True)
            key='ABC|2025-01-02|BUY_CANDIDATE'
            db=sqlite3.connect(dbpath);db.execute('CREATE TABLE deliveries(event_key TEXT)');db.execute('INSERT INTO deliveries VALUES (?)',(key,));db.commit();db.close()
            items=[(key,'original')];report={'results':[{'ticker':'ABC','supplemental':analyze(bars())}]}
            self.assertEqual(enrich(report,items,root,True),items);self.assertEqual(read_all(root),{})

    def test_storage_failure_preserves_event(self):
        with patch('evidence_store.freeze',side_effect=OSError('disk full')):
            with tempfile.TemporaryDirectory() as folder:
                key='ABC|2025-01-02|BUY_CANDIDATE'
                output=enrich({'results':[{'ticker':'ABC','supplemental':missing('x')}]},[(key,'body')],Path(folder),True)
                self.assertEqual(output[0][0],key);self.assertTrue(output[0][1].startswith('body'))

    def test_market_exact_session_and_no_future(self):
        rows=[dict(date='2025-01-02',close=1),dict(date='2025-01-03',close=999)]
        self.assertEqual(dated(rows,'2025-01-02',1),rows[:1])
        with self.assertRaises(ValueError):dated(rows,'2025-01-04',1)

    def test_market_and_breadth_math(self):
        data=bars();rows=[dict(date=b.date,close=b.close,high=b.high,low=b.low) for b in data]
        result=spx_state(rows);self.assertIn(result['state'],('상승','혼조'))
        breadth=[dict(date=b.date,advances=100,declines=100) for b in data]
        self.assertEqual(breadth_state(breadth,data[-1].date)['summation'],0)
        breadth[-1]['advances']=200
        self.assertAlmostEqual(breadth_state(breadth,data[-1].date)['oscillator'],1000/3*(.1-.05))

    def test_pcr_date_and_category(self):
        from market_context import parse_pcr_page
        data={'data':{'selectedDate':'2025-01-02','optionsData':{'ratios':[{'name':'TOTAL PUT/CALL RATIO','value':'1.45'},{'name':'EQUITY PUT/CALL RATIO','value':'0.6'}]}}}
        stream='25:'+json.dumps(data)
        html='<script>self.__next_f.push('+json.dumps([1,stream])+')</script>'
        self.assertEqual(parse_pcr_page(html,'2025-01-02')['value'],1.45)
        with self.assertRaises(ValueError):parse_pcr_page(html,'2025-01-03')

    def test_calculation_failure_is_visible(self):
        with tempfile.TemporaryDirectory() as folder:
            key='ABC|2025-01-02|BUY_CANDIDATE'
            report={'results':[{'ticker':'ABC','date':'2025-01-02','supplemental_error':'계산 실패'}]}
            output=enrich(report,[(key,'original')],Path(folder),True)
            self.assertEqual(output[0][0],key)
            self.assertIn('미판정 6',output[0][1])
            self.assertIn('계산 실패',output[0][1])

    def test_pcr_rejects_wrong_category_duplicate_and_nonfinite(self):
        from market_context import parse_pcr_page
        for ratios in ([{'name':'EQUITY PUT/CALL RATIO','value':'1.5'}],
                       [{'name':'TOTAL PUT/CALL RATIO','value':'NaN'}],
                       [{'name':'TOTAL PUT/CALL RATIO','value':'1.1'}]*2):
            data={'data':{'selectedDate':'2025-01-02','optionsData':{'ratios':ratios}}}
            html='<script>self.__next_f.push('+json.dumps([1,json.dumps(data)])+')</script>'
            with self.assertRaises(ValueError):parse_pcr_page(html,'2025-01-02')

    def test_market_failure_not_neutral(self):
        with patch('market_context.download',side_effect=OSError('offline')):
            with tempfile.TemporaryDirectory() as folder:
                result=collect('2025-01-02',folder,True)
                self.assertTrue(all(x['status']=='missing' for x in result['components'].values()))
                self.assertIn('확보 0/4',result['summary'])

if __name__=='__main__':unittest.main()
