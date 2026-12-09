import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from decision_support.selection import select_event_document
class SelectionTests(unittest.TestCase):
    def test_only_selected_actual_causes_are_available(self):
        def doc(event,trigger=True):return {'source_strategy':{'original_event_id':event,'trigger':trigger}}
        a,b=doc('event-a'),doc('event-a')
        item={'strategy_documents':[doc(None),doc('event-b'),a,b,doc('event-a',False)]}
        select_event_document(item,'event-a')
        self.assertEqual(item['strategy_documents'],[a,b])
    def test_no_reconstructed_fallback(self):
        with self.assertRaises(ValueError):select_event_document({'strategy_documents':[]},'missing')
