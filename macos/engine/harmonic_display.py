"""Read-only current Harmonics reanalysis attached separately from frozen evidence."""
from harmonics import describe

import hashlib,json


def fingerprint(report):
    return hashlib.sha256(json.dumps(report,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


MARKER='Harmonics 추가 재분석 · 알림 미발송'


def project(events,report):
    if report.get('origin')!='manual_reanalysis' or not report.get('computed_at'):
        return events
    try:
        if report.get('snapshot_id')!=fingerprint({k:v for k,v in report.items() if k!='snapshot_id'}):return events
    except (ValueError,TypeError):return events
    rows={(r['ticker'],r['session']):r for r in report.get('results',[]) if r.get('analysis',{}).get('status')=='valid'}
    for event in events:
        row=rows.get((event['ticker'],event.get('session')))
        if not row or row.get('session')!=event.get('session'):continue
        previous=event.get('supplementalDetails','')
        if MARKER in previous or '관측용 재현' in previous:continue
        addition='\n'.join([MARKER,'거래일: '+row['session'],
                            '자료 버전 보관·재분석 시각: '+report['computed_at'],
                            '현재 보관 자료를 다시 분석한 결과이며 과거 감지 근거를 바꾸지 않습니다.',
                            describe(row['analysis'],detail=True)])
        event['supplementalDetails']=previous+'\n\n'+addition if previous else addition
        body=event.get('body','')
        if MARKER not in body:
            event['body']=body+'\n\n'+MARKER+'\n'+describe(row['analysis'])
    return events


def readable(events,evidence,manual,report):
    """UI projection only: raw frozen text stays in DB and hidden details."""
    from harmonics import narrative
    valid_report=False
    try:
        valid_report=(report.get('origin')=='manual_reanalysis' and report.get('computed_at')
                      and report.get('snapshot_id')==fingerprint({k:v for k,v in report.items() if k!='snapshot_id'}))
    except (ValueError,TypeError):pass
    extra={(r['ticker'],r['session']):r['analysis'] for r in report.get('results',[]) if r.get('analysis',{}).get('status')=='valid'} if valid_report else {}
    manual_rows={r['ticker']:r.get('supplemental',{}) for r in manual.get('results',[])}
    for event in events:
        payload=evidence.get(event['id'],{})
        source='감지 당시 저장된 분석'
        if not payload and manual.get('newest_peer_date')==event['session']:
            payload=manual_rows.get(event['ticker'],{});source='추가 재분석 · 알림 미발송'
        analysis=next((i['harmonics'] for i in payload.get('indicators',[]) if i.get('harmonics')),None)
        if analysis is None and (event['ticker'],event['session']) in extra:
            analysis=extra[event['ticker'],event['session']];source='추가 재분석 · 알림 미발송'
        if analysis is None:continue
        event['harmonicNarrative']=source+'\n'+narrative(analysis)
        event['harmonicDetails']=describe(analysis,detail=True)
        body=event.get('body','')
        # Harmonics is the final indicator in the legacy rendered body.
        start=body.find(' Harmonics:')
        if start>=0:
            begin=body.rfind('\n',0,start)+1;end=body.find('\n지표별',start)
            if end>=0:body=body[:begin]+body[end+1:]
        body=body.split('\n\n'+MARKER)[0]
        event['body']=body
    return events
