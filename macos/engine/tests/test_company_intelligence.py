import unittest,tempfile,json
from pathlib import Path
from datetime import date
from unittest.mock import patch
import company_intelligence as c
import control_store as s

class CompanyTests(unittest.TestCase):
 def profile(self,ticker='AAPL'):
  return dict(ticker=ticker,company_id='stable:'+ticker,company_name='Example',business_summary='Business',verification='unverified',earnings={},sources=[])
 def package(self,root,profile):
  path=root/'profile.json';path.write_text(json.dumps(dict(schema_version=c.SCHEMA,companies=[profile])));return path
 def apply(self,root,path):
  plan=c.import_package(root,{'path':str(path)});return c.import_package(root,{'path':str(path),'digest':plan['digest']},True)
 def test_import_preview_notes_and_versions(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);path=self.package(root,self.profile());plan=c.import_package(root,{'path':str(path)})
   self.assertEqual(c.overview(root)['companies'],[])
   self.apply(root,path);c.command('company-note',json.dumps({'ticker':'AAPL','note':'keep'}),root)
   self.apply(root,path)
   self.assertEqual(len(c.overview(root)['companies'][0]['versions']),1)
   p=self.profile();p['business_summary']='Updated';path=self.package(root,p);self.apply(root,path)
   row=c.overview(root)['companies'][0];self.assertEqual(row['note'],'keep');self.assertEqual(len(row['versions']),2)
 def test_import_stale_and_identity_reject(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);p=self.profile();p['reviewed_on']='2026-01-01';path=self.package(root,p);self.apply(root,path)
   p['reviewed_on']=None;path=self.package(root,p)
   with self.assertRaises(ValueError):c.import_package(root,{'path':str(path)})
   p['reviewed_on']='2026-01-01';p['company_id']='different';path=self.package(root,p)
   with self.assertRaises(ValueError):c.import_package(root,{'path':str(path)})
 def test_changed_import_file_rejected(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);path=self.package(root,self.profile());plan=c.import_package(root,{'path':str(path)})
   p=self.profile();p['company_name']='Changed';self.package(root,p)
   with self.assertRaises(ValueError):c.import_package(root,{'path':str(path),'digest':plan['digest']},True)
 def test_replace_reentry_preserves_information_and_signals(self):
  with tempfile.TemporaryDirectory() as tmp,patch('watchlist_actions.session',return_value='2026-12-04'),patch('scan_watchlist.scan_one',return_value={'date':'2026-12-04'}):
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\nMSFT\n');s.active_tickers(root)
   path=self.package(root,self.profile());self.apply(root,path)
   s.record_signals({'results':[{'ticker':'AAPL'}]},[('AAPL|2026-01-01|BUY_CANDIDATE','body')],root=root)
   args={'tickers':'MSFT,GOOG','screened_on':'2026-12-04'};plan=c.replace_screening(root,args);args['digest']=plan['digest'];c.replace_screening(root,args,True)
   self.assertEqual(set(s.active_tickers(root)),{'MSFT','GOOG'})
   args={'tickers':'MSFT,AAPL','screened_on':'2026-12-04'};plan=c.replace_screening(root,args);self.assertIn('재편입 1개: AAPL',plan['message']);args['digest']=plan['digest'];c.replace_screening(root,args,True)
   row=next(x for x in c.overview(root)['companies'] if x['ticker']=='AAPL');self.assertEqual(row['membership'],'재편입');self.assertEqual(row['profile']['company_name'],'Example')
   with s.connection(root) as db:self.assertEqual(db.execute('SELECT count(*) FROM signal_records').fetchone()[0],1)
   self.assertEqual(len(c.overview(root)['rounds']),2)
 def test_failed_price_validation_does_not_remove_existing(self):
  with tempfile.TemporaryDirectory() as tmp,patch('watchlist_actions.session',return_value='2026-12-04'),patch('scan_watchlist.scan_one',side_effect=ValueError('bad')):
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\n');args={'tickers':'BAD','screened_on':'2026-12-04'};args['digest']=c.replace_screening(root,args)['digest']
   with self.assertRaises(ValueError):c.replace_screening(root,args,True)
   self.assertEqual(s.active_tickers(root),['AAPL']);self.assertEqual(c.overview(root)['rounds'],[])
 def test_status_dates_no_assumed_publication(self):
  p=self.profile();p.update(verification='reviewed',reviewed_on='2026-09-01',financial_reviewed_on='2026-09-01',last_earnings_reviewed_on='2026-08-01')
  event={'next_date':'2026-12-08','status':'estimated','checked_on':'2026-12-07'}
  state=c.status(p,event,date(2026,12,7));self.assertTrue(state['imminent']);self.assertFalse(state['new_earnings'])
  state=c.status(p,event,date(2026,12,9));self.assertIn('예정일 경과 · 발표 여부 확인 중',state['badges']);self.assertFalse(state['new_earnings'])
  event['last_reported_on']='2026-12-08';self.assertTrue(c.status(p,event,date(2026,12,9))['new_earnings'])
  p['financial_reviewed_on']='2026-08-01';self.assertIn('검토 기한 경과 · 120일',c.status(p,{},date(2026,12,9))['badges'])
 def test_screening_threshold_and_export(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'종목목록.txt').write_text('AAPL\nMSFT\nGOOG\n')
   p=self.profile();p['earnings']={'last_reported_on':'2026-12-01'};self.apply(root,self.package(root,p))
   v=c.overview(root,date(2026,12,7));self.assertTrue(v['needs_screening']);self.assertIn('33%',v['summary']);self.assertEqual(v['unknown_calendar'],3)
   target=root/'export.json';c.command('company-export',json.dumps({'path':str(target)}),root);self.assertEqual(len(json.loads(target.read_text())['companies']),3)
 def test_initial_56_are_explicitly_unverified(self):
  document=c.read_package(Path(__file__).resolve().parents[2]/'docs/company-intelligence/quality-garp-initial.json')
  self.assertEqual(len(document['companies']),56)
  self.assertTrue(all(x['verification']=='unverified' and x['reviewed_on'] is None for x in document['companies']))
 def test_calendar_failure_once_daily_preserves_confirmed_date(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)/'engine';root.mkdir();(root/'종목목록.txt').write_text('AAPL\n')
   runtime=root.parent/'investment/.venv/bin/python';runtime.parent.mkdir(parents=True);runtime.touch()
   p=self.profile();p['earnings']={'next_date':'2026-12-10','checked_on':'2026-12-05','status':'confirmed','source_url':'https://example.com/ir'};self.apply(root,self.package(root,p))
   with patch.object(c,'today',return_value=date(2026,12,7)),patch.object(c.subprocess,'run',return_value=SimpleNamespace(stdout='{"ok":false}')) as provider:
    c.refresh_calendar_unlocked(root);c.refresh_calendar_unlocked(root);self.assertEqual(provider.call_count,1)
    row=c.overview(root)['companies'][0]
    self.assertEqual(row['earnings']['next_date'],'2026-12-10');self.assertEqual(row['earnings']['status'],'confirmed');self.assertIn('일정 조회 실패 · 기존 정보 유지',row['badges'])
 def test_zero_elapsed_time_does_not_mark_fresh_review_stale(self):
  p=self.profile();p.update(verification='reviewed',reviewed_on='2026-12-07',financial_reviewed_on='2026-12-07',last_earnings_reviewed_on='2026-12-07')
  self.assertFalse(c.status(p,{'last_reported_on':'2026-12-07'},date(2026,12,7))['needs_review'])
