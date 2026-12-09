import unittest,tempfile,json,sqlite3
from pathlib import Path
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from valuation_light import assess,parse_ratios,run,view
NOW=datetime(2026,11,9,12,tzinfo=timezone.utc)
def data(pe=20):
 return {'financial_updated':'2026-10-30','current_pe':pe,'price_date':'2026-11-06','history':[{'date':f'{y}-12-31','pe':20} for y in range(2021,2026)]}
def html(symbol='ABC'):
 rows=[['Fiscal Year','Current','FY 2025','FY 2024','FY 2023','FY 2022','FY 2021'],['Period Ending','Nov 6, 2026','Dec 31, 2025','Dec 31, 2024','Dec 31, 2023','Dec 31, 2022','Dec 31, 2021'],['PE Ratio','16','20','20','20','20','20']]
 return ('<title>'+symbol+' ('+symbol+') Financial Ratios</title><table>'+''.join('<tr>'+''.join('<td>'+c+'</td>' for c in r)+'</tr>' for r in rows)+'</table>Last updated: Oct 30, 2026').encode()
class PriceTests(unittest.TestCase):
 def test_broad_boundaries(self):
  for pe,tone in [(15.9,'green'),(16,'yellow'),(24,'yellow'),(24.1,'red')]:self.assertEqual(assess(data(pe),NOW)['tone'],tone)
 def test_quality_guards(self):
  for d in [data(None),data(-1),dict(data(),history=[]),dict(data(),error='failed'),dict(data(),price_date='2026-10-20'),dict(data(),price_date='2026-11-10')]:self.assertEqual(assess(d,NOW)['tone'],'grey')
  self.assertEqual(assess(data(),NOW,expected_session='2026-11-09')['tone'],'grey')
  d=data();d['history'][0]['pe']=200;self.assertEqual(assess(d,NOW)['tone'],'grey')
 def test_one_off_cannot_be_unqualified_green(self):
  d=dict(data(10),earnings_caution='일회성 이익 포함');a=assess(d,NOW)
  self.assertEqual(a['tone'],'grey');self.assertIn('일회성',a['message'])
 def test_parser_refuses_wrong_symbol_or_schema(self):
  self.assertEqual(parse_ratios(html(),'ABC')['current_pe'],16)
  with self.assertRaises(ValueError):parse_ratios(html(),'XYZ')
  with self.assertRaises(ValueError):parse_ratios(html().replace(b'Current',b'TTM'),'ABC')
 def test_session_once_retry_and_append_only(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   def fetch(*a):return html(),'text/html',a[0]
   with patch('valuation_data.universe',return_value=({'ABC':['watchlist']},'ok')),patch('valuation_light.latest_session',return_value='2026-11-06'),patch('valuation_light.time.sleep'):
    run(root,NOW,fetcher=fetch)
    run(root,NOW+timedelta(days=1),fetcher=lambda *a:self.fail('same session refetched'))
    self.assertEqual(view(root,NOW)['ABC']['tone'],'yellow')
   with patch('valuation_data.universe',return_value=({'ABC':['watchlist']},'ok')),patch('valuation_light.latest_session',return_value='2026-11-09'),patch('valuation_light.time.sleep'):
    def fail(*a):raise TimeoutError()
    run(root,NOW+timedelta(hours=10),fetcher=fail)
    run(root,NOW+timedelta(hours=10,minutes=10),fetcher=lambda *a:self.fail('cooldown ignored'))
    self.assertEqual(view(root,NOW)['ABC']['tone'],'grey')
   with sqlite3.connect(root/'data/valuation/public-reference.sqlite3') as db:
    self.assertEqual(db.execute('SELECT count(*) FROM checks').fetchone()[0],2)
    self.assertEqual(db.execute('SELECT count(*) FROM documents').fetchone()[0],2)
