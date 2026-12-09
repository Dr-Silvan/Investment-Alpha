import unittest,tempfile,hashlib
from pathlib import Path
from performance_integration import integrate
class IntegrationTests(unittest.TestCase):
 def test_exact_rules_live_priority_and_legacy_exclusion(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);names=('engine.py','signals.py','discount_signals.py','laser_signals.py','supplemental.py','stochastic_rules.py')
   for n in names:(root/n).write_text(n)
   manifest={'code_hashes':{n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in names}}
   digest=hashlib.sha256(b''.join((root/n).read_bytes() for n in names[1:4])).hexdigest()[:12]
   r=dict(id='replay',ticker='A',session='2026-01-02',strategy='Discount',layer='50',kind='매수',days=2,cohort='5년 백테스트',rule='v5/archive')
   live=dict(r,id='live',cohort='실시간 누적',rule='v5/'+digest)
   legacy=dict(live,id='old',session='2026-01-03',cohort='기존 기록 분석')
   wrong=dict(live,id='wrong',session='2026-01-04',rule='v4/'+digest)
   rows=integrate([live,legacy,wrong],[r],manifest,root)
   self.assertEqual(len(rows),1);self.assertEqual(rows[0]['provenance'],'실제 관측');self.assertEqual(rows[0]['id'],'integrated|live')
   self.assertEqual(r['cohort'],'5년 백테스트')
   (root/'signals.py').write_text('changed');self.assertEqual(integrate([live],[r],manifest,root),[])
if __name__=='__main__':unittest.main()
