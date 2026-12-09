import unittest,tempfile
from pathlib import Path
from harmonic_performance import project,hashes,NAMES
from performance_tracking import layers
from harmonic_signals import VERSION
class Test(unittest.TestCase):
 def test_layer_and_live_override(self):
  self.assertEqual(layers({'harmonic_signal':{'status':'BUY_CANDIDATE','version':VERSION}}),[('Harmonics','BUY_CANDIDATE',[2,10,20],VERSION)])
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   for n in NAMES:(root/n).write_text('test')
   row=dict(id='historical',ticker='A',session='2026-11-13',days=20,strategy='Harmonics',rule=VERSION,cohort='5년 백테스트')
   saved=dict(hashes=hashes(root),records=[row]);live=dict(row,id='live',rule=VERSION+'/abc',cohort='실시간 누적')
   result=project([live],saved,root)
   self.assertEqual(len(result),1);self.assertEqual(result[0]['provenance'],'실제 관측');self.assertEqual(result[0]['rule'],'current/Harmonics')
   (root/NAMES[0]).write_text('changed');self.assertEqual(project([live],saved,root),[])
