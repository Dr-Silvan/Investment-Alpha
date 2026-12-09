"""Clearly labelled, read-only reanalysis overlay; never changes sent evidence."""
import hashlib,json
from display_evidence import primary_body,v2_text

def fingerprint(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def project(events,report):
    if report.get('origin')!='manual_reanalysis' or not report.get('computed_at'):return
    if report.get('sha256')!=fingerprint({k:v for k,v in report.items() if k!='sha256'}):return
    for event in events:
        payload=report.get('evidence',{}).get(event['id'])
        if not payload or payload.get('session')!=event['session']:continue
        old=event.get('supplementalDetails','')
        summary,details,context=v2_text(payload)
        event.update(supplementalSummary=summary,supplementalDetails=details+'\n\n이전 감지 당시 저장 근거 (새 상태와 합산하지 않음)\n'+old,
                     supplementalContext=context,evidenceOrigin='보조 분석 재계산 · 알림 미발송',
                     evidenceVersion=payload['rules_version'],evidenceSession=payload['session'],evidenceComputedAt=report['computed_at'],
                     body=primary_body(event['body']))
        harmonic=next((x.get('harmonics') for x in payload['indicators'] if x.get('harmonics')),None)
        if harmonic:
            from harmonics import narrative,describe
            event['harmonicNarrative']='보조 분석 재계산 · 알림 미발송\n'+narrative(harmonic)
            event['harmonicDetails']=describe(harmonic,detail=True)
