import unittest,tempfile,json,sqlite3
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from official_filings import assess,discover,allowed,run

class OfficialTests(unittest.TestCase):
 def test_no_quarter_ttm_comparison(self):
  fact={'period_end':'2026-09-30','quarter_gaap_eps':2,'currency':'USD'}
  raw={'info':{'trailingEps':2,'mostRecentQuarter':1790726400,'currency':'USD'}}
  self.assertEqual(assess(raw,fact)['status'],'period_matches_ttm_not_reconciled')
  fact['comparable_trailing_eps']=2
  result=assess(raw,fact);self.assertEqual(result['status'],'reported_trailing_numeric_match');self.assertFalse(result['fair_value_eligible'])
 def test_period_and_currency_guards(self):
  fact={'period_end':'2026-09-30','comparable_trailing_eps':2,'currency':'USD'}
  self.assertEqual(assess({'info':{'mostRecentQuarter':1782777600}},fact)['status'],'provider_period_behind_official')
  self.assertNotEqual(assess({'info':{'trailingEps':2,'mostRecentQuarter':1790726400,'currency':'EUR'}},fact)['status'],'reported_trailing_numeric_match')
 def test_discovery_excludes_calls_and_external_hosts(self):
  body=b'<a href="/quarter-results">Q3 results</a><a href="/quarter-webcast">Q3 webcast</a><a href="https://evil.example/quarter-results">Q3 results</a>'
  self.assertEqual(discover(body,'https://ir.example/',{'ir.example'}),['https://ir.example/quarter-results'])
  self.assertFalse(allowed('http://ir.example/',{'ir.example'}))
 def test_retry_next_day_and_immutable_revisions(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);reg={'ABC':{'index_url':'https://ir.example/','seed_url':'https://ir.example/quarter-results'}}
   now=datetime(2026,11,9,tzinfo=timezone.utc)
   def fetch(url,hosts):return (b'<a href="/quarter-results">Quarter results</a>' if url.endswith('/') else b'GAAP diluted EPS $2.00'),'text/html',url
   with patch('valuation_data.universe',return_value=({'ABC':['watchlist']},'ok')),patch('official_filings.time.sleep'):
    a=run(root,now,reg,fetch);self.assertEqual(a['ABC']['status'],'needs_review')
    with sqlite3.connect(root/'data/valuation/official.sqlite3') as db:n=db.execute('SELECT count(*) FROM observations').fetchone()[0]
    run(root,now,reg,lambda *a: self.fail('same day fetched twice'))
    def revised(url,hosts):
     b,c,u=fetch(url,hosts);return b.replace(b'2.00',b'3.00'),c,u
    run(root,now+timedelta(days=1),reg,revised)
    with sqlite3.connect(root/'data/valuation/official.sqlite3') as db:
     self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone()[0],4)
     self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0],n*2)
    def failed(*args):raise TimeoutError()
    result=run(root,now+timedelta(days=2),reg,failed)
    self.assertEqual(result['ABC']['status'],'unavailable')
    with sqlite3.connect(root/'data/valuation/official.sqlite3') as db:self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone()[0],4)
 def test_incremental_archive_preserves_objects_and_skips_duplicates(self):
  from official_filings import connect,record,archive_incremental
  import zlib,hashlib
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'official.sqlite3';cloud=Path(d)/'cloud'
   with connect(path) as db:sha=record(db,'ABC','https://ir.example/','2026-11-09',b'original','text/html')
   self.assertEqual(archive_incremental(path,cloud)['new_observations'],1)
   self.assertEqual(archive_incremental(path,cloud)['status'],'unchanged')
   with connect(path) as db:record(db,'ABC','https://ir.example/','2026-11-10',b'revised','text/html')
   self.assertEqual(archive_incremental(path,cloud)['new_observations'],1)
   self.assertEqual(zlib.decompress((cloud/(sha+'.zlib')).read_bytes()),b'original')
   self.assertEqual(len(list(cloud.glob('batch-*.json'))),2)
   from official_filings import restore_archive
   batch=json.loads(path.with_suffix('.archive-cursor.json').read_text())['batch']
   restored=Path(d)/'restored.sqlite3';restore_archive(restored,cloud,batch)
   with sqlite3.connect(restored) as db:self.assertEqual(db.execute('SELECT count(*) FROM observations').fetchone()[0],2)
   with self.assertRaises(FileExistsError):restore_archive(restored,cloud,batch)
