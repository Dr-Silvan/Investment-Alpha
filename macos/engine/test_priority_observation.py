import unittest
from types import SimpleNamespace as B
from priority_observation import recovery
class TestPriority(unittest.TestCase):
 def test_once_and_window(self):
  bars=[B(date=str(i),close=11 if i>=2 else 9,high=10) for i in range(8)]
  events=[{'events':[{'period':200,'kind':'BUY_CANDIDATE'}]}]+[{'events':[]} for _ in range(7)]
  self.assertIsNone(recovery(bars[:2],events[:2]))
  self.assertEqual(recovery(bars[:3],events[:3])['setup_session'],'0')
  self.assertIsNone(recovery(bars[:4],events[:4]))
 def test_no_setup(self):
  self.assertIsNone(recovery([B(date='a',close=10,high=11)],[{'events':[]}]))
if __name__=='__main__':unittest.main()
