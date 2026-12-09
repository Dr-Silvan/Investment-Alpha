from copy import deepcopy
import unittest
from harmonic_display import project,fingerprint,MARKER,readable
from harmonics import narrative


class HarmonicDisplayTests(unittest.TestCase):
    def test_narrative_stage_and_hidden_coordinates_without_mutating_evidence(self):
        p=dict(type='Gartley',direction='bullish',stage='candidate',score=.95,prz_low=90,prz_high=92,
               detected_session='2026-10-21',pivot_session='2026-10-20',
               points=[dict(label=k,date='2026-10-20',price=100+i) for i,k in enumerate('XABC')])
        analysis=dict(status='valid',state='neutral',patterns=[],candidates=[p])
        text=narrative(analysis)
        self.assertIn('X→A→B→C',text);self.assertIn('다음 D점',text);self.assertIn('$90.00–$92.00',text)
        self.assertNotIn('95.0점',text)
        evidence={'key':dict(indicators=[dict(name='Harmonics',harmonics=analysis)])}
        before=deepcopy(evidence)
        body='원래 근거\n\n🟡 Harmonics: 예전 긴 설명\nX 2026-10-20 $100\n지표별 1표'
        event=dict(id='key',ticker='EME',session='2026-10-21',body=body)
        out=readable([event],evidence,{},{} )[0]
        self.assertEqual(evidence,before);self.assertIn('원래 근거',out['body'])
        self.assertNotIn('예전 긴 설명',out['body']);self.assertIn('95.0점',out['harmonicDetails'])
        self.assertIn('다음 D점',out['harmonicNarrative'])
        p['stage']='confirmed';analysis['patterns']=[p];analysis['candidates']=[]
        self.assertIn('D점까지 확인',narrative(analysis))

    def report(self):
        report=dict(origin='manual_reanalysis',computed_at='2026-10-23T00:00:00+00:00',
                    results=[dict(ticker='EME',session='2026-10-21',analysis=dict(status='valid',state='neutral',patterns=[],candidates=[]))])
        report['snapshot_id']=fingerprint(report)
        return report

    def test_preserves_original_body_and_frozen_details(self):
        event=dict(ticker='EME',session='2026-10-21',body='original',supplementalDetails='frozen',delivery='sent')
        out=project([deepcopy(event)],self.report())[0]
        self.assertTrue(out['body'].startswith(event['body']+'\n\n'+MARKER));self.assertEqual(out['delivery'],'sent')
        self.assertTrue(out['supplementalDetails'].startswith('frozen\n\n'+MARKER))
        self.assertEqual(project([deepcopy(out)],self.report()),[out])

    def test_wrong_session_or_source_not_attached(self):
        event=dict(ticker='EME',session='2026-10-22',body='original')
        self.assertEqual(project([deepcopy(event)],self.report()),[event])
        report=self.report();report['origin']='live_detection';report['snapshot_id']=fingerprint({k:v for k,v in report.items() if k!='snapshot_id'})
        self.assertEqual(project([deepcopy(event)],report),[event])

    def test_corrupt_snapshot_not_used(self):
        event=dict(ticker='EME',session='2026-10-21',body='original')
        report=self.report();report['results'][0]['analysis']['state']='bullish'
        self.assertEqual(project([deepcopy(event)],report),[event])
        report=self.report();report['extra']=float('nan')
        self.assertEqual(project([deepcopy(event)],report),[event])

if __name__=='__main__':unittest.main()
